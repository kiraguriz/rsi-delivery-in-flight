"""Pure legacy unknown bookkeeping; never NRP I/O, inference or retirement."""
import json
from pathlib import Path
from .common import sha,save,utc


def reconcile(ledger,cfg,runtime):
    path=Path(cfg['external_unknown_manifest'])
    if path.is_symlink() or not path.is_file():raise RuntimeError('Legacy metadata manifest must be regular')
    manifest=json.loads(path.read_text())
    if sha(manifest['source_path'])!=manifest['source_sha256']:
        raise RuntimeError('Legacy public evidence changed')
    before=ledger.snapshot();prior={r['request_id'] for r in before['requests']}
    added=[]
    for row in manifest['requests']:
        ledger.import_external_unknown(row['request_id'],row.get('route','opus'),row['input_tokens'],row['output_cap'],manifest['source_sha256'])
        if row['request_id'] not in prior:added.append(row['request_id'])
    after=ledger.snapshot();requests={r['request_id']:r for r in after['requests']}
    for row in manifest['requests']:
        if requests[row['request_id']]['phase']!='unknown':raise RuntimeError('Legacy unknown was reclassified')
    record=dict(utc=utc(),manifest_sha256=sha(path),source_evidence_sha256=manifest['source_sha256'],
        imported_only_if_missing=added,existing_rows_not_replayed=True,resource_retirements_applied=0,
        unknown_before=sum(r['phase']=='unknown' for r in before['requests']),
        unknown_after=sum(r['phase']=='unknown' for r in after['requests']),
        outcomes_still_unknown=True,replay_forbidden=True,model_calls=0)
    save(Path(runtime)/'LEGACY_METADATA_RECONCILIATION.json',record)
    return record

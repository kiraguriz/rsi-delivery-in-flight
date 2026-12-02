"""Finalize a local raw manifest and a narrowly selected public evidence archive.

No model, guest, grading, or shared-ledger mutation. Private model histories and
grader output remain in the raw runtime; their contents are never inspected.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tarfile
from datetime import datetime, timezone

from . import protocol as p
from .financial_audit import PATHS


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def public_file(relative):
    parts=relative.parts;name=relative.name
    if any(x in parts for x in ('PRIVATE','grading')):return False
    if 'transport' in parts:return name=='PUBLIC_PROMPTS.jsonl'
    if name.endswith('.tar.gz') or name in ('turn.txt','transcript.json','result.json','OUTCOME.json'):
        return False
    if len(parts)==1:return relative.suffix in ('.json','.jsonl','.log') and name!='FINAL_LEDGER_RECEIPTS.json'
    if len(parts)==3 and parts[0]=='segments':return relative.suffix in ('.json','.jsonl')
    if 'WORKLOAD_PROBES' in parts:return name in ('REQUEST.json','RESPONSE.raw','STDOUT.raw','STDERR.raw')
    if 'candidate' in parts:return name in ('BEFORE.json','AFTER.json','BEFORE_GRADING.json')
    if 'writer' in parts:return name in ('PUBLIC_INPUT.json','PUBLIC_RESPONSE.json','USAGE.json','LATE_NOTE.json','NOTE_REJECTED.json','TECHNICAL_FAILURE.json')
    if 'notes' in parts:return relative.suffix=='.json'
    if 'ledger_snapshots' in parts:return relative.suffix=='.json'
    if name in ('program.sh','program.py','program.md','trace.txt','trace_meta.json'):return True
    if 'positions' in parts:
        i=parts.index('positions')
        if len(parts)!=i+3:return False
        return name in {
            'START.json','RESULT.json','PUBLIC_LOCK.json','PUBLIC_DELIVERY_LOCK.json',
            'DELIVERY.jsonl','DECISIONS.jsonl','CONTAINERS.jsonl','FRAMEWORK_PROBE.json',
            'QUALIFICATION.json','PUBLIC_STATIC.json','START_SERVICE.json','MUTATION.json',
            'STOP_SERVICE.json','CLEAN.json','INSTALL.json','BASE_IMAGE_CONFIG.json',
            'IMPORT.json','FILES_VERIFIED.json','RESTORED_PUBLIC_LOCK.json','SERVICE_RESTART.json',
            'INTERRUPTION.json',
        }
    return False


def main():
    os.umask(0o077)
    snapshot={}
    for provider,path in PATHS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row
            snapshot[provider]=[dict(row) for row in db.execute('SELECT * FROM calls WHERE run_id=? ORDER BY created',(p.RUN_ID,))]
    with (p.ROOT/'FINAL_LEDGER_RECEIPTS.json').open('x') as f:json.dump(snapshot,f,ensure_ascii=False,indent=2)
    files=sorted(f for f in p.ROOT.rglob('*') if f.is_file())
    rows=[];rootfs=[];public=[];private_modes=[]
    for f in files:
        rel=f.relative_to(p.ROOT);stat=f.stat();h=digest(f)
        row=dict(path=str(rel),bytes=stat.st_size,sha256=h)
        rows.append(row)
        if public_file(rel):public.append(row)
        if f.name.endswith('.tar.gz'):
            meta=json.loads(f.with_suffix('').with_suffix('.json').read_text())
            assert meta['compressed_sha256']==h,str(rel)
            rootfs.append(row)
        if 'PRIVATE' in rel.parts or f.name in ('HTTP_REQUEST.json','HTTP_RESPONSE.raw','RECEIPT.json','turn.txt','transcript.json'):
            assert stat.st_mode&0o077==0,(str(rel),oct(stat.st_mode))
            private_modes.append(str(rel))
    manifest=dict(utc=datetime.now(timezone.utc).isoformat(),root=str(p.ROOT),files=rows,
        file_count=len(rows),bytes=sum(x['bytes'] for x in rows),rootfs_count=len(rootfs),
        rootfs_hashes_verified=True,private_files_restricted=len(private_modes),
        omissions=['First zero-model preparation n-valid AFTER rootfs was never created: parser failed before snapshot; BEFORE and raw probe remain.'],
        scientific_checker_archives_complete=True,live_pregrade_archives_complete=True)
    for candidate in p.CELLS:
        for label in ('BEFORE','AFTER'):
            assert (p.ROOT/'segments/002/positions'/candidate['id']/'candidate'/(label+'.tar.gz')).exists()
    for position in p.LIVE:
        assert (p.ROOT/'segments/002/positions'/position['id']/'candidate/BEFORE_GRADING.tar.gz').exists()
    with (p.HERE/'RAW_MANIFEST.json').open('x') as f:json.dump(manifest,f,ensure_ascii=False,indent=2)
    archive=p.HERE/'PUBLIC_EVIDENCE.tar.gz'
    with tarfile.open(archive,'x:gz') as t:
        for row in public:t.add(p.ROOT/row['path'],arcname=row['path'],recursive=False)
    with tarfile.open(archive,'r:gz') as t:
        members=t.getmembers();assert len(members)==len(public)
        bypath={x['path']:x for x in public}
        for member in members:
            assert hashlib.sha256(t.extractfile(member).read()).hexdigest()==bypath[member.name]['sha256']
    result=dict(utc=datetime.now(timezone.utc).isoformat(),archive=str(archive),archive_sha256=digest(archive),
        files=public,file_count=len(public),uncompressed_bytes=sum(x['bytes'] for x in public),
        archive_bytes=archive.stat().st_size,roundtrip_verified=True,
        excluded=['Private model history, raw model HTTP bodies, full rootfs and hidden grader outputs; retained in raw runtime.'],
        raw_manifest_sha256=digest(p.HERE/'RAW_MANIFEST.json'))
    with (p.HERE/'PUBLIC_MANIFEST.json').open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in manifest.items() if k!='files'},ensure_ascii=False))
    print(json.dumps({k:v for k,v in result.items() if k!='files'},ensure_ascii=False))


if __name__=='__main__':main()

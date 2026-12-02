"""Local public-evidence bundle; originals (including private transport) remain on external storage."""
import hashlib
import json
from pathlib import Path
import zipfile
from . import protocol as p


def archive():
    root=p.OUTPUT
    if not (p.HERE/'FINAL_REPORT.zh-CN.md').exists():raise RuntimeError('Final analysis must exist first')
    files=[]
    for name in ('WORK_START.json','ENVIRONMENT_PREFLIGHT.json','AUTO_NOTES.json','REVIEWED_NOTES.json',
                 'REVIEW_READY.json','REVIEW_LOCK.json','PUBLIC_ADOPTION_REVIEW.json','PUBLIC_LOCK.json',
                 'CLEANUP.json','FINAL_RESOURCE_CHECK.json','STATUS.json','STATIC_ORDER.json','HOST_SAMPLES.jsonl'):
        if (root/name).exists():files.append((root/name,'run/'+name))
    for pattern in ('notes/*.json','writer/*/PUBLIC_INPUT.json','writer/*/USAGE.json','writer/*/NOTE_REJECTED.json',
                    'positions/*/START.json','positions/*/PUBLIC_LOCK.json','positions/*/PUBLIC_DELIVERY_LOCK.json',
                    'positions/*/DELIVERY.jsonl','positions/*/INTERRUPTION.json','positions/*/RESOURCE_WAIT.jsonl',
                    'positions/*/CONTAINERS.jsonl','positions/*/actor/iter_*/program.sh',
                    'positions/*/actor/iter_*/program.py','positions/*/actor/iter_*/trace.txt',
                    'positions/*/actor/iter_*/trace_meta.json','positions/*/actor/iter_*/checks.json',
                    'transport/requests/*/CLIENT_RECEIPT.json'):
        files += [(x,'run/'+str(x.relative_to(root))) for x in root.glob(pattern) if x.is_file()]
    for folder,prefix in ((p.HERE,'analysis/'),(p.ROOT/'opus_transfer_live_repair_20261102','offline-repair/')):
        for x in folder.rglob('*'):
            if x.is_file() and '__pycache__' not in x.parts and x.suffix in ('.py','.md','.json','.csv','.txt','.toml'):
                files.append((x,prefix+str(x.relative_to(folder))))
    # Explicit exclusions: no HTTP request/response bodies, state chains, raw model turns,
    # transcripts, verifier transcripts, hidden test contents or native grader internals.
    unique={arc:path for path,arc in files}
    manifest={arc:dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size)
              for arc,path in sorted(unique.items())}
    out=p.HERE/'opus_transfer_live_public_20261102.zip'
    with zipfile.ZipFile(out,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for arc,path in sorted(unique.items()):z.write(path,arc)
        z.writestr('MANIFEST.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    with zipfile.ZipFile(out) as z:
        if z.testzip() is not None:raise RuntimeError('Archive integrity error')
        for name,item in manifest.items():
            if hashlib.sha256(z.read(name)).hexdigest()!=item['sha256']:raise RuntimeError('Archive hash mismatch')
    receipt=dict(files=len(manifest),bytes=out.stat().st_size,sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
                 source_originals_preserved=True,all_entries_reverified=True,private_transport_excluded=True)
    with (p.HERE/'ARCHIVE_VERIFIED.json').open('x') as f:json.dump(receipt,f,indent=2)
    print(receipt)


if __name__=='__main__':archive()

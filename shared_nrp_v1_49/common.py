from pathlib import Path
import hashlib
import json
import os
from datetime import datetime, timezone

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUNTIME=BASE/'shared-nrp-v1_49'
GLOBAL_LOCK=BASE/'DUAL_APPROACH.lock'
PYTHON=BASE/'venv/bin/python'
SOCKET=Path('/tmp/research-nrp-'+str(os.getuid())+'-shared-v1_49/broker.sock')
CODEX_OUTPUT=BASE/'skill-sharing-gate2'

def utc():return datetime.now(timezone.utc).isoformat()
def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def save(path,obj):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.tmp')
    with tmp.open('w') as f:
        f.write(json.dumps(obj,ensure_ascii=False,indent=2)+'\n');f.flush();os.fsync(f.fileno())
    os.chmod(tmp,0o600);os.replace(tmp,p)
def claim(path,obj):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x') as f:
        f.write(json.dumps(obj,ensure_ascii=False,indent=2)+'\n');f.flush();os.fsync(f.fileno())
    os.chmod(p,0o600)
# v1.19 (Claude, 2026-10-27): v1.18 closed before any run enrolled, so it never took the lock, started the VM or
# its broker, or sent a request, and its STATUS has no finished_utc. Such a close is clean only without ENABLED.json.
def closed_cleanly(status,runtime):
    if status.get('stage') in ('closed','stopped_requires_review') and status.get('finished_utc'):return True
    return status.get('stage')=='closed_before_activation' and not (Path(runtime)/'ENABLED.json').exists()
def verify_files(files):
    if not files:raise ValueError('Empty file manifest')
    for p,h in files.items():
        if Path(p).is_symlink() or sha(p)!=h:raise RuntimeError('Frozen input changed: '+p)

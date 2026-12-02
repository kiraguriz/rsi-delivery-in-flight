"""Independent read-only runtime checks; write only this validation's new evidence."""
import contextlib
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from . import run
from rsiagent_return_v3.records import claim,sha,utc
from opus_hybrid_calibration_20261102.oracles import git_observation


def main():
    root=run.OUTPUT
    read=lambda p:json.loads(Path(p).read_text())
    terminal=read(root/'TERMINAL.json');cleanup=read(root/'CLEANUP.json');start=read(root/'WORK_START.json')
    assert terminal['passed'] and cleanup['passed'] and cleanup['elapsed_seconds']<=900
    assert cleanup['ledger_unchanged'] and run.ledger_snapshot()==start['ledgers']
    commands=[]
    for d in sorted((root/'COMMANDS').iterdir()):
        request=read(d/'REQUEST.json')
        result=read(d/'RESULT.json')
        commands.append(dict(directory=d.name,request=request,result=result))
    created=[c for c in commands if c['request']['container_creation']]
    assert len(created)==2 and all(c['result']['returncode']==0 for c in created)
    assert '--read-only' not in created[0]['request']['argv'] and '--read-only' in created[1]['request']['argv']
    assert '--network' in created[1]['request']['argv'] and 'none' in created[1]['request']['argv']
    probes=root/'positions/probe/WORKLOAD_PROBES'
    observed=[]
    for n in (1,2):
        d=probes/f'{n:02d}';value=git_observation((d/'STDOUT.raw').read_text());meta=read(d/'RESULT.json')
        assert meta['identity_established'] and meta['observed_uid']==1000
        assert sha(d/'RESPONSE.raw')==meta['response_sha256']
        observed.append(value)
    assert observed[0]['publication_works'] and not observed[1]['publication_works']
    assert observed[1]['first']['status']==200 and observed[1]['first']['body']=='hello world'
    missing=read(probes/'03/RESULT.json')
    assert not missing['identity_established'] and missing['exit_code']!=0
    assert 'PROBE_UNVERIFIED' in (root/'acceptance/MISSING_ACCOUNT_TRACE.raw').read_text()
    candidate=read(root/'candidate/FINAL.json');archive=Path(candidate['path'])
    assert sha(archive)==candidate['compressed_sha256']
    digest=hashlib.sha256();total=0
    with gzip.open(archive,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):digest.update(block);total+=len(block)
    assert digest.hexdigest()==candidate['tar_sha256'] and total==candidate['tar_bytes']
    assert not cleanup['resources']['leases'] and not cleanup['resources']['runs']
    alive=True
    try:os.kill(start['pid'],0)
    except ProcessLookupError:alive=False
    assert not alive
    locks=[]
    with contextlib.ExitStack() as stack:
        for path in run.LOCKS:
            handle=stack.enter_context(path.open('r+'))
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB);locks.append(str(path))
        state=subprocess.run(['/opt/homebrew/bin/colima','status','--profile','tb2'],capture_output=True,timeout=30,env={**os.environ,**run.ENV})
        assert state.returncode!=0 and b'not running' in state.stdout+state.stderr
    pressures=[json.loads(x) for x in (root/'PRESSURE_EVENTS.jsonl').read_text().splitlines()]
    freeze=read(run.HERE/'FREEZE.json')
    for name,h in freeze['files'].items():assert sha(name)==h,name
    files={str(f.relative_to(root)):dict(sha256=sha(f),bytes=f.stat().st_size) for f in sorted(root.rglob('*')) if f.is_file()}
    claim(run.HERE/'RAW_MANIFEST.json',dict(utc=utc(),root=str(root),files=files,file_count=len(files),bytes=sum(x['bytes'] for x in files.values())))
    proof=dict(utc=utc(),passed=True,elapsed_seconds=cleanup['elapsed_seconds'],cumulative_successful_containers=2,
        original_candidate_and_readonly_clone=True,original_nonroot_identity=1000,observations=observed,
        missing_account_retained_as_incomplete=True,model_http=0,native_scores=0,ledger_unchanged=True,
        historical_risks=start['ledgers'],rootfs_compressed_bytes=candidate['compressed_bytes'],rootfs_hashes_verified=True,
        process_gone=True,vm_stopped=True,leases=0,active_runs=0,locks_verified_free=locks,
        pressure_samples=len(pressures),valid_pressure_samples=sum(bool(x['state']['valid']) for x in pressures),
        pressure_modes=sorted(set(x['state']['mode'] for x in pressures)),frozen_entries_unchanged=len(freeze['files']),
        raw_file_count=len(files),raw_bytes=sum(x['bytes'] for x in files.values()),native_scientific_results=0)
    claim(run.HERE/'INDEPENDENT_ACCEPTANCE.json',proof)
    print(json.dumps(proof,ensure_ascii=False))


if __name__=='__main__':main()

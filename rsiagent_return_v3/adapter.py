"""Signed Codex entry. The shared manager alone owns VM, API auth and core state."""
import asyncio
import importlib
import json
import os
from pathlib import Path
from .protocol import HERE,BASE,manifest
from .records import claim,save,tree,utc
from .prepare import verify_files

CORE='shared_nrp_v1_16'

def verify_inherited_lock():
    import fcntl,stat
    fd=int(os.environ['SKILL_SHARING_LOCK_FD'])
    lock=BASE/'DUAL_APPROACH.lock'
    actual=os.fstat(fd);expected=os.stat(lock,follow_symlinks=False)
    if not stat.S_ISREG(actual.st_mode) or not stat.S_ISREG(expected.st_mode) or (actual.st_dev,actual.st_ino)!=(expected.st_dev,expected.st_ino):
        raise RuntimeError('Wrong inherited global lock descriptor')
    with lock.open('a') as probe:
        try:fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:pass
        else:
            fcntl.flock(probe,fcntl.LOCK_UN)
            raise RuntimeError('Global lock was not already held')
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)

def preflight(a):
    from .prepare import check
    frozen=json.loads((HERE/'FREEZE.json').read_text())
    verify_files(frozen['files'])
    if a.get('budget_mode')!='unbounded' or a.get('budget')!=manifest()['budget']:
        raise RuntimeError('This experiment requires explicit absent cumulative budgets')
    if a.get('container_memory_mb')!=2048 or a.get('input_cap')!=manifest()['input_cap'] or a.get('output_cap')!=manifest()['output_cap']:
        raise RuntimeError('Changed service/resource envelope')
    if frozen['protocol']!=manifest():raise RuntimeError('Protocol changed after freeze')
    if (a.get('run_id'),a.get('output'))!=(manifest()['run_id'],manifest()['output']):
        raise RuntimeError('Run identity is not the frozen prospective identity')
    from .continuation import validate_plan
    validate_plan(HERE/'CONTINUATION.json')
    return check()

async def run(approval_path):
    a=json.loads(Path(approval_path).read_text());preflight(a)
    from .docker_vm import Factory
    from .transport import Backend,estimator
    from .campaign import run as campaign
    if (os.environ.get('SHARED_NRP_RUN_ID'),os.environ.get('SHARED_NRP_SESSION'))!=(a['run_id'],a['session_id']):
        raise RuntimeError('Sole shared manager admission required')
    verify_inherited_lock()
    resources=importlib.import_module(CORE+'.resources').Resources(a['resources_db'],a['session_id'])
    if any(r['route']=='opus' for r in resources.snapshot()['runs']):
        raise RuntimeError('The whole Opus window must finish before this run')
    output=Path(a['output'])
    Sender=importlib.import_module(CORE+'.client').SharedSender
    Control=importlib.import_module(CORE+'.shutdown').StopControl
    control=Control(output,session_id=a['session_id'],run_id=a['run_id'])
    sender=Sender(a['socket'],run_id=a['run_id'],connection_nonce=a['connection_nonce'],
                  journal_path=output/'SENDER_JOURNAL.jsonl')
    backend=Backend(sender,estimator(),output,guard=control.guard)
    def guard():
        control.guard()
        if backend.fatal.is_set():raise RuntimeError('API reconciliation required before more work')
    factory=Factory(resources,a['run_id'],output,guard=guard)
    await control.start();control.ready(route='codex')
    claim(output/'CAMPAIGN_CLAIM.json',dict(utc=utc(),run_id=a['run_id'],session=a['session_id']))
    backend.install()
    failed=False
    try:
        # Real Docker/isolation tests precede any source/receiver model call. If
        # they fail, this run is preserved and consumes no model requests.
        from .live_preflight import validate
        result=await asyncio.to_thread(validate,factory,output/'environment_preflight')
        claim(output/'ENVIRONMENT_PREFLIGHT.json',result)
        await asyncio.to_thread(campaign,factory,backend,output)
    except Exception as exc:
        failed=True
        record=dict(utc=utc(),stage='stopped_requires_review',error=type(exc).__name__,detail=str(exc))
        claim(output/'STOP_RECORD.json',record)
        if not (output/'PUBLIC_LOCK.json').exists():
            claim(output/'PUBLIC_LOCK.json',dict(**record,position_locks={str(p):tree(p.parent/'actor')
                  for p in (output/'positions').glob('*/PUBLIC_LOCK.json')}))
        if not (output/'REPORT.json').exists():claim(output/'REPORT.json',record)
        from .analyze import analyze
        try:await asyncio.to_thread(analyze,output)
        except Exception as audit_error:
            claim(output/'ACCOUNTING_REVIEW.json',dict(error=type(audit_error).__name__,detail=str(audit_error)))
    finally:
        try:await asyncio.to_thread(factory.close)
        finally:
            if control.poll():
                control.ack(public_locks=[output/'PUBLIC_LOCK.json'],reports=[output/'REPORT.json'],
                    drained=backend.capacity.count==0,positions={},
                    score_policy='Native score only after public position lock; unknowns separate')
            sender.close();await control.close()
    return 1 if failed else 0

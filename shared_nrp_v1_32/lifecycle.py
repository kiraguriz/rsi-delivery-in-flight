"""Bounded cooperative shutdown before process escalation or VM cleanup."""
import asyncio
import json
from pathlib import Path
import time
from .common import claim,save,sha,utc

GRACE_SECONDS=2700  # Retained legacy NRP helper contract only; live core32 passes Boundary.child_grace() <=1200 explicitly.

def validate_ack(output,session,run_id):
    root=Path(output).resolve();path=root/'COOPERATIVE_STOP_ACK.json'
    if path.is_symlink():raise RuntimeError('Shutdown acknowledgement cannot be a symlink')
    if not path.is_file():return None
    ack=json.loads(path.read_text())
    if (ack.get('session_id'),ack.get('run_id'),ack.get('drained'))!=(session,run_id,True):
        raise RuntimeError('Shutdown acknowledgement identity/drain mismatch')
    for field in ('public_locks','reports'):
        files=ack.get(field)
        if not isinstance(files,dict) or not files:raise RuntimeError('Shutdown acknowledgement lacks '+field)
        for raw,digest in files.items():
            p=Path(raw)
            if p.is_symlink() or not p.resolve().is_relative_to(root) or sha(p)!=digest:
                raise RuntimeError('Shutdown public artifact binding changed')
    return {'path':str(path),'sha256':sha(path),'public_locks':ack['public_locks'],'reports':ack['reports']}

def unsettled(manager,run_id):
    return sum(row['run_id']==run_id and row['phase'] in ('queued','reserved','dispatched')
               for row in manager.ledger.snapshot()['requests'])

async def stop_children(manager,run_ids,reason,*,terminate,grace_seconds=GRACE_SECONDS,poll_seconds=.2):
    """Never cancel dispatched broker work or stop the VM while children finalize."""
    waiting={};receipts={}
    session=manager.cfg['session_id']
    for run_id in run_ids:
        child=manager.children.get(run_id)
        if child is None:continue
        process=child['process']
        receipt={'run_id':run_id,'session_id':session,'reason':reason,'requested_utc':utc(),
                 'grace_seconds':grace_seconds,'escalated':False,'acknowledgement':None}
        receipts[run_id]=receipt
        # This gate is durable and per-run. Already dispatched calls remain untouched.
        manager.ledger.stop_admission(run_id,reason)
        if process.poll() is None:
            request=Path(child['approval']['output'])/'COORDINATOR_STOP_REQUEST.json'
            if request.exists():
                prior=json.loads(request.read_text())
                if (prior.get('run_id'),prior.get('session_id'))!=(run_id,session):
                    raise RuntimeError('Existing stop request belongs to another run')
            else:
                claim(request,{'run_id':run_id,'session_id':session,'reason':reason,'utc':utc(),
                               'grace_seconds':grace_seconds,'do_not_start_new_requests':True})
            receipt['request_sha256']=sha(request)
            waiting[run_id]=child
            manager.status['runs'][run_id]['state']='stopping_cooperatively'
        else:
            receipt['exit_code']=process.returncode
            if unsettled(manager,run_id):waiting[run_id]=child
    began=time.monotonic();next_status=0
    while waiting and time.monotonic()-began<grace_seconds:
        for run_id,child in list(waiting.items()):
            if child['process'].poll() is not None and not unsettled(manager,run_id):
                receipts[run_id]['exit_code']=child['process'].returncode
                del waiting[run_id]
        if time.monotonic()>=next_status:
            manager.persist('cooperative_shutdown');next_status=time.monotonic()+2
        if waiting:await asyncio.sleep(min(poll_seconds,max(0,grace_seconds-(time.monotonic()-began))))
    for run_id,child in waiting.items():
        receipt=receipts[run_id];receipt['escalated']=child['process'].poll() is None
        receipt['escalation_reason']='cooperative_shutdown_deadline_exceeded'
        receipt['escalated_utc']=utc()
        # Persist the failure before sending any terminating signal.
        save(manager.runtime/('SHUTDOWN_'+run_id+'.json'),receipt)
        if receipt['escalated']:await asyncio.to_thread(terminate,child['process'])
        receipt['exit_code']=child['process'].poll()
    for run_id,receipt in receipts.items():
        child=manager.children[run_id]
        try:receipt['acknowledgement']=validate_ack(child['approval']['output'],session,run_id)
        except Exception as exc:receipt['acknowledgement_error']=str(exc)
        receipt['broker_unsettled_requests']=unsettled(manager,run_id)
        receipt['public_finalization_confirmed']=receipt['acknowledgement'] is not None and receipt['broker_unsettled_requests']==0
        receipt['finished_utc']=utc()
        save(manager.runtime/('SHUTDOWN_'+run_id+'.json'),receipt)
        manager.status['runs'][run_id].update(
            state='stopped_cooperatively' if receipt['public_finalization_confirmed'] and not receipt['escalated'] else 'stopped_requires_review',
            exit_code=receipt.get('exit_code'),public_finalization_confirmed=receipt['public_finalization_confirmed'],
            shutdown_escalated=receipt['escalated'])
    return receipts

async def fallback_stop_children(manager,reason,*,terminate,deadline,poll_seconds=.2):
    """After a control-path error, keep the remaining grace and record escalation."""
    live={run:child for run,child in manager.children.items() if child['process'].poll() is None}
    initial=dict(live)
    for run,child in live.items():
        receipt={'run_id':run,'session_id':manager.cfg['session_id'],'reason':reason,
                 'requested_utc':utc(),'public_finalization_confirmed':False,
                 'control_path_failed':True,'escalated':False}
        try:save(manager.runtime/('SHUTDOWN_'+run+'.json'),receipt)
        except Exception as exc:manager.status['shutdown_log_error']=str(exc)
    while live and time.monotonic()<deadline:
        live={run:child for run,child in live.items() if child['process'].poll() is None}
        if live:await asyncio.sleep(min(poll_seconds,max(0,deadline-time.monotonic())))
    for run,child in initial.items():
        if run in live:continue
        receipt={'run_id':run,'session_id':manager.cfg['session_id'],'reason':reason,
                 'finished_utc':utc(),'exit_code':child['process'].returncode,
                 'public_finalization_confirmed':False,'control_path_failed':True,'escalated':False}
        manager.status['runs'][run].update(state='stopped_requires_review',exit_code=child['process'].returncode,
            public_finalization_confirmed=False,shutdown_escalated=False)
        try:save(manager.runtime/('SHUTDOWN_'+run+'.json'),receipt)
        except Exception as exc:manager.status['shutdown_log_error']=str(exc)
    for run,child in live.items():
        receipt={'run_id':run,'session_id':manager.cfg['session_id'],'reason':reason,
                 'escalated_utc':utc(),'public_finalization_confirmed':False,
                 'control_path_failed':True,'escalated':True}
        try:save(manager.runtime/('SHUTDOWN_'+run+'.json'),receipt)
        except Exception as exc:manager.status['shutdown_log_error']=str(exc)
        await asyncio.to_thread(terminate,child['process'])
        manager.status['runs'][run].update(state='stopped_requires_review',
            exit_code=child['process'].poll(),public_finalization_confirmed=False,shutdown_escalated=True)

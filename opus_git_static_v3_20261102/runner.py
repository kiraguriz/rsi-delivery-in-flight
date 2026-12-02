"""No automatic start: exact approval and unresolved-request decision required."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import time
from . import protocol as p

LOCKS=(p.BASE/'DUAL_APPROACH.lock',Path.home()/'.config/research-nrp/request.lock')
COLIMA='/opt/homebrew/bin/colima'

def ledger_state():
    result={}
    for provider,path in p.LEDGERS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row
            result[provider]=dict(unresolved=[dict(x) for x in db.execute(
                "SELECT id,run_id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE state IN ('pending','unknown','known_missing_usage')")],
                own_calls=db.execute('SELECT COUNT(*) FROM calls WHERE run_id=?',(p.RUN_ID,)).fetchone()[0],
                historical=[dict(x) for x in db.execute('SELECT id,run_id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE id=?',(p.UNKNOWN_IDS[provider],))])
    return result

def validate_approval(auth,freeze_sha,ledger):
    if (auth.get('approved_by_user') is not True or auth.get('run_id')!=p.RUN_ID
        or auth.get('plan_sha256')!=p.sha(p.HERE/'PLAN.json') or auth.get('freeze_sha256')!=freeze_sha
        or not auth.get('user_approval_text')):
        raise RuntimeError('User launch review has not approved this exact package')
    unknowns=[]
    for provider,state in ledger.items():
        if state['own_calls']:raise RuntimeError('Run identity already used; no clock reset')
        for row in state['unresolved']:
            if row['state']!='unknown' or row['id']!=p.UNKNOWN_IDS[provider]:
                raise RuntimeError('Unexpected unresolved request; preserve other work')
            unknowns.append(row['id'])
    if sorted(auth.get('accepted_retained_unknown_ids',[]))!=sorted(unknowns):
        raise RuntimeError('Occupied unknown requires explicit review; never release or replay here')

def verify_package():
    for path,expected in p.read(p.HERE/'FREEZE.json')['files'].items():
        if p.sha(path)!=expected:raise RuntimeError('Frozen input changed: '+path)
    if p.read(p.HERE/'OFFLINE_VALIDATION.json').get('passed') is not True:
        raise RuntimeError('Offline acceptance missing')
    proof=p.read(p.PROBE_ACCEPTANCE)
    if not (proof.get('passed') is True and proof.get('model_http')==0
            and proof.get('cumulative_successful_containers')==2 and proof.get('elapsed_seconds',901)<=900):
        raise RuntimeError('Bounded real-container probe acceptance missing')
    return p.sha(p.HERE/'FREEZE.json')

def check():
    return dict(prepared=True,authorized=False,clock_started=False,can_launch_without_review=False,
        freeze_sha256=verify_package(),run_output_exists=p.OUTPUT.exists(),ledger=ledger_state(),
        probe_acceptance_passed=True,
        pending=['User approval bound to exact new plan/freeze','Preserve previously accepted Haiku unknown slot and both historical risks',
                 'Coordinate exclusive idle VM/global locks','Fresh zero-model preflight within approved run',
                 'At most four new Haiku text/tool generations within approved run'])

def main(authorization):
    freeze=verify_package();auth=p.read(authorization)
    validate_approval(auth,freeze,ledger_state())
    if p.OUTPUT.exists():raise RuntimeError('Run directory exists; never overwrite or replay')
    from opus_transfer_hybrid_20261102.environment import ENV
    from opus_transfer_hybrid_20261102.transport import create_clients
    from shared_nrp_v1_49.pressure import PressureMonitor
    from rsiagent_return_v3.records import claim,save,utc
    from rsi_share_v33 import lanes,fence,tb2
    from llm.client import install_transport
    from .runtime import Runtime
    from . import preflight,technical,campaign,diagnostics
    os.environ.update(ENV);os.umask(0o077)
    def command(name,args,timeout=180):
        try:r=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env={**os.environ,**ENV})
        except (subprocess.TimeoutExpired,OSError) as exc:
            def string(value):return value.decode(errors='replace') if isinstance(value,bytes) else value or ''
            r=subprocess.CompletedProcess(args,-1,string(getattr(exc,'stdout','')),
                string(getattr(exc,'stderr',''))+'\nCONTROL_ERROR: '+type(exc).__name__)
        claim(p.OUTPUT/(name+'.json'),dict(argv=args,returncode=r.returncode,stdout=r.stdout,stderr=r.stderr))
        return r
    runtime=monitor=awake=None;owned=False;failure=None;errors=[];completed=[]
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f=stack.enter_context(path.open('r+'));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        initial=ledger_state();validate_approval(auth,freeze,initial)
        p.OUTPUT.mkdir(mode=0o700);start=time.time();deadline=start+p.WORK_SECONDS
        claim(p.OUTPUT/'WORK_START.json',dict(utc=utc(),epoch=start,deadline=deadline,
            cleanup_deadline=deadline+p.CLEANUP_SECONDS,limits=p.LIMITS,authorization=auth,
            freeze_sha256=freeze,initial_ledgers=initial,pid=os.getpid()))
        def status(stage):save(p.OUTPUT/'STATUS.json',dict(utc=utc(),stage=stage,pid=os.getpid(),completed=completed))
        try:
            before=command('VM_BEFORE',[COLIMA,'status','--profile','tb2'],60)
            if before.returncode==0 or 'not running' not in (before.stdout+before.stderr).lower():
                raise RuntimeError('VM not confirmed stopped; no ownership taken')
            owned=True
            awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            status('starting_environment')
            if command('VM_START',[COLIMA,'start','--profile','tb2','--cpu','6','--memory','10'],300).returncode:
                raise RuntimeError('VM start failed')
            guests=command('GUESTS_BEFORE',['/opt/homebrew/bin/docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],60)
            if guests.returncode or guests.stdout.strip():raise RuntimeError('Foreign guests preserved')
            monitor=PressureMonitor(p.OUTPUT,p.RUN_ID);monitor.start()
            runtime=Runtime(p.OUTPUT,p.RUN_ID,limits=p.LIMITS,deadline=deadline,clients=(None,None))
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set());signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            fence.install_program_guard();tb2.install_guest_checks();install_transport(lanes.Router())
            status('zero_model_preflight');preflight.run(runtime)
            claim(p.OUTPUT/'MODEL_GATE.json',dict(utc=utc(),preflight_sha256=p.sha(p.OUTPUT/'PREFLIGHT.json'),
                material_sha256=p.sha(p.HERE/'MATERIAL.json'),first_model_not_yet_sent=True))
            runtime.luna,runtime.haiku,runtime.combined=create_clients(p.OUTPUT/'transport',run_id=p.RUN_ID,
                limits=p.LIMITS,deadline=deadline,guard=runtime.guard)
            diagnostics.install(runtime.haiku,p.OUTPUT)
            status('technical_preflight');technical.run(runtime)
            status('three_fixed_pairs');completed=campaign.run(runtime)
        except BaseException as exc:
            failure=dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:1200])
            claim(p.OUTPUT/'FAILURE.json',failure)
        finally:
            install_transport(None)
            if runtime:
                try:runtime.close()
                except BaseException as exc:errors.append('Runtime cleanup: '+str(exc)[:500])
            if monitor:
                try:monitor.close()
                except BaseException as exc:errors.append('Monitor cleanup: '+type(exc).__name__)
            try:resources=runtime.resources.snapshot() if runtime else None
            except BaseException as exc:resources=None;errors.append('Resource snapshot: '+type(exc).__name__)
            stopped=False
            if owned:
                guests=command('GUESTS_AFTER',['/opt/homebrew/bin/docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],60)
                if guests.returncode==0 and not guests.stdout.strip() and (not resources or not resources['leases']):
                    if command('VM_STOP',[COLIMA,'stop','--profile','tb2'],180).returncode:errors.append('VM stop failed')
                else:errors.append('Guest absence not proven; preserve scene')
                after=command('VM_AFTER',[COLIMA,'status','--profile','tb2'],60)
                stopped=after.returncode!=0 and 'not running' in (after.stdout+after.stderr).lower()
                if not stopped:errors.append('VM stop not verified')
            if awake:
                try:awake.terminate();awake.wait(timeout=10)
                except BaseException as exc:errors.append('Wake guard cleanup: '+type(exc).__name__)
            try:
                final=ledger_state()
                if any(initial[k]['historical']!=final[k]['historical'] for k in initial):errors.append('Foreign historical ledger state changed')
            except BaseException as exc:final=None;errors.append('Final ledger read: '+type(exc).__name__)
            elapsed=time.time()-start
            if elapsed>p.WORK_SECONDS+p.CLEANUP_SECONDS:errors.append('Original work/cleanup allowance exceeded')
            claim(p.OUTPUT/'CLEANUP.json',dict(utc=utc(),passed=owned and stopped and not errors,
                errors=errors,resources=resources,vm_stopped=stopped,environment_owned=owned,
                elapsed_seconds=elapsed,ledgers=final))
            status('completed' if not failure and not errors and len(completed)==6 else 'stopped_requires_review')
    claim(p.OUTPUT/'TERMINAL.json',dict(utc=utc(),failure=failure,cleanup_errors=errors,locks_released=True,
        unstarted=[r['id'] for r in p.positions() if not (p.OUTPUT/'positions'/r['id']/'START.json').exists()],
        no_automatic_additions=True))
    return 0 if not failure and not errors and len(completed)==6 else 1

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');parser.add_argument('--authorization',type=Path)
    args=parser.parse_args()
    if args.check:print(json.dumps(check(),ensure_ascii=False,indent=2))
    elif args.authorization:raise SystemExit(main(args.authorization))
    else:parser.error('Preparation does not authorize launch; use --check or an explicitly approved authorization file')

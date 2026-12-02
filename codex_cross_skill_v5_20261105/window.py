"""One exclusive environment window, shared by both stages; the v6 runner's ownership logic.

Order: both global locks -> VM confirmed stopped and 120 s quiet host before the run identity is
used -> run directory and clock -> 6 CPU/8 GiB VM checked -> 60 s warm baseline -> stage body ->
cleanup (guests absent, VM stopped, ledgers re-read) -> locks released.
"""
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
DOCKER='/opt/homebrew/bin/docker'

def ledger_state(run_id):
    result={}
    for provider,path in p.LEDGERS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row
            result[provider]=dict(unresolved=[dict(x) for x in db.execute(
                "SELECT id,run_id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE state IN ('pending','unknown','known_missing_usage')")],
                own_calls=db.execute('SELECT COUNT(*) FROM calls WHERE run_id=?',(run_id,)).fetchone()[0],
                historical=[dict(x) for x in db.execute('SELECT id,run_id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE id=?',(p.HISTORICAL_UNKNOWN_IDS[provider],))])
    return result

def validate_approval(auth,freeze_sha,ledger,run_id):
    if (auth.get('approved_by_user') is not True or run_id not in (auth.get('run_ids') or [])
        or auth.get('plan_sha256')!=p.sha(p.HERE/'PLAN.json') or auth.get('freeze_sha256')!=freeze_sha
        or not auth.get('user_approval_text')):
        raise RuntimeError('User launch review has not approved this exact package')
    unknowns=[]
    for state in ledger.values():
        if state['own_calls']:raise RuntimeError('Run identity already used; no clock reset')
        for row in state['unresolved']:
            if row['state']!='unknown':raise RuntimeError('Unexpected unresolved request; preserve other work')
            unknowns.append(row['id'])
    if sorted(auth.get('accepted_retained_unknown_ids',[]))!=sorted(unknowns):
        raise RuntimeError('Occupied unknown requires explicit review; never release or replay here')

def verify_freeze():
    for path,expected in p.read(p.HERE/'FREEZE.json')['files'].items():
        if p.sha(path)!=expected:raise RuntimeError('Frozen input changed: '+path)
    if p.read(p.HERE/'OFFLINE_VALIDATION.json').get('passed') is not True:
        raise RuntimeError('Offline acceptance missing')
    return p.sha(p.HERE/'FREEZE.json')

def shell(root,name,args,timeout=180):
    from opus_transfer_hybrid_20261102.environment import ENV
    from rsiagent_return_v3.records import claim
    try:r=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env={**os.environ,**ENV})
    except (subprocess.TimeoutExpired,OSError) as exc:
        def string(value):return value.decode(errors='replace') if isinstance(value,bytes) else value or ''
        r=subprocess.CompletedProcess(args,-1,string(getattr(exc,'stdout','')),
            string(getattr(exc,'stderr',''))+'\nCONTROL_ERROR: '+type(exc).__name__)
    claim(Path(root)/(name+'.json'),dict(argv=args,returncode=r.returncode,stdout=r.stdout,stderr=r.stderr))
    return r

def admit_host(root):
    """Pre-identity admission: no VM, guest or model; failure leaves the run unused."""
    from opus_resource_admission_v2_20261103.admission import host_baseline
    from rsiagent_return_v3.records import claim,utc
    root.mkdir(parents=True,mode=0o700)
    before=shell(root,'VM_BEFORE',[COLIMA,'status','--profile','tb2'],60)
    if before.returncode==0 or 'not running' not in (before.stdout+before.stderr).lower():
        raise RuntimeError('VM not confirmed stopped; no ownership taken')
    end=time.time()+p.HOST_ADMISSION_MAX_WAIT+60
    def allowance(requested):
        left=end-time.time()
        if left<=0:raise TimeoutError('Host admission window ended; run identity unused')
        return min(requested,left)
    result=host_baseline(root/'HOST_BASELINE.jsonl',allowance,maximum=p.HOST_ADMISSION_MAX_WAIT)
    claim(root/'RESULT.json',dict(utc=utc(),run_identity_unused_until_pass=True,**result))
    return result

def run(*,run_id,output,admission_root,work_seconds,cleanup_seconds,limits,authorization,freeze,body,expected):
    """body(runtime,deadline,status) returns the stage result; expected(result) says it completed."""
    auth=p.read(authorization)
    validate_approval(auth,freeze,ledger_state(run_id),run_id)
    if output.exists():raise RuntimeError('Run directory exists; never overwrite or replay')
    from opus_transfer_hybrid_20261102.environment import ENV
    from rsiagent_return_v3.records import claim,save,utc
    from rsi_share_v33 import lanes,fence,tb2
    from llm.client import install_transport
    from .qemu import Monitor as PressureMonitor
    from .runtime import Runtime
    os.environ.update(ENV);os.umask(0o077)
    def command(name,args,timeout=180):return shell(output,name,args,timeout)
    runtime=monitor=awake=None;owned=False;failure=None;errors=[];result=None
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f=stack.enter_context(path.open('r+'));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        initial=ledger_state(run_id);validate_approval(auth,freeze,initial,run_id)
        stamp=admission_root/time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
        try:admission=admit_host(stamp)
        except BaseException as exc:
            claim(stamp/'FAILURE.json',dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:1200],
                run_identity_unused=True,vm_started=False,model_http=0))
            return 1
        output.mkdir(mode=0o700);start=time.time();deadline=start+work_seconds
        claim(output/'WORK_START.json',dict(utc=utc(),epoch=start,deadline=deadline,
            cleanup_deadline=deadline+cleanup_seconds,limits=limits,authorization=auth,line=p.LINE,
            freeze_sha256=freeze,initial_ledgers=initial,pid=os.getpid(),
            host_admission=dict(path=str(stamp),result=admission)))
        def status(stage):save(output/'STATUS.json',dict(utc=utc(),stage=stage,pid=os.getpid()))
        try:
            def allowance(requested):
                remaining=deadline-time.time()
                if remaining<=0:raise TimeoutError('Original preparation/run deadline reached')
                return min(requested,remaining)
            config=Path.home()/'.colima/tb2/colima.yaml'
            (output/'COLIMA_BEFORE.yaml').write_bytes(config.read_bytes())
            owned=True
            awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            status('starting_environment')
            if command('VM_START',[COLIMA,'start','--profile','tb2','--cpu',str(p.VM_CPUS),'--memory',str(p.VM_GIB)],300).returncode:
                raise RuntimeError('VM start failed')
            actual=command('VM_ACTUAL',[COLIMA,'list','--json'],60)
            profiles=[json.loads(line) for line in actual.stdout.splitlines()] if actual.returncode==0 else []
            if not any(row.get('name')=='tb2' and row.get('status')=='Running'
                       and row.get('memory')==p.VM_GIB*1024**3 and row.get('cpus')==p.VM_CPUS for row in profiles):
                raise RuntimeError('Actual VM configuration differs from this run\'s 6 CPU/8 GiB')
            guests=command('GUESTS_BEFORE',[DOCKER,'--context','colima-tb2','ps','-a','--format','{{.Names}}'],60)
            if guests.returncode or guests.stdout.strip():raise RuntimeError('Foreign guests preserved')
            (output/'COLIMA_AFTER.yaml').write_bytes(config.read_bytes())
            monitor=PressureMonitor(output,run_id);monitor.start()
            status('vm_warm_baseline')
            claim(output/'VM_ADMISSION.json',monitor.settle(allowance))
            runtime=Runtime(output,run_id,limits=limits,deadline=deadline,clients=(None,None))
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set());signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            fence.install_program_guard();tb2.install_guest_checks();install_transport(lanes.Router())
            result=body(runtime,deadline,status)
        except BaseException as exc:
            failure=dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:1200])
            claim(output/'FAILURE.json',failure)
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
                guests=command('GUESTS_AFTER',[DOCKER,'--context','colima-tb2','ps','-a','--format','{{.Names}}'],60)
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
                final=ledger_state(run_id)
                if any(initial[k]['historical']!=final[k]['historical'] for k in initial):errors.append('Foreign historical ledger state changed')
            except BaseException as exc:final=None;errors.append('Final ledger read: '+type(exc).__name__)
            elapsed=time.time()-start
            if elapsed>work_seconds+cleanup_seconds:errors.append('Original work/cleanup allowance exceeded')
            claim(output/'CLEANUP.json',dict(utc=utc(),passed=owned and stopped and not errors,
                errors=errors,resources=resources,vm_stopped=stopped,environment_owned=owned,
                elapsed_seconds=elapsed,ledgers=final))
            ok=not failure and not errors and expected(result)
            status('completed' if ok else 'stopped_requires_review')
    claim(output/'TERMINAL.json',dict(utc=utc(),failure=failure,cleanup_errors=errors,locks_released=True,
        result_summary=result if isinstance(result,dict) else dict(completed=result),no_automatic_additions=True))
    return 0 if ok else 1

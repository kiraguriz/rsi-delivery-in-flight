"""No automatic start: an authorization bound to this exact plan/freeze is required.

opus-sched-note2's owner path, unchanged except for this run's identity. The VM-stopped check and the 120 s
quiet-host window run before the run identity is consumed, so a noisy host leaves opus-sparql-note1 unused (no VM,
guest or model).

After the zero-model preflight and the technical gate, the writer turns the source attempt's public record into the
note and locks it with its markers (writer.py); only then do the thirty-two positions start. A writer failure ends the
run before any position.
"""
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
                historical=[dict(x) for x in db.execute('SELECT id,run_id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE id=?',(p.HISTORICAL_UNKNOWN_IDS[provider],))])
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
            if row['state']!='unknown':raise RuntimeError('Unexpected unresolved request; preserve other work')
            unknowns.append(row['id'])
    if sorted(auth.get('accepted_retained_unknown_ids',[]))!=sorted(unknowns):
        raise RuntimeError('Occupied unknown requires explicit review; never release or replay here')

def verify_package():
    for path,expected in p.read(p.HERE/'FREEZE.json')['files'].items():
        if p.sha(path)!=expected:raise RuntimeError('Frozen input changed: '+path)
    if p.read(p.HERE/'OFFLINE_VALIDATION.json').get('passed') is not True:
        raise RuntimeError('Offline acceptance missing')
    resource=p.read(p.RESOURCE_ACCEPTANCE)
    if not (resource.get('passed') is True and resource.get('vm_memory_gib')==p.VM_GIB
            and resource.get('concurrent_positions')==p.WORKERS
            and resource.get('model_http')==0 and resource.get('native_scores')==0):
        raise RuntimeError('Actual four-position capacity acceptance missing')
    for path in p.PRECEDENTS:
        if p.read(path).get('failure') is not None:
            raise RuntimeError('The same runtime or cap client has no clean precedent: '+str(path))
    return p.sha(p.HERE/'FREEZE.json')

def check():
    return dict(prepared=True,freeze_sha256=verify_package(),run_output_exists=p.OUTPUT.exists(),
        ledger=ledger_state(),pending=['Exact authorization file','The user checked the CPA Plus quota','Exclusive idle VM/global locks',
        'Quiet host window before run identity','Fresh zero-model preflight and technical gate'])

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

def main(authorization):
    freeze=verify_package();auth=p.read(authorization)
    validate_approval(auth,freeze,ledger_state())
    if p.OUTPUT.exists():raise RuntimeError('Run directory exists; never overwrite or replay')
    from opus_transfer_hybrid_20261102.environment import ENV
    from opus_resource_admission_v2_20261103.admission import PressureMonitor
    from opus_hard_screen_v7_20261104 import cpa_refusal
    from rsiagent_return_v3.records import claim,save,utc
    from rsi_share_v33 import lanes,fence,tb2
    from llm.client import install_transport
    from .runtime import Runtime
    from . import preflight,technical,campaign,diagnostics,writer
    from .campaign import accounted
    os.environ.update(ENV);os.umask(0o077)
    def command(name,args,timeout=180):return shell(p.OUTPUT,name,args,timeout)
    runtime=monitor=awake=None;owned=False;failure=None;errors=[];note=None
    result=dict(completed=[],interrupted_known=[],interrupted_unknown=[])
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f=stack.enter_context(path.open('r+'));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        initial=ledger_state();validate_approval(auth,freeze,initial)
        admission_root=p.ADMISSION_ROOT/time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
        try:admission=admit_host(admission_root)
        except BaseException as exc:
            claim(admission_root/'FAILURE.json',dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:1200],
                run_identity_unused=True,vm_started=False,model_http=0))
            return 1
        p.OUTPUT.mkdir(mode=0o700);start=time.time();deadline=start+p.WORK_SECONDS
        claim(p.OUTPUT/'WORK_START.json',dict(utc=utc(),epoch=start,deadline=deadline,
            cleanup_deadline=deadline+p.CLEANUP_SECONDS,limits=p.LIMITS,authorization=auth,
            freeze_sha256=freeze,initial_ledgers=initial,pid=os.getpid(),
            host_admission=dict(path=str(admission_root),result=admission)))
        def status(stage):save(p.OUTPUT/'STATUS.json',dict(utc=utc(),stage=stage,pid=os.getpid(),**result))
        try:
            def allowance(requested):
                remaining=deadline-time.time()
                if remaining<=0:raise TimeoutError('Original preparation/run deadline reached')
                return min(requested,remaining)
            config=Path.home()/'.colima/tb2/colima.yaml'
            (p.OUTPUT/'COLIMA_BEFORE.yaml').write_bytes(config.read_bytes())
            owned=True
            awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            status('starting_environment')
            if command('VM_START',[COLIMA,'start','--profile','tb2','--cpu',str(p.VM_CPUS),'--memory',str(p.VM_GIB)],300).returncode:
                raise RuntimeError('VM start failed')
            actual=command('VM_ACTUAL',[COLIMA,'list','--json'],60)
            profiles=[json.loads(line) for line in actual.stdout.splitlines()] if actual.returncode==0 else []
            if not any(row.get('name')=='tb2' and row.get('status')=='Running'
                       and row.get('memory')==p.VM_GIB*1024**3 and row.get('cpus')==p.VM_CPUS for row in profiles):
                raise RuntimeError('Actual VM configuration differs from validated 6 CPU/6 GiB')
            guests=command('GUESTS_BEFORE',['/opt/homebrew/bin/docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],60)
            if guests.returncode or guests.stdout.strip():raise RuntimeError('Foreign guests preserved')
            (p.OUTPUT/'COLIMA_AFTER.yaml').write_bytes(config.read_bytes())
            monitor=PressureMonitor(p.OUTPUT,p.RUN_ID);monitor.start()
            status('vm_warm_baseline')
            claim(p.OUTPUT/'VM_ADMISSION.json',monitor.settle(allowance))
            runtime=Runtime(p.OUTPUT,p.RUN_ID,limits=p.LIMITS,deadline=deadline,clients=(None,None))
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set());signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            fence.install_program_guard();tb2.install_guest_checks();install_transport(lanes.Router())
            status('zero_model_preflight');images=preflight.run(runtime)
            claim(p.OUTPUT/'MODEL_GATE.json',dict(utc=utc(),preflight_sha256=p.sha(p.OUTPUT/'PREFLIGHT.json'),
                images=images,first_model_not_yet_sent=True))
            runtime.luna,runtime.haiku,runtime.combined=cpa_refusal.create_clients(p.OUTPUT/'transport',run_id=p.RUN_ID,
                limits=p.LIMITS,deadline=deadline,guard=runtime.guard)
            diagnostics.install(runtime.haiku,p.OUTPUT)
            status('technical_preflight');technical.run(runtime)
            status('writer');material=writer.write_note(runtime)
            note=dict(sha256=material['sha256'],chars=len(material['text']),lock_sha256=p.sha(p.OUTPUT/'NOTE_LOCK.json'))
            status('thirty_two_positions_four_at_once')
            result=campaign.run(runtime,images=images,material=material)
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
            status('completed' if not failure and not errors and accounted(result) else 'stopped_requires_review')
    claim(p.OUTPUT/'TERMINAL.json',dict(utc=utc(),failure=failure,cleanup_errors=errors,locks_released=True,
        result=result,all_positions_accounted=accounted(result),note=note,
        unstarted=[r['id'] for r in p.positions() if not (p.OUTPUT/'positions'/r['id']/'START.json').exists()],
        no_automatic_additions=True))
    return 0 if not failure and not errors and accounted(result) else 1

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');parser.add_argument('--authorization',type=Path)
    args=parser.parse_args()
    if args.check:print(json.dumps(check(),ensure_ascii=False,indent=2))
    elif args.authorization:raise SystemExit(main(args.authorization))
    else:parser.error('Preparation does not authorize launch; use --check or an explicitly approved authorization file')

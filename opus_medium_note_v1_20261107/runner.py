"""The re-screen's owner path; the committed LOCK.json (and SOURCES.json) take the place of the file freeze.

Order after the VM is up: zero-model preflight (images, then the grader's reverse check), clients, technical gate (Haiku
file check, one Luna request at medium), the two writer notes and the fixed E text (locked before any position), positions.

The VM-stopped check and the 120 s quiet-host window run before the run identity is consumed, so a noisy host leaves the run
unused (no VM, guest or model). The VM's configuration is put back after it stops.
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

def validate_approval(auth,ledger):
    if auth.get('approved_by_user') is not True or auth.get('run_family')!='opus-medium-note' or not auth.get('user_approval_text'):
        raise RuntimeError('No approval on file')
    for provider,state in ledger.items():
        if state['own_calls']:raise RuntimeError('Run identity already used; no clock reset')
        for row in state['unresolved']:
            raise RuntimeError('An open request on the shared ledger; preserve it and review: '+row['id'])

def verify_package():
    """The commit is the freeze: LOCK.json matches the protocol, and the whole package is committed before the first request."""
    if p.read(p.HERE/'LOCK.json')!=json.loads(json.dumps(p.lock())):
        raise RuntimeError('LOCK.json differs from the protocol')
    from .writer import pin_sources
    if p.read(p.HERE/'SOURCES.json')!=json.loads(json.dumps(pin_sources())):
        raise RuntimeError('SOURCES.json differs from the public records')
    def git(*args):return subprocess.run(['/usr/bin/git','-C',str(p.HERE),*args],capture_output=True,text=True,check=True).stdout
    if git('status','--porcelain','--','.').strip():
        raise RuntimeError('Package not committed; the rule must be committed before the first request')
    return git('rev-parse','HEAD').strip()

def luna_used():
    """The shared Luna ledger against both lines' $20 ceiling: settled estimates plus the risk still kept for everything else (released unknowns too)."""
    with sqlite3.connect(p.LEDGERS['luna'].as_uri()+'?mode=ro',uri=True) as db:
        settled,risk=db.execute("SELECT COALESCE(SUM(CASE WHEN state IN ('known','rejected') THEN estimated_usd ELSE 0 END),0),"
            "COALESCE(SUM(CASE WHEN state IN ('known','rejected') THEN 0 ELSE reserved_usd END),0) FROM calls").fetchone()
    return dict(settled_usd=round(settled,3),unsettled_risk_usd=round(risk,3),with_risk_usd=round(settled+risk,3))

def check():
    """Read-only: takes no lock and starts nothing."""
    return dict(run_id=p.RUN_ID,commit=verify_package(),run_output_exists=p.OUTPUT.exists(),rows=len(p.remaining()),
        ledger=ledger_state(),luna_used=luna_used())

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

def disk_free(command):
    """opus-task-env-check2's check: stops only on a clear shortage; an unreadable figure is recorded."""
    out=command('VM_DISK',[COLIMA,'ssh','--profile','tb2','--','df','-B1','--output=avail','/var/lib/docker'],60)
    lines=out.stdout.split()
    free=int(lines[-1]) if out.returncode==0 and lines and lines[-1].isdigit() else None
    if free is not None and free<p.MIN_FREE_GIB*1024**3:
        raise RuntimeError('Too little VM disk for these tasks')
    return free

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

def campaign_kinds():
    from .campaign import KINDS
    return KINDS

def main(authorization):
    freeze=verify_package();auth=p.read(authorization)
    validate_approval(auth,ledger_state())
    if p.OUTPUT.exists():raise RuntimeError('Run directory exists; never overwrite or replay')
    from opus_transfer_hybrid_20261102.environment import ENV
    from opus_hard_screen_v7_20261104 import diagnostics
    from rsiagent_return_v3.records import claim,save,utc
    from rsi_share_v33 import lanes,fence,tb2
    from llm.client import install_transport
    from .runtime import Runtime
    from . import preflight,technical,campaign,persist,writer
    from .pressure import Monitor
    from .campaign import accounted
    os.environ.update(ENV);os.umask(0o077)
    def command(name,args,timeout=180):return shell(p.OUTPUT,name,args,timeout)
    runtime=monitor=awake=before_config=None;owned=False;failure=None;errors=[]
    result={k:[] for k in campaign_kinds()}
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f=stack.enter_context(path.open('r+'));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        initial=ledger_state();validate_approval(auth,initial)
        admission_root=p.ADMISSION_ROOT/time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
        try:admission=admit_host(admission_root)
        except BaseException as exc:
            claim(admission_root/'FAILURE.json',dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:1200],
                run_identity_unused=True,vm_started=False,model_http=0))
            return 1
        p.OUTPUT.mkdir(mode=0o700);start=time.time();deadline=start+p.WORK_SECONDS;rows=p.remaining()
        claim(p.OUTPUT/'WORK_START.json',dict(utc=utc(),epoch=start,deadline=deadline,
            cleanup_deadline=deadline+p.CLEANUP_SECONDS,limits=p.LIMITS,authorization=auth,
            commit=freeze,lock_sha256=p.sha(p.HERE/'LOCK.json'),rows=[r['id'] for r in rows],initial_ledgers=initial,pid=os.getpid(),
            host_admission=dict(path=str(admission_root),result=admission)))
        def status(stage):save(p.OUTPUT/'STATUS.json',dict(utc=utc(),stage=stage,pid=os.getpid(),**result))
        try:
            def allowance(requested):
                remaining=deadline-time.time()
                if remaining<=0:raise TimeoutError('Original preparation/run deadline reached')
                return min(requested,remaining)
            config=Path.home()/'.colima/tb2/colima.yaml'
            before_config=config.read_bytes();(p.OUTPUT/'COLIMA_BEFORE.yaml').write_bytes(before_config)
            owned=True
            awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            status('starting_environment')
            if command('VM_START',[COLIMA,'start','--profile','tb2','--cpu',str(p.VM_CPUS),'--memory',str(p.VM_GIB)],300).returncode:
                raise RuntimeError('VM start failed')
            actual=command('VM_ACTUAL',[COLIMA,'list','--json'],60)
            profiles=[json.loads(line) for line in actual.stdout.splitlines()] if actual.returncode==0 else []
            if not any(row.get('name')=='tb2' and row.get('status')=='Running'
                       and row.get('memory')==p.VM_GIB*1024**3 and row.get('cpus')==p.VM_CPUS for row in profiles):
                raise RuntimeError('Actual VM configuration differs from the planned one')
            guests=command('GUESTS_BEFORE',['/opt/homebrew/bin/docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],60)
            if guests.returncode or guests.stdout.strip():raise RuntimeError('Foreign guests preserved')
            (p.OUTPUT/'COLIMA_AFTER.yaml').write_bytes(config.read_bytes())
            claim(p.OUTPUT/'VM_DISK_FREE.json',dict(free_bytes=disk_free(command)))
            monitor=Monitor(p.OUTPUT,p.RUN_ID);monitor.start()
            status('vm_warm_baseline')
            claim(p.OUTPUT/'VM_ADMISSION.json',monitor.settle(allowance))
            runtime=Runtime(p.OUTPUT,p.RUN_ID,limits=p.LIMITS,deadline=deadline,clients=(None,None))
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set());signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            fence.install_program_guard();tb2.install_guest_checks();install_transport(lanes.Router())
            status('zero_model_preflight');images=preflight.run(runtime)
            claim(p.OUTPUT/'MODEL_GATE.json',dict(utc=utc(),preflight_sha256=p.sha(p.OUTPUT/'PREFLIGHT.json'),
                images=images,first_model_not_yet_sent=True))
            runtime.luna,runtime.haiku,runtime.combined=persist.create_clients(p.OUTPUT/'transport',run_id=p.RUN_ID,
                limits=p.LIMITS,deadline=deadline,guard=runtime.guard)
            diagnostics.install(runtime.haiku,p.OUTPUT)
            status('technical_preflight');technical.run(runtime)
            status('notes')
            if not writer.reuse_earlier(runtime):
                for name in p.TASKS:writer.write_note(runtime,name)
                claim(p.OUTPUT/'notes'/'E.json',writer.encouragement())
            claim(p.OUTPUT/'NOTES_LOCKED.json',dict(utc=utc(),positions_started=0,scores_read=False,
                notes={n:p.sha(p.OUTPUT/'notes'/p.SHORT[n]/'NOTE.json') for n in p.TASKS},encouragement=p.sha(p.OUTPUT/'notes'/'E.json')))
            status('positions')
            result=campaign.run(runtime,images=images,rows=rows)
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
                elif before_config is not None:
                    try:config.write_bytes(before_config)
                    except OSError as exc:errors.append('VM configuration not restored: '+type(exc).__name__)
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
        result=result,all_positions_accounted=accounted(result),
        unstarted=[r for r in (result.get('rows') or [x['id'] for x in rows]) if not (p.OUTPUT/'positions'/r/'START.json').exists()],
        no_automatic_additions=True))
    return 0 if not failure and not errors and accounted(result) else 1

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');parser.add_argument('--authorization',type=Path)
    args=parser.parse_args()
    if args.check:print(json.dumps(check(),ensure_ascii=False,indent=2))
    elif args.authorization:raise SystemExit(main(args.authorization))
    else:parser.error('Use --check or --authorization')

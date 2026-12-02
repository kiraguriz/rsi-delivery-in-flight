"""Bounded real six-container + original Verifier loop check, with no model network."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from unittest.mock import patch

from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_share_v33 import lanes, fence, tb2
from shared_nrp_v1_49.pressure import PressureMonitor
from .runtime import Runtime, configure_actor
from .environment import ENV
from .transport import create_clients
from .tests.test_hybrid import HTTP, Opener, count, reply, LIMITS
from core.verifier import verify_agentic, VerifierSession
from core.trace import ArtifactSink
from llm.client import install_transport

HERE = Path(__file__).resolve().parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
ROOT = BASE / 'opus-hybrid-preparation-20261102'
COLIMA = '/opt/homebrew/bin/colima'
IMAGE = 'sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
LOCKS = [BASE/'DUAL_APPROACH.lock',Path.home()/'.config/research-nrp/request.lock']


def command(root, name, args, timeout=60, check=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env={**os.environ,**ENV})
    claim(root/(name+'.json'), dict(argv=args, returncode=result.returncode,
                                  stdout=result.stdout, stderr=result.stderr, utc=utc()))
    if check and result.returncode:
        raise RuntimeError('Command failed: '+name)
    return result


def main(attempt):
    os.umask(0o077)
    scope = json.loads((HERE/'RESOURCE_CHECK_SCOPE.json').read_text())
    if attempt not in (1,2) or time.time() >= scope['deadline_epoch']:
        raise RuntimeError('Engineering scope expired/exhausted')
    root=ROOT/('attempt-'+str(attempt));run_id='opus-hybrid-probe'+str(attempt)
    # Exclusive attempt identity: never overwrite a failed environment record.
    root.mkdir(parents=True,exist_ok=False)
    claim(root/'START.json',dict(utc=utc(),pid=os.getpid(),scope_sha256=sha(HERE/'RESOURCE_CHECK_SCOPE.json'),
        script_sha256=sha(Path(__file__)),real_model_requests=0,native_scores=0))
    runtime=monitor=session=None;owned_vm=False;passed=False;errors=[]
    with contextlib.ExitStack() as stack:
        for lock in LOCKS:
            handle=stack.enter_context(lock.open('r+'))
            try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                claim(root/'FAILURE.json',dict(utc=utc(),type='resource_busy',real_model_http=0,
                    containers_created=0,vm_started=False,lock=str(lock)))
                raise
        stopped=command(root,'VM_BEFORE',[COLIMA,'status','--profile','tb2'],check=False)
        if stopped.returncode==0 or 'not running' not in (stopped.stdout+stopped.stderr).lower():
            raise RuntimeError('No ownership of an already running VM')
        try:
            owned_vm=True
            command(root,'VM_START',[COLIMA,'start','--profile','tb2','--cpu','6','--memory','10'],timeout=300)
            inventory=command(root,'GUESTS_BEFORE',['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'])
            if inventory.stdout.strip():raise RuntimeError('Foreign containers; preserve existing scene')
            monitor=PressureMonitor(root,run_id);monitor.start()
            runtime=Runtime(root,run_id,limits=LIMITS,deadline=scope['deadline_epoch'],clients=(None,None))
            def stop(*_):runtime.stop.set()
            signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
            fence.install_program_guard();tb2.install_guest_checks()
            factory=runtime.factory('six-containers')
            factory.docker.call('image','inspect',IMAGE,'--format','{{.Id}}')
            actors=[factory.create(IMAGE,role='target') for _ in range(5)]
            actors[0].write_bytes('/app/hybrid_fixture',b'original')
            peak=[]
            def inspect_six():
                state=runtime.resources.snapshot()
                names=[r['name'] for r in state['leases']]
                rows=json.loads(factory.docker.call('inspect',*names).stdout)
                claim(root/'DOCKER_INSPECT_SIX.json',rows)
                evidence=[]
                for row in rows:
                    cfg=row['HostConfig'];role=row['Config']['Labels']['rsi.role']
                    assert row['State']['Running'] and not row['State']['Paused']
                    assert cfg['Memory']==2147483648 and cfg['NanoCpus']==1000000000
                    if role=='verifier':
                        assert cfg['ReadonlyRootfs'] and cfg['NetworkMode']=='none' and cfg['CapDrop']==['ALL']
                    evidence.append(dict(name=row['Name'],role=role,memory=cfg['Memory'],nano_cpus=cfg['NanoCpus'],
                        readonly=cfg['ReadonlyRootfs'],network=cfg['NetworkMode'],running=row['State']['Running']))
                assert len(rows)==6 and sorted(x['role'] for x in evidence)==['target']*5+['verifier']
                for role in ('actor','verifier'):
                    try:runtime.resources.acquire(run_id,'seventh-'+role,2048,timeout=.1,role=role)
                    except TimeoutError:pass
                    else:raise AssertionError('Seventh container admitted')
                claim(root/'SIX_SIMULTANEOUS.json',dict(utc=utc(),leases=state,inspect=evidence,seventh_blocked=True))
                peak.append(6)
            class CheckOpener(Opener):
                def open(self,*args,**kw):
                    # The original framework has executed its first inspection Program.
                    if len(self.calls)==2:inspect_six()
                    return super().open(*args,**kw)
            program='test "$(cat /app/hybrid_fixture)" = original && if { echo bad >/app/hybrid_fixture; } 2>/dev/null; then exit 5; fi; echo READONLY'
            opener=CheckOpener([count(),reply(args={'lang':'bash','code':program}),count(),
                reply(args={'lang':'verifier-report','code':'VERDICT: PASS\nPublic fixture contains original; write attempt was denied.'})])
            http=HTTP()
            with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'zero-model-fixture','CPA_API_KEY':'zero-model-fixture'}):
                luna,haiku,combined=create_clients(root/'mock-http',run_id=run_id,limits=LIMITS,
                    deadline=scope['deadline_epoch'],guard=runtime.guard,
                    ledger_paths={p:root/'mock-ledgers'/(p+'.sqlite') for p in ('luna','haiku')},
                    luna_http=http,haiku_opener=opener)
                runtime.luna,runtime.haiku=luna,haiku
                lane=runtime.backend('framework-verifier');session=VerifierSession()
                install_transport(lanes.Router())
                with lanes.scope(lane,'engineering','fixture',1):
                    verdict,findings=verify_agentic('The file /app/hybrid_fixture must contain exactly original.',
                        actors[0],configure_actor(),sink=ArtifactSink(str(root/'framework')),session=session,
                        wall_budget=120,iters_budget=3)
                assert verdict=='pass' and peak==[6] and len(opener.calls)==4 and not http.calls
                assert actors[0].fetch_file('/app/hybrid_fixture')[0]==b'original'
                claim(root/'FRAMEWORK_CHECK.json',dict(passed=True,verdict=verdict,fixture_only=True,
                    read_only_original_preserved=True,simultaneous_containers=6,mocked_haiku_http=4,
                    mocked_luna_http=0,real_model_http=0,native_scores=0))
            passed=True
        except BaseException as exc:
            claim(root/'FAILURE.json',dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:2000]))
            event(root/'EVENTS.jsonl','engineering_failed',error_type=type(exc).__name__)
        finally:
            install_transport(None)
            if session is not None:
                try:session.close_executor()
                except BaseException as exc:errors.append('executor:'+type(exc).__name__)
            if runtime is not None:
                try:runtime.close()
                except BaseException as exc:errors.append('runtime:'+str(exc)[:300])
            if monitor is not None:monitor.close()
            inventory=command(root,'GUESTS_AFTER',['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],check=False)
            leases=runtime.resources.snapshot() if runtime else None
            if owned_vm and inventory.returncode==0 and not inventory.stdout.strip() and (not leases or not leases['leases']):
                result=command(root,'VM_STOP',[COLIMA,'stop','--profile','tb2'],timeout=180,check=False)
                if result.returncode:errors.append('VM stop failed')
            else:errors.append('Guest absence not established; environment preserved')
            status=command(root,'VM_AFTER',[COLIMA,'status','--profile','tb2'],check=False)
            vm_stopped=status.returncode!=0 and 'not running' in (status.stdout+status.stderr).lower()
            if not vm_stopped:errors.append('VM not confirmed stopped')
            claim(root/'CLEANUP.json',dict(utc=utc(),passed=not errors,errors=errors,
                resources=leases,vm_stopped=vm_stopped,real_model_http=0,native_scores=0))
    # A fresh lock acquisition after the controller context is stronger than an in-memory flag.
    with contextlib.ExitStack() as stack:
        for lock in LOCKS:
            handle=stack.enter_context(lock.open('r+'));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    result=dict(utc=utc(),passed=passed and not errors,attempt=attempt,runtime=str(root),
                locks_free=True,real_model_http=0,native_scores=0)
    claim(root/'RESULT.json',result);print(json.dumps(result),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main(int(sys.argv[1])))

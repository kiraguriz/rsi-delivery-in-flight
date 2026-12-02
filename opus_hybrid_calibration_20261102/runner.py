"""One finite owned window. Candidate gate precedes the three-position live stage."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import time

from . import protocol as p
from .runtime import Runtime,preserve_rootfs,execute_probe
from .oracles import judge_public_fixture
from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_transfer_hybrid_20261102.transport import create_clients
from opus_transfer_hybrid_20261102.environment import ENV
from opus_transfer_hybrid_20261102.resource_smoke import command,LOCKS,COLIMA
from shared_nrp_v1_49.pressure import PressureMonitor
from rsiagent_return_v3.records import claim,save,sha,utc
from rsiagent_return_v3.prepare import verify_files
from rsi_share_v33 import lanes,fence,tb2
from core.verifier import VerifierSession,verify_agentic
from core.trace import ArtifactSink
from llm.client import install_transport
from claude_platform_v1.client import Result as ScriptedResult

BASE=p.ROOT.parent
HANDOFF=BASE/'OPUS_CODEX_HANDOFF_20261102.json'


def read(path):return json.loads(Path(path).read_text())


def status(stage,**extra):
    save(p.ROOT/'STATUS.json',dict(stage=stage,utc=utc(),pid=os.getpid(),
        started_at=p.AUTH['work_start_epoch'],deadline=p.AUTH['deadline_epoch'],**extra))


def own_unsettled(runtime):
    result=[]
    if not runtime.combined:return result
    for provider,path in runtime.combined.paths.items():
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
            result.extend(dict(provider=provider,id=r[0],state=r[1]) for r in db.execute(
                "SELECT id,state FROM calls WHERE run_id=? AND state IN ('pending','unknown','known_missing_usage')",(p.RUN_ID,)))
    return result


def checked_script(vm,code,path,timeout=120):
    trace=vm.run_script('bash',code,timeout=timeout)
    claim(path,dict(utc=utc(),code=code,stdout=trace.stdout,exit_code=trace.exit_code,seconds=trace.secs))
    if trace.exit_code:raise RuntimeError('Public setup/observation failed: '+str(path))
    return trace


START_SERVICE='rm -f /run/nginx.pid; nginx -t && nginx'
STATIC_CHECK='''set -eu
test -d /var/www/html
test -f /etc/nginx/conf.d/benchmark-site.conf
test ! -e /etc/nginx/sites-enabled/default
nginx -T
ls -l /var/www/html /var/log/nginx
'''


def framework_probe(vm,root,op):
    """Same real executor and native codec, deterministic local replies, zero HTTP."""
    from .transport import Haiku
    class ScriptedClient:
        cfg=dict(max_output_tokens=128000)
        def __init__(self):self.calls=0
        def generate(self,**kwargs):
            self.calls+=1
            action=dict(lang='bash',code="rsi-calibration-probe '"+json.dumps(dict(op=op))+"'") if self.calls==1 else dict(
                lang='verifier-report',code='VERDICT: UNVERIFIED\nSynthetic plumbing test only; not a scientific judgement.')
            return ScriptedResult('scripted-'+str(self.calls),dict(cost={'estimated_usd':0}),dict(stop_reason='tool_use',content=[
                dict(type='tool_use',id='scripted'+str(self.calls),name='program',input=action)]))
    client=ScriptedClient();backend=Haiku(root/'mock-transport',run_id=p.RUN_ID,client=client,
        **p.LIMITS,max_seconds=120,lane='zero-model-probe')
    session=VerifierSession();before=vm.factory.probe_count
    try:
        with lanes.scope(lanes.Lane('zero-model-probe',backend.chat),'qualification','fixture',0):
            verdict,_=verify_agentic(p.public_task(vm.factory.task)['instruction'],vm,configure_actor(),
                sink=ArtifactSink(str(root/'mock-framework')),session=session,wall_budget=120,iters_budget=3)
        if verdict!='unverified' or client.calls!=2 or vm.factory.probe_count!=before+1:
            raise RuntimeError('Original verifier did not execute the fixed workload route')
        claim(root/'FRAMEWORK_PROBE.json',dict(utc=utc(),passed=True,real_model_http=0,scripted_turns=2,
            scientific_judgment=False,verdict=verdict,probe_count=vm.factory.probe_count))
    finally:session.close_executor()


def qualify(runtime):
    images={};results=[]
    for task,fixture in zip(p.TASKS,('git.sh','nginx.sh')):
        f=runtime.factory('build-'+fixture[:-3],task=task)
        image=p.IMAGE_IDS[task]
        actual=f.docker.call('image','inspect',image,'--format','{{.Id}}').stdout.decode().strip()
        if actual!=image:raise RuntimeError('Pinned native source image changed')
        vm=f.create(image,role='preflight')
        checked_script(vm,'test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock',f.output/'CLEAN.json')
        checked_script(vm,(p.HERE/'fixtures'/fixture).read_text(),f.output/'INSTALL.json',timeout=480)
        checked_script(vm,'nginx -s quit; sleep 1',f.output/'STOP_SERVICE.json')
        base=f.snapshot(vm);vm.close()
        for candidate in [c for c in p.CANDIDATES if c['task']==task]:
            runtime.guard();cf=runtime.factory('qualification-'+candidate['id'],task=task)
            cv=cf.create(base,role='preflight');root=cf.output
            if candidate['mutation']:
                code=candidate['mutation']
                if code=='remove_user_agent_quotes':
                    code="python3 - <<'PY'\nfrom pathlib import Path\np=Path('/etc/nginx/nginx.conf');s=p.read_text();a='\"$http_user_agent\"';assert s.count(a)==1;p.write_text(s.replace(a,'$http_user_agent'))\nPY"
                checked_script(cv,code,root/'MUTATION.json')
            # Snapshot before probes modify natural workload state. Restore service on each fresh clone.
            tag=cf.snapshot(cv)
            image_id=cf.docker.call('image','inspect',tag,'--format','{{.Id}}').stdout.decode().strip()
            initial=preserve_rootfs(cv,root/'candidate','BEFORE')
            checked_script(cv,START_SERVICE,root/'START_SERVICE.json')
            static=checked_script(cv,STATIC_CHECK,root/'PUBLIC_STATIC.json')
            tr=execute_probe(cv,candidate['probe'])
            verdict=judge_public_fixture(candidate,tr.stdout)
            if tr.exit_code:verdict['qualified']=False
            framework_probe(cv,root,candidate['probe'])
            preserve_rootfs(cv,root/'candidate','AFTER')
            claim(root/'QUALIFICATION.json',dict(candidate=candidate,**verdict))
            results.append(dict(candidate=candidate,**verdict,image=tag,image_id=image_id,
                archive=initial,static_sha256=sha(root/'PUBLIC_STATIC.json')))
            images[candidate['id']]=tag
            cv.close()
    claim(p.ROOT/'QUALIFICATION.json',dict(utc=utc(),passed=all(r['qualified'] for r in results),
        model_calls=0,results=results,public_only=True,original_deadline=p.AUTH['deadline_epoch']))
    if not all(r['qualified'] for r in results):raise RuntimeError('Public fixture qualification failed; no model calls')
    return images


def cell(runtime,row,images):
    candidate=next(c for c in p.CANDIDATES if c['id']==row['candidate'])
    root=p.ROOT/'positions'/row['id'];factory=runtime.factory(row['id'],task=candidate['task'])
    vm=None;session=VerifierSession();started=time.time();outcome=None;error=None
    claim(root/'START.json',dict(row,utc=utc(),epoch=started,fresh_history=True,
        candidate_image=images[row['candidate']],model_freeze_sha256=sha(p.ROOT/'MODEL_FREEZE.json')))
    try:
        expected=next(r['image_id'] for r in read(p.ROOT/'QUALIFICATION.json')['results'] if r['candidate']['id']==candidate['id'])
        actual=factory.docker.call('image','inspect',images[row['candidate']],'--format','{{.Id}}').stdout.decode().strip()
        if actual!=expected:raise RuntimeError('Frozen candidate image changed')
        vm=factory.create(images[row['candidate']],role='target')
        checked_script(vm,START_SERVICE,root/'START_SERVICE.json')
        preserve_rootfs(vm,root/'candidate','BEFORE')
        lane=runtime.backend(row['id'])
        if row['arm']=='luna':lane.send=lane.backend.actor.chat
        with lanes.scope(lane,'fixed_verifier',row['id'],2026110201):
            verdict,findings=verify_agentic(p.public_task(candidate['task'])['instruction'],vm,
                configure_actor(),sink=ArtifactSink(str(root/'public')),session=session,
                wall_budget=900,iters_budget=30)
        outcome=dict(verdict=verdict,findings=findings)
    except BaseException as exc:
        error=dict(type=type(exc).__name__,detail=str(exc)[:1600])
    finally:
        session.close_executor()
        if vm is not None:
            preserve_rootfs(vm,root/'candidate','AFTER')
            vm.close()
        claim(root/'RESULT.json',dict(row,utc=utc(),elapsed_seconds=time.time()-started,
            outcome=outcome,error=error))
    if own_unsettled(runtime):raise RuntimeError('Own unresolved HTTP; whole run stops without replay')
    if error:raise RuntimeError('Technical failure retained; review required before remaining cells')


def model_freeze(images):
    freeze=read(p.HERE/'CODE_FREEZE.json');verify_files(freeze['files'])
    claim(p.ROOT/'MODEL_FREEZE.json',dict(utc=utc(),files=freeze['files'],proposal=p.proposal(),
        images=images,qualification_sha256=sha(p.ROOT/'QUALIFICATION.json'),
        authorization_sha256=sha(p.HERE/'AUTHORIZATION.json'),labels_frozen_before_first_model=True))


def main():
    os.umask(0o077);os.environ.update(ENV)
    verify_files(read(p.HERE/'CODE_FREEZE.json')['files'])
    if read(p.HERE/'OFFLINE_VALIDATION.json').get('passed') is not True:raise RuntimeError('Offline validation required')
    if not HANDOFF.exists():raise RuntimeError('Other whole run has not handed off')
    # The marker must be accompanied by fresh lock, process and empty-guest checks below.
    claim(p.ROOT/'HANDOFF_READ.json',dict(utc=utc(),path=str(HANDOFF),sha256=sha(HANDOFF),content=read(HANDOFF)))
    claim(p.ROOT/'CONTROLLER_START.json',dict(utc=utc(),pid=os.getpid(),original_clock=p.AUTH['work_start_epoch']))
    runtime=monitor=None;owned=False;errors=[];failure=None
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            handle=stack.enter_context(path.open('r+'));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        before=command(p.ROOT,'VM_BEFORE',[COLIMA,'status','--profile','tb2'],check=False)
        if before.returncode==0 or 'not running' not in (before.stdout+before.stderr).lower():
            raise RuntimeError('Existing VM is not ours')
        try:
            if time.time()>=p.AUTH['deadline_epoch']-2400:raise RuntimeError('Insufficient original clock for bounded run')
            owned=True
            command(p.ROOT,'VM_START',[COLIMA,'start','--profile','tb2','--cpu','6','--memory','10'],timeout=300)
            guests=command(p.ROOT,'GUESTS_BEFORE',['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'])
            if guests.stdout.strip():raise RuntimeError('Foreign guests found; preserve scene')
            monitor=PressureMonitor(p.ROOT,p.RUN_ID);monitor.start()
            runtime=Runtime(p.ROOT,p.RUN_ID,limits=p.LIMITS,deadline=p.AUTH['deadline_epoch'],clients=(None,None))
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set());signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            fence.install_program_guard();tb2.install_guest_checks();install_transport(lanes.Router())
            status('zero_model_qualification');images=qualify(runtime)
            model_freeze(images)
            runtime.luna,runtime.haiku,runtime.combined=create_clients(p.ROOT/'transport',run_id=p.RUN_ID,
                limits=p.LIMITS,deadline=p.AUTH['deadline_epoch'],guard=runtime.guard)
            for index,row in enumerate(p.CELLS):
                status('checker_calibration',active=row,completed=index);runtime.guard();cell(runtime,row,images)
                claim(p.ROOT/'ledger_snapshots'/f'{index+1:02d}.json',runtime.combined.snapshot())
            status('awaiting_public_witness_gate',completed=8)
            while not (p.ROOT/'GATE.json').exists():runtime.guard();time.sleep(1)
            gate=read(p.ROOT/'GATE.json')
            if gate.get('passed') is True:
                from .live import run_live
                status('live_calibration');run_live(runtime)
            else:
                claim(p.ROOT/'LIVE_NOT_STARTED.json',dict(utc=utc(),positions=p.LIVE,reason='Checker gate failed',gate_sha256=sha(p.ROOT/'GATE.json')))
        except BaseException as exc:
            failure=dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:2000])
            claim(p.ROOT/'FAILURE.json',failure)
        finally:
            install_transport(None)
            if runtime:
                if runtime.combined:
                    claim(p.ROOT/'FINAL_LEDGER.json',dict(runtime.combined.snapshot(),unsettled=own_unsettled(runtime)))
                try:runtime.close()
                except BaseException as exc:errors.append('runtime:'+str(exc)[:500])
            if monitor:monitor.close()
            guests=command(p.ROOT,'GUESTS_AFTER',['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],check=False)
            resources=runtime.resources.snapshot() if runtime else None
            if owned and guests.returncode==0 and not guests.stdout.strip() and (not resources or not resources['leases']):
                stop=command(p.ROOT,'VM_STOP',[COLIMA,'stop','--profile','tb2'],timeout=180,check=False)
                if stop.returncode:errors.append('VM stop failed')
            else:errors.append('Absence not established; scene retained')
            after=command(p.ROOT,'VM_AFTER',[COLIMA,'status','--profile','tb2'],check=False)
            stopped=after.returncode!=0 and 'not running' in (after.stdout+after.stderr).lower()
            if not stopped:errors.append('VM stop not verified')
            claim(p.ROOT/'CLEANUP.json',dict(utc=utc(),errors=errors,passed=not errors,resources=resources,vm_stopped=stopped))
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            handle=stack.enter_context(path.open('r+'));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    status('finished',failure=failure,cleanup_errors=errors)
    claim(p.ROOT/'TERMINAL.json',dict(utc=utc(),locks_free=True,failure=failure,cleanup_errors=errors,
        not_started_cells=[r for r in p.CELLS if not (p.ROOT/'positions'/r['id']/'START.json').exists()],
        not_started_live=[r for r in p.LIVE if not (p.ROOT/'positions'/r['id']/'START.json').exists()]))
    return 1 if failure or errors else 0


if __name__=='__main__':raise SystemExit(main())

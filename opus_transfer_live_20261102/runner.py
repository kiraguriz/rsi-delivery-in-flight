"""Finite new controller. Holds the existing global locks and reuses frozen CPA/TB2 adapters.

Never starts an old manager, reopens a closed core, replays an unknown or resets a clock.
The new controller owns only its namespaced resources and fresh output directory.
"""
import concurrent.futures
import contextlib
import dataclasses
import fcntl
import json
import os
from pathlib import Path
import random
import signal
import sqlite3
import subprocess
import threading
import time

from rsiagent_return_v3.bootstrap import activate
activate()
from core.actor import build_system, SUMMARIZER_SYSTEM
from core.loop import run_with_resume
from core.trace import ArtifactSink
from llm.client import install_transport
from rsiagent_return_v3.docker_vm import Factory
from rsiagent_return_v3.records import claim, event, save, sha, tree, utc
from rsiagent_return_v3.prepare import verify_files
from shared_nrp_v1.resources import Resources
from rsi_share_v33 import tb2, fence, transport, lanes
from rsi_share_v33.client import Client, ROUTE, KnownIncompleteAssessment
from model_providers_v2 import responses
from verifier_calibration_20261101.successor import role_config
from . import protocol as p
from .mechanism import CURRENT, Board, Delivery, WRITER_SYSTEM, public_source, review_material, validate_note

LEDGER = Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3')
COLIMA = '/opt/homebrew/bin/colima'


def ledger_snapshot():
    with sqlite3.connect(LEDGER.resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        unknowns = [dict(x) for x in db.execute("SELECT id,run_id,state,reserved_tokens,reserved_usd "
                    "FROM calls WHERE state IN ('pending','unknown','known_missing_usage')")]
        totals = dict(db.execute('SELECT COUNT(*) n, COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) usd, '
                  'COALESCE(SUM(COALESCE(actual_tokens,reserved_tokens)),0) tokens FROM calls').fetchone())
        own = [dict(x) for x in db.execute('SELECT id,run_id,operation,state,reserved_tokens,reserved_usd,'
                    'actual_tokens,estimated_usd,created FROM calls WHERE run_id=?',(p.RUN_ID,))]
    return dict(unknowns=unknowns, historical_total=totals, own=own)


class Controller:
    def __init__(self, root):
        self.root = Path(root)
        self.stop = threading.Event()
        self.started = time.time()
        self.deadline = self.started+p.WORK_SECONDS
        self.verifier = threading.BoundedSemaphore(1)
        self.source_start = threading.Event()
        self.live_ready = threading.Barrier(3, timeout=240)
        self.board = Board(root)
        self.states = {}
        self.state_lock = threading.RLock()
        self.factories = []
        self.client = None
        self.images = {}

    def guard(self):
        if self.stop.is_set() or (self.root/'STOP').exists():
            raise RuntimeError('Stop requested; no new action')
        if time.time() >= self.deadline-900:
            raise RuntimeError('Work admission deadline reached; request settlement margin retained')

    def status(self, stage=None):
        with self.state_lock:
            data = dict(utc=utc(), stage=stage or 'running', states=self.states,
                        started_at=self.started, work_deadline=self.deadline,
                        remaining_seconds=max(0,self.deadline-time.time()), notes=len(self.board.snapshot()))
            save(self.root/'STATUS.json', data)

    def make_factory(self, position):
        factory = TransferFactory(self.resources, p.RUN_ID, self.root/'positions'/position,
                                  guard=self.guard, controller=self)
        self.factories.append(factory)
        return factory

    def write_note(self, checkpoint):
        self.guard()
        source = self.root/'positions/source-1'
        public, manifest = public_source(source)
        prior = '\n\n'.join(n['text'] for n in self.board.snapshot())
        evidence = dict(checkpoint=checkpoint, public_files=manifest, text=public,
                        prior_notes=prior, source_instruction=p.task(p.SOURCE)['instruction'])
        path = self.root/'writer'/str(checkpoint)/'PUBLIC_INPUT.json'
        claim(path, evidence)
        token = ROUTE.set(dict(lane='writer', phase='source_distillation', position='source-1', framework_role='writer'))
        try:
            result = self.client.generate(system=WRITER_SYSTEM,
                items=[responses.message('user', json.dumps(evidence,ensure_ascii=False))], operation='source_distillation')
        finally:
            ROUTE.reset(token)
        claim(path.parent/'USAGE.json', result.receipt)
        try:
            parsed = json.loads(result.text)
            note = parsed['note']
            validate_note(note,p.PIECE_CAP)
        except (ValueError, KeyError, TypeError) as exc:
            # Invalid writer outputs are a measured failure. Never repair by adding model calls.
            claim(path.parent/'NOTE_REJECTED.json', dict(error=type(exc).__name__, detail=str(exc)[:500],
                  request_id=result.request_id, raw_public_text=result.text, retry=False))
            return
        self.board.append(note, dict(checkpoint=checkpoint, input_sha256=sha(path), request_id=result.request_id))


class TransferVerifier(tb2.LiveServiceVerifier):
    def _ensure_workspace(self, timeout):
        if not getattr(self, '_permit', False):
            start=time.monotonic()
            while not self.vm.factory.controller.verifier.acquire(timeout=.2):
                self.vm.factory.guard()
            self._permit=True
            event(self.vm.factory.output/'RESOURCE_WAIT.jsonl','verifier_acquired',seconds=time.monotonic()-start)
        return super()._ensure_workspace(timeout)

    def close(self):
        try:
            super().close()
        finally:
            if getattr(self,'_permit',False) and self._closed:
                self._permit=False
                self.vm.factory.controller.verifier.release()


class TransferVM(tb2.PilotVM):
    def make_verifier_executor(self, vm, **kwargs):
        return TransferVerifier(vm, **kwargs)


class TransferFactory(Factory):
    def __init__(self, *args, controller, **kwargs):
        super().__init__(*args, **kwargs)
        self.controller=controller

    def create(self, image, **kwargs):
        vm=super().create(image,**kwargs)
        vm.__class__=TransferVM
        return vm


class InjectBackend(transport.Backend):
    def chat(self,*args,**kwargs):
        model=kwargs.get('model',args[0] if args else '')
        delivery=CURRENT.get()
        if delivery is not None and model=='rsi/target' and kwargs.get('system')!=SUMMARIZER_SYSTEM:
            original=kwargs['user']
            kwargs['user']=delivery.inject(original)
            kwargs['_durable_user']=original
        return super().chat(*args,**kwargs)


class Sink(ArtifactSink):
    def __init__(self, root, delivery, controller, source):
        super().__init__(str(root))
        self.delivery,self.controller,self.source=delivery,controller,source
        self.observed=0

    def save_program(self,n,lang,code):
        super().save_program(n,lang,code)
        if lang!='verifier-report': self.delivery.program(n,code,lang)

    def save_trace(self,n,trace):
        super().save_trace(n,trace)
        if self.source:
            self.observed+=1
            if self.observed in (1,3): self.controller.write_note(self.observed)


def evaluate(controller,row,static_text=''):
    root=controller.root/'positions'/row['id']
    claim(root/'START.json',dict(utc=utc(),started_at=time.time(),position=row,source_ended=controller.board.source_ended))
    factory=controller.make_factory(row['id'])
    task=p.task(row['task'])
    vm=None
    sessions={}
    delivery=Delivery(row,root,controller.board,static_text)
    start=time.time()
    backend=InjectBackend(root/'transport',client=controller.client,run_id=p.RUN_ID,
        **p.LIMITS,max_seconds=max(1,controller.deadline+p.CLEANUP_SECONDS-time.time()),
        guard=controller.guard,lane=row['id'])
    lane=lanes.Lane(row['id'],backend.chat)
    lane.backend=backend
    lane.fatal=backend.fatal
    token=CURRENT.set(delivery)
    try:
        controller.guard()
        vm=factory.create(controller.images.get(row['task'],task['image']),role='target')
        if row['id']=='source-1' or row['arm']=='L' and row['replicate']==1:
            controller.live_ready.wait()
        cfg=role_config(900)
        cfg.agentic_verifier_config=str(p.ROOT/'rsi_share_v33/profiles/verifier.yaml')
        sink=Sink(root/'actor',delivery,controller,row['arm']=='source')
        with lanes.scope(lane,'source' if row['arm']=='source' else 'assessment',row['id'],row['seed_label']):
            try:
                result,history=run_with_resume(task['instruction'],vm,cfg,sink,opening_extra='',
                    verifier_sessions=sessions,ask_user=lambda q:'Use the public task requirements; no extra hints.')
            finally:
                for session in sessions.values(): session.close_executor()
        sink.save_transcript(build_system(cfg),history)
        sink.save_result(dataclasses.asdict(result))
        delivery.lock()
        claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),position=row,actor_status=result.status,
            active_wall_seconds=time.time()-start,public_artifacts=tree(root/'actor'),
            delivery_lock_sha256=sha(root/'PUBLIC_DELIVERY_LOCK.json'),official_score_read=False))
        if row['arm']=='source':
            controller.write_note('source_end')
            controller.board.finish()
            claim(controller.root/'REVIEW_READY.json',dict(utc=utc(),source_public_lock_sha256=sha(root/'PUBLIC_LOCK.json'),
                  public_evidence_root=str(root/'actor'),source_scores_read=False))
            outcome=dict(id=row['id'],state='source_ended',actor_status=result.status)
        else:
            # The native grader has no connection to source memory or future model contexts.
            score=tb2.grade(vm,root/'grading',root/'PUBLIC_LOCK.json',task)
            reward=(score.get('rewards') or {}).get('reward')
            if type(reward) not in (int,float) or reward not in (0,1):
                raise RuntimeError('Missing binary native reward; leave unscored')
            claim(root/'RESULT.json',dict(utc=utc(),position=row,state='scored',score=score,
                actor_status=result.status,active_wall_seconds=time.time()-start))
            outcome=dict(id=row['id'],state='scored',actor_status=result.status)
        return outcome
    except BaseException as exc:
        outcome=dict(id=row['id'],state='interrupted',error=type(exc).__name__,detail=str(exc)[:1500],
                     request_outcome=getattr(exc,'outcome',None),request_id=getattr(exc,'request_id',None))
        claim(root/'INTERRUPTION.json',dict(utc=utc(),position=row,**outcome))
        if not (root/'PUBLIC_DELIVERY_LOCK.json').exists(): delivery.lock()
        if not (root/'PUBLIC_LOCK.json').exists():
            claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),position=row,interrupted=True,
                 public_artifacts=tree(root/'actor'),official_score_read=False,
                 delivery_lock_sha256=sha(root/'PUBLIC_DELIVERY_LOCK.json')))
        controller.stop.set()
        try: controller.live_ready.abort()
        except Exception: pass
        return outcome
    finally:
        CURRENT.reset(token)
        backend.request_drain()
        backend.drain(budget=120)
        for session in sessions.values(): session.close_executor()
        factory.close()
        with controller.state_lock:
            controller.states[row['id']]=locals().get('outcome',dict(id=row['id'],state='interrupted'))
            controller.status()


def environment_preflight(controller):
    factory=controller.make_factory('environment-preflight')
    rows=[]
    try:
        for name in p.TASK_DIRS:
            controller.guard()
            task=p.task(name)
            inspected=factory.docker.call('image','inspect',task['image'],'--format','{{.Id}}',check=False)
            if inspected.returncode:
                pulled=factory.docker.call('pull',task['image'],timeout=600,check=False)
                claim(controller.root/'image-preparation'/f'{name}.json',dict(utc=utc(),image=task['image'],
                      returncode=pulled.returncode,stdout=pulled.stdout.decode(errors='replace'),
                      stderr=pulled.stderr.decode(errors='replace')))
                if pulled.returncode:raise RuntimeError('Required native task image unavailable: '+name)
                inspected=factory.docker.call('image','inspect',task['image'],'--format','{{.Id}}')
            image=inspected.stdout.decode().strip()
            controller.images[name]=image
            vm=factory.create(image,role='preflight')
            try:
                trace=vm.run_script('bash','test -d /app && test ! -e /tests && test ! -e /solution && '
                    'test ! -S /var/run/docker.sock && test -z "$(ls -A /home/user/.memory)" && echo CLEAN',timeout=60)
                if trace.exit_code or 'CLEAN' not in trace.stdout: raise RuntimeError('Unclean task image: '+name)
                vm.write_bytes('/app/rsi_candidate',b'original')
                executor=vm.make_verifier_executor(vm,hide_actor_memory=True)
                try:
                    observed=executor('bash','test "$(cat /app/rsi_candidate)" = original && '
                        'if { echo bad >/app/rsi_candidate; } 2>/dev/null; then exit 5; fi; echo READONLY')
                    if observed.exit_code or 'READONLY' not in observed.stdout: raise RuntimeError('Isolation failure')
                finally: executor.close()
                if vm.fetch_file('/app/rsi_candidate')[0]!=b'original': raise RuntimeError('Candidate mutated by inspector')
                rows.append(dict(task=name,image_id=image,passed=True))
            finally: vm.close()
    finally: factory.close()
    claim(controller.root/'ENVIRONMENT_PREFLIGHT.json',dict(utc=utc(),passed=True,tasks=rows,model_calls=0,native_scores=0))


def phase(controller,rows,texts=None):
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures={pool.submit(evaluate,controller,row,(texts or {}).get(row['arm'],'')):row for row in rows}
        for future in concurrent.futures.as_completed(futures):
            future.result()


def run_campaign(controller):
    controller.client=Client(run_id=p.RUN_ID,line='opus',profile=p.PROFILE,
        output=controller.root/'transport',**p.LIMITS,
        max_seconds=max(1,controller.deadline+p.CLEANUP_SECONDS-time.time()),
        admission=threading.BoundedSemaphore(5),guard=controller.guard)
    install_transport(lanes.Router())
    rows=p.positions()
    phase(controller,[rows[0]]+[r for r in rows if r['arm']=='L'])
    controller.guard()
    controller.status('awaiting_source_public_review')
    while not (controller.root/'REVIEWED_NOTES.json').exists():
        controller.guard()
        time.sleep(1)
    review=review_material(controller.root)
    claim(controller.root/'REVIEW_LOCK.json',dict(utc=utc(),sha256=sha(controller.root/'REVIEWED_NOTES.json'),
          source_scores_read=False,receiver_scores_read=False))
    auto=json.loads((controller.root/'AUTO_NOTES.json').read_text())['text']
    static=[r for r in rows if r['arm'] in ('N','A','H')]
    random.Random(p.SEED).shuffle(static)
    claim(controller.root/'STATIC_ORDER.json',dict(positions=[r['id'] for r in static]))
    phase(controller,static,dict(A=auto,H=review['text']))
    controller.guard()
    claim(controller.root/'PUBLIC_LOCK.json',dict(utc=utc(),positions={r['id']:
        sha(controller.root/'positions'/r['id']/'PUBLIC_LOCK.json') for r in rows},scores_read=False,
        review_lock_sha256=sha(controller.root/'REVIEW_LOCK.json')))
    install_transport(None)


def main():
    os.umask(0o077)
    freeze=json.loads((p.HERE/'FREEZE.json').read_text())
    verify_files(freeze['files'])
    if json.loads((p.HERE/'OFFLINE_VALIDATION.json').read_text()).get('passed') is not True:
        raise RuntimeError('Offline acceptance required')
    if p.OUTPUT.exists(): raise RuntimeError('Run identity already used; never overwrite or reset')
    prior=ledger_snapshot()
    if (prior['unknowns'] != [dict(id=p.UNKNOWN_ID,run_id='opus-six1',state='unknown',
                                  reserved_tokens=1178000,reserved_usd=.306)] or prior['own']):
        raise RuntimeError('Unexpected unresolved requests or already consumed run')
    old=json.loads((p.BASE/'shared-nrp-v1_49/STATUS.json').read_text())
    if old.get('stage') not in ('closed','stopped_requires_review') or not old.get('finished_utc'):
        raise RuntimeError('Prior coordinator has not ended')
    with contextlib.ExitStack() as stack:
        locks=[]
        for path in (p.BASE/'DUAL_APPROACH.lock',Path.home()/'.config/research-nrp/request.lock'):
            handle=stack.enter_context(path.open('r+'))
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            locks.append(handle)
        # Do not adopt a running VM: another controller must finish its own lifecycle.
        state=subprocess.run([COLIMA,'status','--profile','tb2'],capture_output=True,text=True)
        if state.returncode==0 or 'not running' not in (state.stdout+state.stderr).lower():
            raise RuntimeError('VM must be confirmed stopped before new controller ownership')
        p.OUTPUT.mkdir(mode=0o700)
        controller=Controller(p.OUTPUT)
        claim(p.OUTPUT/'WORK_START.json',dict(utc=utc(),started_at=controller.started,deadline=controller.deadline,
            cleanup_deadline=controller.deadline+p.CLEANUP_SECONDS,limits=p.LIMITS,prior_ledger=prior,
            authorization=p.AUTHORIZATION,freeze_sha256=sha(p.HERE/'FREEZE.json')))
        controller.resources=Resources(p.OUTPUT/'resources.sqlite',p.RUN_ID)
        controller.resources.register(p.RUN_ID,'opus')
        signal.signal(signal.SIGTERM,lambda *a:controller.stop.set())
        signal.signal(signal.SIGINT,lambda *a:controller.stop.set())
        claim(p.OUTPUT/'PID.json',dict(pid=os.getpid(),utc=utc()))
        vm_started=False
        success=False
        try:
            controller.status('starting_environment')
            started=subprocess.run([COLIMA,'start','--profile','tb2','--cpu','6','--memory','10'],
                capture_output=True,text=True,timeout=300)
            claim(p.OUTPUT/'VM_START.json',dict(returncode=started.returncode,stdout=started.stdout,stderr=started.stderr))
            vm_started=True
            if started.returncode: raise RuntimeError('VM start failed')
            probe=subprocess.run(['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],
                capture_output=True,text=True,timeout=45)
            if probe.returncode or probe.stdout.strip(): raise RuntimeError('Existing containers: preserve scene, no model admission')
            fence.install_program_guard()
            tb2.install_guest_checks()
            environment_preflight(controller)
            controller.status('running')
            run_campaign(controller)
            success=all(s['state'] in ('source_ended','scored') for s in controller.states.values()) and len(controller.states)==13
        except BaseException as exc:
            controller.stop.set()
            claim(p.OUTPUT/'FAILURE.json',dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:2000]))
        finally:
            install_transport(None)
            errors=[]
            for factory in controller.factories:
                try: factory.close()
                except BaseException as exc: errors.append(str(exc)[:500])
            resources=controller.resources.snapshot()
            if not resources['leases']:
                controller.resources.finish(p.RUN_ID)
            if vm_started:
                inventory=subprocess.run(['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],
                    capture_output=True,text=True,timeout=45)
                if inventory.returncode==0 and not inventory.stdout.strip() and not resources['leases']:
                    stopped=subprocess.run([COLIMA,'stop','--profile','tb2'],capture_output=True,text=True,timeout=180)
                    if stopped.returncode: errors.append('VM stop command failed')
                else: errors.append('Container absence not established; VM retained for recovery')
            final_state=subprocess.run([COLIMA,'status','--profile','tb2'],capture_output=True,text=True,timeout=30)
            vm_stopped=final_state.returncode!=0 and 'not running' in (final_state.stdout+final_state.stderr).lower()
            claim(p.OUTPUT/'CLEANUP.json',dict(utc=utc(),errors=errors,resources=controller.resources.snapshot(),
                 vm_stopped=vm_stopped,elapsed_seconds=time.time()-controller.started,ledger=ledger_snapshot()))
            controller.status('completed' if success and not errors and vm_stopped else 'stopped_requires_review')
    return 0 if success and not errors and vm_stopped else 1


if __name__=='__main__':
    raise SystemExit(main())

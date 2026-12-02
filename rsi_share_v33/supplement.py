"""Scoped missing-position repair with whole-wave checkpoints and original clocks."""
import asyncio
import importlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sqlite3
import time

from rsiagent_return_v3.records import claim, event, sha, utc
from . import protocol as p

MANIFEST = p.ROOT / 'opus_six_supplement_20261102/PLAN.json'
SCOPE_ROOT = p.BASE / 'opus-supplement-20261102'


def read(path):
    return json.loads(Path(path).read_text())


def load(binding=None, *, verify_sources=True):
    if binding is not None and binding != dict(path=str(MANIFEST), sha256=sha(MANIFEST)):
        raise RuntimeError('Repair manifest binding changed')
    value = read(MANIFEST)
    if (value['schema'] != 'opus-six-supplement-plan/1' or value['original_plan'] != p.load_plan()
            or value['original_profile_sha256'] != p.PROFILE.sha256
            or value['selected_practice_count'] != 27 or value['selected_exam_count'] != 12
            or value['protected_scored_exam_count'] != 36 or value['protected_completed_practice_count'] != 149
            or value['dependency_repeats'] != ['b10-on_finish-w2-ep002', 'b10-on_finish-w2-ep003']
            or value['active_api_capacity'] + value['retained_unknown_api_slots'] != 4):
        raise RuntimeError('Repair changes its finite selection, original method or reserved unknown capacity')
    auth = p.ROOT / 'opus_six_supplement_20261102/AUTHORIZATION.json'
    if sha(auth) != value['authorization_sha256']:
        raise RuntimeError('Supplement authorization changed')
    if verify_sources:
        from rsiagent_return_v3.prepare import verify_files
        verify_files(value['source_validation']['files'])
        for row in value['preserved_practice']:
            if sha(row['outcome_path']) != row['outcome_sha256']:
                raise RuntimeError('A preserved completed practice changed')
        for row in value['preserved_exams']:
            if sha(row['result_path']) != row['result_sha256']:
                raise RuntimeError('A preserved scored exam changed')
    return value


def budget_check(manifest, *, require_quiescent=True):
    """Read-only admission: no register, request reservation or clock refresh."""
    with sqlite3.connect(Path(p.PROFILE.raw['budget']['ledger_file']).as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        row=dict(db.execute('SELECT * FROM runs WHERE id=?',('opus-six1',)).fetchone())
        limits=p.load_plan()['limits']
        if (row['line'],row['cash_limit'],row['request_limit'],row['token_limit'],row['deadline'],row['profile_sha256'])!=(
                'opus',limits['budget_usd'],limits['max_requests'],limits['max_tokens'],manifest['original_model_deadline'],p.PROFILE.sha256):
            raise RuntimeError('Original budget identity/profile/deadline changed')
        held=[dict(r) for r in db.execute("SELECT * FROM calls WHERE state IN ('pending','unknown')")]
        expected=manifest['retained_unknown_requests']
        if require_quiescent and held!=expected:
            raise RuntimeError('Foreign/pending or new unknown request prevents sole repair admission')
        for old in expected:
            current=db.execute('SELECT * FROM calls WHERE id=?',(old['id'],)).fetchone()
            if current is None or dict(current)!=old:raise RuntimeError('Original unknown row changed')
    if time.time()>=manifest['original_clock']['work_deadline']:
        raise RuntimeError('Original campaign work deadline expired; no reset')
    return dict(passed=True,original_budget_unchanged=True,remote_end_proven=False)


def prepare_inputs(output, manifest):
    output = Path(output)
    wanted = {r['block'] for j in manifest['jobs'] for r in j['repairs']}
    for bid in sorted(wanted):
        record = manifest['blocks'][f'b{bid:02d}']; source = Path(record['course_source'])
        target = output / 'blocks' / f'b{bid:02d}'
        if target.exists():
            raise RuntimeError('A repair output is exclusive and cannot be overwritten')
        course = read(source / 'CURRICULUM_LOCK.json')
        if sha(source / 'CURRICULUM_LOCK.json') != record['course_lock_sha256']:
            raise RuntimeError('Repair course changed')
        for relative in ['BLOCK.json', 'PUBLIC_FENCE.json', 'CURRICULUM_LOCK.json', *course['files']]:
            old = source / relative; new = target / relative
            if old.is_symlink() or not old.resolve().is_relative_to(source.resolve()):
                raise RuntimeError('Unsafe repair input path')
            new.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(old, new)
            if sha(new) != sha(old):
                raise RuntimeError('Repair input copy differs')
        (target / 'empty_memory').mkdir()
        claim(target / 'REPAIR_INPUTS_BOUND.json', dict(utc=utc(), source=record,
              models_receive_only_original_public_courses=True, no_grade_or_private_history_copied=True))


def public_files(output):
    output=Path(output);paths=set(output.rglob('*LOCK.json'))
    for pattern in ('blocks/*/arms/*/checkpoints/*_READY.json',
                    'blocks/*/exams/*_SUPPLEMENT_SELECTION.json','blocks/*/exams/*/RESULT.json',
                    'blocks/*/exams/*/GRADE_CANDIDATE*.json','blocks/*/exams/*/PUBLIC_DELIVERY_OBSERVATIONS.json',
                    'blocks/*/arms/*/waves/*/PHASE1_RESULT.json','blocks/*/arms/*/waves/*/episodes/*/outcome.json',
                    'jobs/*/START.json','jobs/*/RESULT.json','jobs/*/INTERRUPTION.json',
                    'workers/*/stages/*/START.json','workers/*/stages/*/WORKER_EXIT.json'):
        paths.update(output.glob(pattern))
    return {str(path.relative_to(output)):sha(path) for path in sorted(paths) if path.is_file()}


def worker(config, admission, abort):
    from . import runner, tb2, transport
    from .scope_budget import ScopedClient
    a = config['approval']; output = Path(config['output']); repair = config['repair']
    block = next(b for b in config['plan']['blocks'] if b['id'] == repair['block'])
    stage = 'empty' if repair['kind'] == 'empty' else 'arm'
    sid = runner.stage_id(stage, None if stage == 'empty' else repair['arm'])
    root = output / 'workers' / f"b{block['id']:02d}" / 'stages' / sid
    root.mkdir(parents=True, exist_ok=True)
    resources = importlib.import_module(p.CORE + '.resources').Resources(a['resources_db'], a['session_id'])
    factory = pool = None; failed = False; errors = []; drained = False
    def guard():
        if abort.is_set() or time.time() >= config['bounds']['work_deadline']:
            raise RuntimeError('Repair admission stopped; preserve sent requests and checkpoints')
        resources.guard()
    try:
        guard()
        factory = tb2.PilotFactory(resources, a['run_id'], output, flow=f"b{block['id']:02d}", guard=guard)
        factory.preserve_grade_candidates=True
        client = ScopedClient(scope_manifest=config['manifest'], scope_root=a['scope_root'],
             output=output/'transport', line='opus', profile=p.PROFILE_PATH, run_id='opus-six1',
             admission=admission, attach=True, guard=guard, **a['cpa_limits'])
        pool = transport.Pool(output, a, guard, client=client, admission=admission,
                              attach=True, on_failure=abort.set)
        runner.run_stage(output, config['plan'], block, stage, None if stage == 'empty' else repair['arm'],
                         factory=factory, make_lane=pool.lane, estimator=transport.Estimator(),
                         guard=guard, repair=repair)
    except BaseException as exc:
        failed = True; abort.set()
        errors.append(dict(phase='repair', type=type(exc).__name__, outcome=getattr(exc,'outcome',None),
                           request_id=getattr(exc,'request_id',None), detail=str(exc)[:1000]))
    finally:
        if pool:
            try: drained = pool.drain()
            except BaseException as exc: failed=True; errors.append(dict(phase='drain',type=type(exc).__name__))
        else: drained = True
        if factory:
            try: factory.close()
            except BaseException as exc: failed=True; errors.append(dict(phase='cleanup',type=type(exc).__name__))
        if not drained: failed = True
        claim(root/'WORKER_EXIT.json', dict(utc=utc(), block=block['id'], stage_id=sid,
              status='failed' if failed else 'complete', transport_drained=drained,
              helpers_cleanup_complete=not failed, errors=errors, scope='late_supplement'))
    if failed:
        raise SystemExit(1)


class Executor:
    def __init__(self, output, approval, manifest, bounds, guard, resources):
        self.output=Path(output); self.approval=approval; self.manifest=manifest
        self.bounds=bounds; self.guard=guard; self.resources=resources
        self.ctx=multiprocessing.get_context('spawn'); self.abort=self.ctx.Event()
        self.admission=self.ctx.BoundedSemaphore(manifest['active_api_capacity']); self.active=[]

    def stop(self, *args):
        self.abort.set()

    def run(self, job):
        self.guard(); root=self.output/'jobs'/job['job_id']
        claim(root/'START.json',dict(utc=utc(),job=job,active_api_capacity=self.manifest['active_api_capacity'],
              retained_unknown_api_slots=self.manifest['retained_unknown_api_slots'],original_main_inference_allowed=False))
        self.active=[]
        try:
            for row in job['repairs']:
                repair=dict(row,attempt_tag=self.approval['run_id'].replace('opus-',''))
                config=dict(output=str(self.output),approval=self.approval,manifest=self.manifest,
                            plan=self.manifest['original_plan'],repair=repair,bounds=self.bounds)
                proc=self.ctx.Process(target=worker,args=(config,self.admission,self.abort),
                                      name=f"opus-supplement-{job['job_id']}-b{row['block']:02d}")
                proc.start(); self.active.append(proc)
            while any(proc.is_alive() for proc in self.active):
                self.guard()
                if any(proc.exitcode not in (None,0) for proc in self.active):
                    self.abort.set()
                if time.time()>=self.bounds['cleanup_deadline']:
                    raise RuntimeError('Supplement cleanup deadline; do not erase live reservations')
                for proc in self.active:proc.join(timeout=.1)
                time.sleep(.1)
            if any(proc.exitcode!=0 for proc in self.active):
                raise RuntimeError('Repair worker failed; resume only from a verified complete wave')
            if self.resources.snapshot()['leases']:
                raise RuntimeError('Repair helpers not drained at job barrier')
            claim(root/'RESULT.json',dict(utc=utc(),status='operationally_complete',helpers_drained=True,
                  workers=[dict(pid=proc.pid,exitcode=proc.exitcode) for proc in self.active],
                  original_scientific_complete=False))
        except BaseException as exc:
            self.abort.set()
            while any(proc.is_alive() for proc in self.active) and time.time()<self.bounds['cleanup_deadline']:
                for proc in self.active:proc.join(timeout=.1)
                time.sleep(.1)
            claim(root/'INTERRUPTION.json',dict(utc=utc(),error_type=type(exc).__name__,
                  live_workers=[proc.pid for proc in self.active if proc.is_alive()],
                  no_inflight_request_killed_or_replayed=True))
            raise


async def run(approval_path):
    from .adapter import preflight
    from . import tb2, runtime_preflight
    from .scope_budget import scope_clock
    from rsi_share_v17.adapter import verify_inherited_lock
    a=read(approval_path); preflight(a)
    if (os.environ.get('SHARED_NRP_RUN_ID'),os.environ.get('SHARED_NRP_SESSION'))!=(a['run_id'],a['session_id']):
        raise RuntimeError('Only the sole coordinator may admit the repair')
    verify_inherited_lock(); manifest=load(a['supplement'])
    bounds=scope_clock(a['scope_root'],manifest)
    Resources=importlib.import_module(p.CORE+'.resources').Resources
    Control=importlib.import_module(p.CORE+'.shutdown').StopControl
    resources=Resources(a['resources_db'],a['session_id']); output=Path(a['output']);executor=None
    control=Control(output,session_id=a['session_id'],run_id=a['run_id'])
    def guard():
        control.guard(); resources.guard()
        if time.time()>=bounds['work_deadline']:raise RuntimeError('Supplement work deadline reached')
    factory=tb2.PilotFactory(resources,a['run_id'],output,flow='preflight',guard=guard)
    await control.start(); control.ready(route='opus');failed=False
    try:
        claim(output/'CAMPAIGN_CLAIM.json',dict(utc=utc(),runner=p.RUNNER,run_id=a['run_id'],
              session=a['session_id'],original_model_budget_run_id='opus-six1',
              original_clock=manifest['original_clock'],supplement_clock=bounds,
              original_scientific_complete=False,approval_sha256=sha(approval_path)))
        claim(output/'SUPPLEMENT_BOUND.json',a['supplement'])
        claim(output/'ENVIRONMENT_PREFLIGHT.json',await asyncio.to_thread(runtime_preflight.validate,
                    factory,output/'environment_preflight',manifest['original_plan'],guard))
        await asyncio.to_thread(factory.close)
        await asyncio.to_thread(prepare_inputs,output,manifest)
        claim(output/'MODEL_BUDGET_BOUND.json',dict(utc=utc(),run_id='opus-six1',
              original_model_deadline=manifest['original_model_deadline'],profile_sha256=p.PROFILE.sha256,
              active_api_capacity=manifest['active_api_capacity'],retained_unknown_api_slots=manifest['retained_unknown_api_slots'],
              incremental_limits=manifest['incremental_limits'],original_limits_unchanged=True))
        executor=Executor(output,a,manifest,bounds,guard,resources);control.on_stop=executor.stop
        for job in manifest['jobs']:
            await asyncio.to_thread(executor.run,job)
        claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),locked=True,scores_read=False,
              supplement_binding=a['supplement'],original_scientific_complete=False,
              locks=public_files(output)))
        claim(output/'REPORT.json',dict(utc=utc(),stage='finished',scope='late_supplement',
              original_scientific_complete=False,original_model_budget_run_id='opus-six1'))
    except BaseException as exc:
        failed=True
        if executor:executor.stop()
        if not (output/'PUBLIC_LOCK.json').exists() and not any(p.is_alive() for p in (executor.active if executor else [])):
            claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),locked=True,interrupted=True,
                  scores_read=False,supplement_binding=a['supplement'],original_scientific_complete=False,
                  locks=public_files(output)))
        claim(output/'REPORT.json',dict(utc=utc(),stage='stopped_requires_review',
              error_type=type(exc).__name__,detail=str(exc)[:1500],original_scientific_complete=False))
    finally:
        try:
            await asyncio.to_thread(factory.close)
            if control.poll() and (output/'PUBLIC_LOCK.json').exists():
                control.ack(public_locks=[output/'PUBLIC_LOCK.json'],reports=[output/'REPORT.json'],
                            drained=not resources.snapshot()['leases'],positions={},
                            score_policy='Supplemental attempts only; original results retained unchanged')
        finally:await control.close()
    return int(failed)

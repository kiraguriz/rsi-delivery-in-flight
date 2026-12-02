"""Two Actor slots, a flow-local live library and independent native graders."""
import dataclasses
import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
from rsiagent_return_v3.bootstrap import activate, role_config
from .grading import grade
from rsiagent_return_v3.records import claim, save, tree, utc, sha
from rsiagent_return_v3.transport import request_scope, InfrastructureFailure
from .protocol import groups, manifest, public_task, queue_notice, remaining_groups
from .prompts import charter
from .library import Library
from .runtime import actor_context, ActorVM, capabilities, capability_notice

def config():
    cfg = role_config('target')
    from .model import configure
    cfg=configure(cfg)
    # Use the upstream same-Actor repair branch instead of forcing a new serial
    # Phase2 curriculum for each local failed check. Explicit semantic EVOLVE
    # remains an observable outcome, never a cumulative resource ceiling.
    cfg.verifier_failure_starts_evolution = False
    cfg.wall_clock_secs = 900
    cfg.verifier_private_paths = tuple(dict.fromkeys((*cfg.verifier_private_paths, '/home/user/skill_candidates')))
    return cfg

NORMAL_DEADLINE_REASONS={'multitask_preflight_deadline','multitask_work_deadline','multitask_group_deadline'}

def stop_reason(backend):
    control=getattr(backend,'control',None)
    request=getattr(control,'request',None)
    return request.get('reason') if isinstance(request,dict) else None

def normal_budget_exception(exc,backend):
    from .budget import BudgetExpired
    fatal=getattr(backend,'fatal',None)
    if fatal is not None and fatal.is_set(): return False
    return isinstance(exc,BudgetExpired) or (type(exc).__name__=='StopRequested' and stop_reason(backend) in NORMAL_DEADLINE_REASONS)

def evaluate(factory, backend, output, position, library, gate=None):
    activate()
    from core.loop import run_with_resume
    from core.actor import build_system
    from core.trace import ArtifactSink
    root = Path(output)/'positions'/position['id']
    claim(root/'START.json', dict(utc=utc(), position=position))
    task = public_task(position['task']); vm = None; sessions = {}; started = time.monotonic()
    library.started(position['id'])
    try:
        from .budget import BudgetExpired
        vm = factory.create(task['image'], role='actor')
        capability=capabilities(vm);claim(root/'CAPABILITIES.json',capability)
        wrapped = ActorVM(vm, library, position['id'], root/'sharing')
        if gate is not None:gate.wait(timeout=120)
        cfg = config(); sink = ArtifactSink(str(root/'actor'))
        result=None; history=[]; normal_expiry=None
        try:
            with request_scope(position['arm'], position['id'], position['seed']), actor_context(library, position['id'], actor_system=build_system(cfg, ask_enabled=True)):
                try:
                    result, history = run_with_resume(task['instruction'], wrapped, cfg, sink,
                        opening_extra=charter(position['arm'])+'\n'+queue_notice()+'\n'+capability_notice(capability), verifier_sessions=sessions,
                        ask_user=lambda q:'All public task inputs are available. No additional hints are available.')
                finally:
                    for session in sessions.values(): session.close_executor()
        except Exception as exc:
            if not normal_budget_exception(exc,backend): raise
            normal_expiry=dict(error=type(exc).__name__,detail=str(exc),reason=stop_reason(backend))
        if result is not None:
            sink.save_transcript(build_system(cfg), history)
            sink.save_result(dataclasses.asdict(result))
            if result.status not in ('done','evolve','safety_ceiling','stalled','stalled_quiescent'):
                raise InfrastructureFailure('Official agent returned without a semantic or bounded task outcome')
        if normal_expiry is not None:
            claim(root/'NORMAL_EXPIRY.json',dict(utc=utc(),**normal_expiry))
        backend.chains.finalize_position(position['id'])
        library.finished(position['id'])
        public = dict(utc=utc(), position=position, actor_status=result.status if result is not None else 'time_expired',
            verifier_route=result.verifier_route if result is not None else None,
            normal_expiry=normal_expiry,
            verifier_report_sha256=hashlib.sha256(result.verifier_report.encode()).hexdigest() if result is not None else None,
            public_artifacts=tree(root/'actor'), sharing_artifacts=tree(root/'sharing'),
            visible_library_revision=library.revision, active_wall_seconds=time.monotonic()-started,
            official_score_read=False, no_postlock_actor_or_library_write=True)
        claim(root/'PUBLIC_LOCK.json', public)
        # Public-only review surface: concrete programs/results, host sharing
        # receipts and task identity; no turn/transcript/reasoning or grade data.
        audit_files={}
        for pattern in ('iter_*/program.py','iter_*/program.sh','iter_*/trace.txt','iter_*/trace_meta.json'):
            for path in (root/'actor').glob(pattern):
                audit_files[str(path)]=sha(path)
        for path in (root/'sharing').glob('calls/*/*.json'):
            audit_files[str(path)]=sha(path)
        claim(root/'PUBLIC_AUDIT.json',dict(utc=utc(),position=position,public_lock_sha256=sha(root/'PUBLIC_LOCK.json'),
            owner_task_map={p['id']:p['task'] for g in groups() if g['id']==position['group'] for p in g['positions']},
            files=audit_files,official_score_read=False,private_reasoning_included=False))
        # Close verifier/check helpers before transferring this VM to the helper
        # category. Native scoring never occupies a logical Actor slot.
        if hasattr(factory,'promote_to_grading'):
            from contextlib import nullcontext
            budget=getattr(backend,'budget',None)
            with budget.stage('grade') if budget else nullcontext():factory.promote_to_grading(vm)
        pending=dict(position=position,vm=vm,root=root,active_wall_seconds=public['active_wall_seconds'])
        vm=None
        return pending
    except Exception as exc:
        if gate is not None:gate.abort()
        reason=stop_reason(backend)
        normal=normal_budget_exception(exc,backend)
        if not normal: backend.signal_failure('actor_exception:'+type(exc).__name__,position=position['id'])
        state='normal_budget_stop' if normal else 'user_stop' if reason in {'user_requested_closeout','user_requested_stop'} else 'infrastructure_interruption'

        if not (root/'PUBLIC_LOCK.json').exists():
            claim(root/'PUBLIC_LOCK.json', dict(utc=utc(), position=position, state=state,
                exception=type(exc).__name__, public_artifacts=tree(root/'actor'),
                sharing_artifacts=tree(root/'sharing'), official_score_read=False))
        claim(root/'INTERRUPTION.json', dict(utc=utc(), state=state, exception=type(exc).__name__, detail=str(exc),reason=reason))
        if normal:
            record=dict(position=position,state='native_grade_incomplete_budget',score=None,active_wall_seconds=time.monotonic()-started)
            claim(root/'RESULT.json',record);return record
        raise
    finally:
        library.finished(position['id'])
        if vm is not None: vm.close()

def finish_grade(backend,pending):
    import contextlib
    vm,root,position=pending['vm'],pending['root'],pending['position']
    budget=getattr(backend,'budget',None);score=None;expiry=None
    try:
        scope=budget.grading(position['id']) if budget else contextlib.nullcontext()
        with scope:score=grade(vm,position['task'],root/'grading',root/'PUBLIC_LOCK.json')
    except Exception as exc:
        if not normal_budget_exception(exc,backend):
            backend.signal_failure('grading_exception:'+type(exc).__name__,position=position['id']);raise
        expiry=dict(utc=utc(),error=type(exc).__name__,detail=str(exc),native_score_observed=False,not_a_model_unknown=True)
        claim(root/'NATIVE_GRADE_INCOMPLETE_BUDGET.json',expiry)
    finally:vm.close()
    record=dict(position=position,state='native_grade_incomplete_budget' if expiry else 'scored',score=score,
        active_wall_seconds=pending['active_wall_seconds'],native_grade_budget_expiry=expiry)
    claim(root/'RESULT.json',record);return record


def run(factory, backend, output, *, evaluate_fn=evaluate):
    import contextlib
    from .budget import BudgetExpired
    output=Path(output)
    if getattr(backend,'continuation_required',False):
        from .continuation import initialize
        initialize(output)
    claim(output/'CAMPAIGN.json',dict(utc=utc(),protocol=manifest(),prior_data_reused=False))
    rows=[];admission_stop=None;budget=getattr(backend,'budget',None)
    with ThreadPoolExecutor(max_workers=2) as actors, ThreadPoolExecutor(max_workers=2) as graders:
        for group in remaining_groups():
            if budget:
                try:budget.start_group(group['id'])
                except BudgetExpired as exc:
                    admission_stop=dict(error=type(exc).__name__,detail=str(exc));break
            if hasattr(backend,'reset_group'):backend.reset_group()
            factory.guard();root=output/'groups'/group['id'];start=time.monotonic()
            library=Library(root/'library',group['arm'],group['id'],tasks=group['tasks'])
            claim(root/'START.json',dict(utc=utc(),group=group))
            queued=list(group['positions']);active={};grading=[];errors=[]
            def task_phase(position):
                scope=budget.position(position['id']) if budget else contextlib.nullcontext()
                with scope:return evaluate_fn(factory,backend,output,position,library,None)
            def submit():
                nonlocal admission_stop
                if not queued:return
                position=queued[0]
                if budget:
                    try:budget.admit_position(position['id'])
                    except BudgetExpired as exc:
                        admission_stop=dict(error=type(exc).__name__,detail=str(exc),position=position['id']);queued.clear();return
                queued.pop(0);active[actors.submit(task_phase,position)]=position
            submit();submit()
            while active:
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for future in done:
                    position=active.pop(future)
                    try:
                        pending=future.result()
                        # This is the only C dispatch trigger: Actor completion.
                        # Submit it before queuing the completed VM's hidden grader.
                        if not errors:submit()
                        if 'vm' in pending:grading.append(graders.submit(finish_grade,backend,pending))
                        else:rows.append(pending)
                    except Exception as exc:
                        backend.signal_failure('campaign_future_exception:'+type(exc).__name__)
                        errors.append(dict(error=type(exc).__name__,detail=str(exc)));queued.clear()
            # All Actor admission decisions are over before native results are read.
            for future in grading:
                try:rows.append(future.result())
                except Exception as exc:errors.append(dict(error=type(exc).__name__,detail=str(exc)))
            claim(root/'END.json',dict(utc=utc(),elapsed=time.monotonic()-start,errors=errors,library_files=tree(root/'library')))
            if budget:budget.end_group()
            save(output/'STATUS.json',dict(utc=utc(),stage='groups',last_group=group['id'],completed_positions=len(rows),errors=errors))
            if errors:raise InfrastructureFailure('Flow stopped; inspect retained interruption records')
            if admission_stop:break
    claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),positions={p['position']['id']:tree(output/'positions'/p['position']['id']/'sharing') for p in rows},admission_stop=admission_stop))
    if budget:save(output/'BUDGET_SNAPSHOT.json',budget.snapshot())
    from .analyze import analyze
    analysis=analyze(output)
    report=dict(utc=utc(),stage='complete_remaining' if len(rows)==9 and all(r['state']=='scored' for r in rows) else 'budget_stopped',
        positions=rows,admission_stop=admission_stop,analysis=analysis,planned_positions=12,new_positions_expected=9,consumed_positions_preserved=3,
        started_positions_total=sum(p['state']!='not_started' for p in analysis['positions']),
        interpretation='Original three started positions preserved; remaining nine only. Mixed version and unknown billing prohibit a complete net-benefit claim.')
    claim(output/'REPORT.json',report);return report

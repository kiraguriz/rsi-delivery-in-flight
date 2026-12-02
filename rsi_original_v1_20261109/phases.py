"""The original's two practice phases on one Terminal-Bench 2 task.

phase1() and phase2() follow the original's own ALE adapter line by line (benchmarks/ale/learning.py phase1, phase2):
the same loop functions, the same arguments, the same hooks. What differs is listed in CHANGES.zh-CN.md: the guests
are Docker containers handed in by the caller, requests carry a scope (harness.Harness), and Phase 2 has two rules
of this machine (protocol.INSPECT_AT_TIME_LIMIT and protocol.PHASE2_CEILING_SECONDS).

The caller hands in an environment with
    practice()            -> (handle with close(), vm)   a fresh practice container: the task image without the
                                                         target's own inputs and grader paths
    target()              -> vm                           a fresh container of the original task
Neither phase calls the native grader: official_evaluator_calls is 0, as in the original.
"""
import time
from pathlib import Path
from types import SimpleNamespace

from rsiagent_return_v3.records import claim, event, tree, utc
from . import protocol as p


class Phase2Ceiling(RuntimeError):
    """This machine's wall-clock ceiling for Phase 2 was reached at a boundary; the memory committed so far stands."""


def frozen(source, target):
    """An immutable copy of a memory tree, with its manifest."""
    from explore.practice_loop import _atomic_install_memory, _read_memory_tree
    files = _read_memory_tree(str(source)) if not isinstance(source, dict) else source
    _atomic_install_memory(str(target), files)
    claim(Path(target).parent / (Path(target).name + '_LOCK.json'),
          dict(utc=utc(), files=tree(target), exam_writeback_allowed=False))
    return Path(target)


def sink_of(root):
    def emit(kind, **payload):
        event(Path(root) / 'EVENTS.jsonl', kind, **{k: v for k, v in payload.items() if k != 'state'})
    return emit


def phase1(root, spec, *, environment, hooks, corpus, harness, lane, clock=time.monotonic):
    from explore.phase1_wave import evolve_parallel_phase1
    root = Path(root)
    role = lambda name: p.role_config(name, seconds=spec['agent_seconds'])
    emit = sink_of(root)
    started = clock()
    claim(root / 'START.json', dict(utc=utc(), phase='phase1', project_budget=p.PROJECT_BUDGET,
                                    max_parallel=p.MAX_PARALLEL, checkpoint_projects=list(p.CHECKPOINT_PROJECTS)))
    with harness.use(lane):
        result = evolve_parallel_phase1(
            root=str(root), target_direction=spec['instruction'],
            actor_cfg=role('actor'), curriculum_cfg=role('curriculum'), memory_cfg=role('memory'),
            verifier_control_cfg=role('target'), vm_factory=environment.practice, corpus_path=str(corpus),
            hooks=hooks, event_sink=lambda kind, **payload: emit(kind, **payload),
            project_budget=p.PROJECT_BUDGET, checkpoint_projects=p.CHECKPOINT_PROJECTS,
            max_parallel=p.MAX_PARALLEL, target_query_conditioned=p.TARGET_QUERY_CONDITIONED,
            park_verified_branches=p.PARK_VERIFIED_BRANCHES)
    memory = frozen(result.memory_dir, root / 'memory_frozen')
    record = dict(phase='phase1', status=result.status, projects=result.projects, reason=result.reason,
                  memory=tree(memory), official_evaluator_calls=0, wall_seconds=clock() - started,
                  transition_ready=result.status in ('saturated', 'budget_exhausted'))
    claim(root / 'phase-result.json', record)
    return dict(record, memory_dir=str(memory))


def phase2(root, spec, input_memory, *, environment, hooks, corpus, harness, lane, clock=time.monotonic):
    from core import actor as actor_module
    from core.loop import run_with_resume
    from core.self_evolving_loop import (ActorLearning, EvolutionResult, EvolutionStatus, SelfEvolvingLoopHooks,
                                         TargetVerdict, TargetVerification, run_self_evolving_loop)
    from core.trace import ArtifactSink
    from explore.practice_loop import _atomic_install_memory, _listing, _read_memory_tree
    from explore.target_learning import _promote_learning
    from explore.unified_evolution import UnifiedCurriculumSession, evolve_until_ready
    from rsi_share_v33.memory import memory_preamble

    root = Path(root)
    role = lambda name, memory_dir='': p.role_config(name, seconds=spec['agent_seconds'], memory_dir=memory_dir)
    emit = sink_of(root)
    before = tree(input_memory)
    initial = _read_memory_tree(str(input_memory))
    curriculum = UnifiedCurriculumSession()
    active_memory = root / 'memory'
    state = dict(learning_updates=0, latest=dict(initial), time_limits=0, cycles=0)
    started = clock()
    claim(root / 'START.json', dict(utc=utc(), phase='phase2', input_memory=before,
                                    stop_policy='curriculum_review', ceiling_seconds=p.PHASE2_CEILING_SECONDS))

    def boundary(where):
        if clock() - started >= p.PHASE2_CEILING_SECONDS:
            emit('PHASE2_CEILING', where=where, elapsed_seconds=clock() - started)
            raise Phase2Ceiling(where)

    def fresh_environment(direction, cycle):
        boundary('target_cycle')
        state['cycles'] = cycle
        return SimpleNamespace(vm=environment.target(), cycle=cycle)

    def work(actor, sessions, environment_, direction):
        _atomic_install_memory(str(active_memory), actor.memory)
        if not hooks.push_memory(environment_.vm, str(active_memory)):
            raise RuntimeError('Target memory upload failed')
        cfg = role('target', str(active_memory) if actor.memory else '')
        sink_root = root / 'target_cycles' / f'cycle_{actor.cycle:03d}'
        sink = ArtifactSink(str(sink_root))
        runtime = {}
        with harness.scope('phase2-target', f'cycle_{actor.cycle:03d}'):
            try:
                result, history = run_with_resume(
                    direction, environment_.vm, cfg, sink, opening_extra=memory_preamble(_listing(actor.memory)),
                    verifier_sessions=sessions, runtime_state=runtime, ask_user=lambda question: p.NO_USER)
            finally:
                for session in sessions.values():
                    session.close_executor()
        sink.save_transcript(actor_module.build_system(cfg), history)
        return SimpleNamespace(result=result, cfg=runtime.get('active_cfg') or cfg,
                               history=runtime.get('active_history') or history, root=sink_root)

    def at_limit(environment_, direction, output):
        """The Verifier's own verdict on a candidate whose Actor ran out of the task's time."""
        from core.verifier import VerifierSession, verify_agentic
        from explore.phase1_wave import _branch_control_config
        control = _branch_control_config(output.cfg)
        session = VerifierSession()
        # a conversation of its own: the attempt's Verifier may already have one in the attempt's scope
        with harness.scope('phase2-target', f'cycle_{environment_.cycle:03d}.limit'):
            try:
                return verify_agentic(direction, environment_.vm, control,
                                      sink=ArtifactSink(str(output.root / 'time_limit_verifier')),
                                      turn_no=environment_.cycle, context=p.TIME_LIMIT_CONTEXT, session=session,
                                      wall_budget=control.wall_clock_secs)
            finally:
                session.close_executor()

    def verify(sessions, environment_, direction, output):
        result = output.result
        report = str(getattr(result, 'verifier_report', '') or '')
        route = str(getattr(result, 'verifier_route', '') or '')
        if result.status == 'done' and route == 'HANDOFF' and report.strip():
            return TargetVerification(TargetVerdict.PASS, report)
        if result.status == 'evolve' and route == 'EVOLVE' and report.strip():
            return TargetVerification(TargetVerdict.FAIL, report)
        if result.status == 'safety_ceiling' and p.INSPECT_AT_TIME_LIMIT:
            state['time_limits'] += 1
            verdict, findings = at_limit(environment_, direction, output)
            emit('TARGET_TIME_LIMIT_INSPECTED', cycle=environment_.cycle, verdict=verdict)
            if verdict == 'pass':
                return TargetVerification(TargetVerdict.PASS, str(findings))
            if verdict == 'wrong':
                return TargetVerification(TargetVerdict.FAIL, str(findings))
            report = str(findings)
        return TargetVerification(TargetVerdict.UNVERIFIED,
                                  report or f'No committed verdict: status={result.status}, route={route}')

    def learn(actor, environment_, direction, output, verdict, report, memory):
        _atomic_install_memory(str(active_memory), memory)
        if not hooks.push_memory(environment_.vm, str(active_memory)):
            raise RuntimeError('Canonical memory restore failed')
        state['learning_updates'] += 1
        episode = output.root / 'terminal_learning'
        episode.mkdir(parents=True, exist_ok=True)
        with harness.scope('phase2-target', f'cycle_{actor.cycle:03d}'):
            learned, diagnosis, history = _promote_learning(
                hooks=hooks, vm=environment_.vm, cfg=output.cfg, lineage=root, episode_dir=episode,
                experience_index=state['learning_updates'], before_memory=memory, actor_history=output.history,
                terminal_outcome=verdict.value, verifier_report=report, target=direction, audit_mode='exam',
                emit=lambda kind, **payload: emit(kind, **payload), project_open=False, corpus_path=str(corpus),
                memory_dir=active_memory, journal_dir=root / 'memory_journal',
                experience_kind='tb2-phase2-target-' + verdict.value.lower(), target_visible_inputs=())
        claim(episode / 'outcome.json', dict(verdict=verdict.value, diagnosis=diagnosis, memory=tree(active_memory),
                                             actor_model=output.cfg.model, same_actor_context=True))
        state['latest'] = dict(learned)
        return ActorLearning(learned, diagnosis)

    def evolve(direction, verdict, report, diagnosis, memory, index):
        boundary('practice')
        handle, vm = environment.practice()
        try:
            with harness.scope('phase2-curriculum', 'session'):
                result = evolve_until_ready(
                    vm, str(root / 'evolution_cycles' / f'cycle_{index:03d}'), direction, report, diagnosis, memory,
                    role('actor'), role('verifier'), role('curriculum'), role('memory'), corpus_path=str(corpus),
                    trigger_authority='phase2_outcome_protocol', triggering_outcome=verdict.value,
                    agentic_verifier_cfg=role('target'), target_visible_inputs=(), hooks=hooks, session=curriculum,
                    event_sink=lambda kind, **payload: emit(kind, **payload))
        finally:
            handle.close()
        if result.status not in ('ready_for_retry', 'stalled'):
            raise RuntimeError('Practice stopped without semantic completion: ' + result.status + ': ' + result.reason)
        state['latest'] = _read_memory_tree(result.memory_dir)
        return EvolutionResult(
            EvolutionStatus.READY_FOR_RETRY if result.status == 'ready_for_retry' else EvolutionStatus.STALLED,
            dict(state['latest']), result.projects, result.reason)

    loop_hooks = SelfEvolvingLoopHooks(
        fresh_target_environment=fresh_environment, fresh_target_verifier=lambda *args: {},
        fresh_target_actor=lambda memory, cycle: SimpleNamespace(memory=dict(memory), cycle=cycle),
        actor_work=work, verifier_verify=verify, actor_learn=learn, evolve=evolve,
        learn_on_pass=p.LEARN_ON_PASS, curriculum_after_pass=p.CURRICULUM_AFTER_PASS,
        release_target_environment=lambda environment_: environment_.vm.close(),
        on_event=lambda kind, payload: emit(kind, payload=payload))
    ceiling = None
    with harness.use(lane):
        try:
            result = run_self_evolving_loop(spec['instruction'], initial, loop_hooks)
        except Phase2Ceiling as exc:
            ceiling, result = str(exc), None
    if result is not None:
        result.environment.vm.close()
        memory, termination, verdict = result.memory, result.termination, result.verifier_verdict.value
        cycles, projects = result.target_cycles, result.practice_projects
    else:
        memory, termination, verdict = state['latest'], 'machine_ceiling_at_' + ceiling, None
        cycles, projects = state['cycles'], None
    target = frozen(dict(memory), root / 'memory_frozen')
    if tree(input_memory) != before:
        raise RuntimeError('Phase 2 changed its frozen input memory')
    record = dict(phase='phase2', status=termination, verdict=verdict, target_cycles=cycles,
                  practice_projects=projects, learning_updates=state['learning_updates'],
                  time_limits_inspected=state['time_limits'], machine_ceiling_reached=ceiling is not None,
                  memory=tree(target), official_evaluator_calls=0, wall_seconds=clock() - started,
                  transition_ready=verdict is not None and verdict != TargetVerdict.UNVERIFIED.value)
    claim(root / 'phase-result.json', record)
    return dict(record, memory_dir=str(target))

"""One finite wave using original RSIAgent practice, Verifier and memory roles.

The caller locks all waves before treatment, supplies the preceding wave bank,
and freezes each resulting bank for read-only exams. Two Actors and one memory
committer run; one retained-runtime Verifier fits the fourth lease. Interruptions
stop the experiment without automatically replaying requests or positions.
"""
import contextlib
import copy
import dataclasses
import json
import queue
import random
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import fence, lanes, protocol, sharing


def _no_scope(phase, position):
    return contextlib.nullcontext()


# v13: the handoff the framework reads for a branch whose Actor reached the limit without one of its own
CAP_HANDOFF = ('STATUS: SUBMIT\n'
               '[harness] The practice limit was reached before the Actor handed off; the project is taken as it '
               'stands.\n')


def practice_cap(hooks, turns, seconds, on_cap):
    """v13: the branch's Actor work ends after `seconds` of its loop's active time, as an exam's does at the task's
    official agent limit. The framework's clock is used (provider pauses excluded): each work segment gets what is
    left as its wall budget and ends at it with status safety_ceiling. v15: and after `turns` turns of its loop (the
    framework's iteration count), whichever comes first; each segment gets what is left of both. Upstream takes that status as an emergency
    and stops the attempt unless the Actor's handoff is in the guest; here the work phase then ends as if the Actor
    had handed off: the handoff the framework reads is CAP_HANDOFF (the Actor's own one, if it wrote one, stays), so
    the project goes as it stands to its Verifier and its commit. A segment that starts with nothing left ends at
    once the same way. A new Actor conversation (upstream's clean retry of a broken branch) starts a new clock."""
    from core.loop import LoopResult
    from explore.practice_loop import ACTOR_HANDOFF, PracticeInfrastructureError, _ACTOR_TOKEN, _parse_handoff
    clock = dict(used=0.0, turns=0, reached=False)

    def reach():
        clock['reached'] = True
        on_cap(round(clock['used'], 3), clock['turns'])

    def run_attempt(prompt, vm, cfg, sink, **kwargs):
        if getattr(cfg, 'practice_done_requires', '') != ACTOR_HANDOFF:
            return hooks.run_attempt(prompt, vm, cfg, sink, **kwargs)
        if not kwargs.get('initial_history'):
            clock.update(used=0.0, turns=0, reached=False)
        left, turns_left = seconds - clock['used'], turns - clock['turns']
        if left <= 0 or turns_left <= 0:
            if clock['reached']:      # the limit's handoff was given and the project still could not be captured
                raise PracticeInfrastructureError('the practice time limit was reached and the project was not '
                                                  'replayable')
            reach()
            return LoopResult(status='safety_ceiling'), list(kwargs.get('initial_history') or [])
        result, history = hooks.run_attempt(prompt, vm, cfg, sink,
                                            **dict(kwargs, wall_budget=left, iters_budget=turns_left))
        clock['used'] += result.wall_secs
        clock['turns'] += result.iters
        if result.status == 'safety_ceiling':
            reach()
        return result, history

    def read_guest_text(vm, path, *args, **kwargs):
        text = hooks.read_guest_text(vm, path, *args, **kwargs)
        if path == ACTOR_HANDOFF and clock['reached'] and _parse_handoff(text or '', _ACTOR_TOKEN) is None:
            return CAP_HANDOFF
        return text

    return dataclasses.replace(hooks, run_attempt=run_attempt, read_guest_text=read_guest_text)


def memory_cap(hooks,turns=30,seconds=2700):
    """One total envelope across BOTH original memory phases and continuations."""
    used=dict(turns=0,seconds=0.0)
    def run_attempt(prompt,vm,cfg,sink,**kwargs):
        remaining_turns=turns-used['turns'];remaining_seconds=seconds-used['seconds']
        if remaining_turns<=0 or remaining_seconds<=0:
            raise RuntimeError('Memory commit total safety ceiling reached; no fabricated success or replay')
        kwargs['iters_budget']=min(kwargs.get('iters_budget') or remaining_turns,remaining_turns)
        kwargs['wall_budget']=min(kwargs.get('wall_budget') or remaining_seconds,remaining_seconds)
        result,history=hooks.run_attempt(prompt,vm,cfg,sink,**kwargs)
        used['turns']+=result.iters;used['seconds']+=result.wall_secs
        if result.status=='safety_ceiling' or used['turns']>turns or used['seconds']>seconds:
            raise RuntimeError('Memory commit total safety ceiling reached; commit remains incomplete')
        return result,history
    return dataclasses.replace(hooks,run_attempt=run_attempt)


def lineage_name(arm, attempt):
    return arm if attempt == 1 else f'{arm}.attempt{attempt}'


def author(*, root, target_direction, curriculum_cfg, vm_factory, hooks, emit, order_seed, scope=_no_scope, wave_index=1):
    from explore import phase1_wave as wave
    root = Path(root)
    wave_name = f'wave_{wave_index:03d}'
    shared = root / 'shared_wave'
    empty = shared / 'empty_memory'
    hooks.install_memory(str(empty), {})
    desktop, vm = vm_factory()
    try:
        wave._push_canonical_memory(hooks, vm, str(empty))
        with scope('curriculum', wave_name):
            decision, _history = wave._author_wave(
                hooks=hooks, vm=vm, cfg=curriculum_cfg, target_direction=target_direction,
                previous_wave_outcomes='', history=[], sink_root=root / 'curriculum' / wave_name,
                target_query_conditioned=True)
        (shared / 'curriculum_decision.json').write_text(decision.raw)
        if decision.decision != 'WAVE':
            emit('PILOT_WAVE_NOT_AUTHORED', decision=decision.decision)
            return decision, ()
        order = list(decision.projects)
        random.Random(order_seed).shuffle(order)          # which projects start first is drawn, not authored
        projects = order[:protocol.MAX_WAVE_PROJECTS]
        assignments = tuple((index, project, shared / 'projects' / f'ep{index:03d}')
                            for index, project in enumerate(projects, 1))
        wave._capture_wave_fixtures(hooks=hooks, vm=vm, decision=decision, assignments=assignments,
                                    target_direction=target_direction)
    finally:
        desktop.close()
    (shared / 'WAVE.json').write_text(json.dumps({
        'authored_projects': len(decision.projects), 'used_projects': len(assignments),
        'truncated': len(decision.projects) > len(assignments), 'order_seed': order_seed,
        'authored_order': [p.project_id for p in decision.projects],
        'projects': [{'index': i, 'id': p.project_id} for i, p, _ in assignments]}, indent=1))
    emit('PILOT_WAVE_AUTHORED', authored=len(decision.projects), used=len(assignments))
    return decision, assignments


def load_wave(shared):
    """The authored wave of an earlier run of this block (pilot.py resume): the same projects and order."""
    from explore.phase1_wave import parse_wave_handoff
    shared = Path(shared)
    record = json.loads((shared / 'WAVE.json').read_text())
    decision = parse_wave_handoff((shared / 'curriculum_decision.json').read_text())
    by_id = {p.project_id: p for p in decision.projects}
    assignments = tuple((entry['index'], by_id[entry['id']], shared / 'projects' / f"ep{entry['index']:03d}")
                        for entry in record['projects'])
    return decision, assignments


def run(*, arm, root, assignments, target_direction, actor_cfg, memory_cfg, verifier_control_cfg,
        vm_factory, memory_vm_factory, corpus_path, hooks, emit, lane, scope=_no_scope, attempt=1, wave_index=1, initial_memory=None):
    from explore import phase1_wave as wave
    from explore.practice_loop import _atomic_json, _atomic_text, _manifest, _outcome_text, _read_memory_tree
    lineage = Path(root) / lineage_name(arm, attempt)
    memory_dir = lineage / 'memory'
    wave_dir = lineage / 'waves' / f'wave_{wave_index:03d}'
    journal_dir = wave_dir / 'memory_journal'
    start_dir = wave_dir / 'memory_snapshot'
    initial_memory = dict(initial_memory or {})
    hooks.install_memory(str(memory_dir), initial_memory)
    hooks.install_memory(str(start_dir), initial_memory)
    own = []
    for index, project, shared_dir in assignments:
        episode = wave_dir / 'episodes' / f'ep{index:03d}'
        shutil.copytree(shared_dir, episode)            # the shared fixtures and project.md, byte for byte
        own.append((index, project, episode))
    state = sharing.WaveState(arm, [f'ep{i:03d}' for i, _, _ in own], root=wave_dir,
                              events=lineage / 'SHARING_EVENTS.jsonl', memory_dir=memory_dir, start_dir=start_dir,
                              install=hooks.install_memory,
                              audit=lambda text: hooks.audit_text(text, authorized_instruction=target_direction))
    state.begin(initial_memory)
    actor_cfg = copy.deepcopy(actor_cfg)
    actor_cfg.system_extra += '\n\n' + protocol.SHARE_INSTRUCTION
    factory = lanes.guarded(vm_factory, lane)
    writer_factory = lanes.guarded(memory_vm_factory, lane)
    emit('PHASE1_WAVE_STARTED', arm=arm, attempt=attempt, projects=len(own), max_parallel=protocol.MAX_PARALLEL)

    errors, order, outcomes = [], [], {}
    commits = queue.Queue()

    def fail(exc, where, project):
        errors.append(exc)
        lane.abort.set()
        emit('PHASE1_' + where.upper() + '_EXCEPTION', arm=arm, attempt=attempt, project=project,
             error_type=type(exc).__name__, error=str(exc), root_cause=not isinstance(exc, lanes.Aborted))

    def execute(index, project, episode):
        name = f'ep{index:03d}'
        if lane.abort.is_set():
            state.event('branch_not_started', branch=name)
            return
        def on_cap(active_seconds, turns):
            state.event('branch_cap_reached', branch=name, active_seconds=active_seconds, turns=turns)
            emit('PHASE1_BRANCH_CAP_REACHED', arm=arm, attempt=attempt, project=index, active_seconds=active_seconds,
                 turns=turns)

        branch_hooks = practice_cap(sharing.branch_hooks(hooks, state, name, hooks.run_attempt),
                                    protocol.PRACTICE_TURNS, protocol.PRACTICE_WALL_SECONDS, on_cap)
        try:
            with scope('phase1-' + arm, name):   # a pool thread starts without the caller's request scope
                start = state.start_snapshot(name)
                branch = wave._execute_branch(
                    vm_factory=factory, hooks=branch_hooks, project_index=index, project=project,
                    episode_dir=episode, wave_memory_dir=start, actor_cfg=copy.deepcopy(actor_cfg),
                    verifier_control_cfg=copy.deepcopy(verifier_control_cfg), target_direction=target_direction)
        except BaseException as exc:              # noqa: BLE001 - stop the attempt before this thread takes
            fail(exc, 'branch', index)            # the next queued project
            return
        branch.desktop.close()                    # park until its commit (upstream park_verified_branches)
        branch.desktop, branch.vm = None, None
        state.event('branch_verified', branch=name, terminal_outcome=branch.terminal_outcome)
        emit('PHASE1_BRANCH_VERIFIED', arm=arm, attempt=attempt, project=index,
             terminal_outcome=branch.terminal_outcome)
        commits.put(branch)

    def commit(branch):
        name = f'ep{branch.project_index:03d}'
        report = fence.mask_text(branch.verifier_report)
        if report != branch.verifier_report:
            state.event('verifier_report_masked', branch=name)
            branch.verifier_report = report
        branch.desktop, branch.vm = writer_factory()
        try:
            wave._replay(hooks, branch.vm, str(branch.episode_dir / 'candidates/cycle_001'))
            state.begin_commit(name)
            commit_success = False
            try:
                with scope('commit-' + arm, name):
                    memory_record = wave._commit_branch_memory(
                        branch=branch, hooks=memory_cap(dataclasses.replace(
                            hooks, install_memory=state.merging_install(hooks.install_memory))),
                        memory_cfg=memory_cfg, canonical_memory_dir=memory_dir, journal_dir=journal_dir,
                        corpus_path=corpus_path, target_direction=target_direction)
                    commit_success = True
            finally:
                state.end_commit(name, success=commit_success)
        finally:
            branch.desktop.close()
        record = {'schema_version': 5, 'arm': arm, 'attempt': attempt, 'wave_index': wave_index,
                  'project_index': branch.project_index, 'project_id': branch.project.project_id,
                  'project': branch.project.instruction, 'terminal_outcome': branch.terminal_outcome,
                  'verification_cycles': 1, 'actor_handoffs': [branch.actor_handoff],
                  'verifier_reports': [branch.verifier_report], 'wave_memory_snapshot': _manifest(branch.wave_memory),
                  'memory_before': memory_record['before'], 'memory_after': memory_record['after'],
                  'memory_changes': memory_record['changes'], 'commit_position': len(order) + 1}
        _atomic_json(branch.episode_dir / 'outcome.json', record)
        _atomic_text(branch.episode_dir / 'outcome.md', _outcome_text(record) + '\n\nMEMORY CHANGES:\n'
                     + json.dumps(memory_record['changes'], ensure_ascii=False, indent=2, sort_keys=True))
        order.append(branch.project_index)
        outcomes[branch.project_index] = branch.terminal_outcome
        emit('PHASE1_BRANCH_MEMORY_COMMITTED', arm=arm, attempt=attempt, project=branch.project_index,
             terminal_outcome=branch.terminal_outcome, memory_changes=memory_record['changes'])

    def committer():
        while True:
            branch = commits.get()
            if branch is None:
                return
            if lane.abort.is_set():
                state.event('commit_skipped', branch=f'ep{branch.project_index:03d}')
                continue
            try:
                commit(branch)
            except BaseException as exc:      # noqa: BLE001 - recorded, and the attempt stops
                fail(exc, 'commit', branch.project_index)

    thread = threading.Thread(target=committer, name=f'rsi-{arm}-commit', daemon=True)
    thread.start()
    try:
        with ThreadPoolExecutor(max_workers=min(protocol.MAX_PARALLEL, len(own)),
                                thread_name_prefix=f'rsi-{arm}') as pool:
            futures = {pool.submit(execute, i, p, e): i for i, p, e in own}
            for future in as_completed(futures):
                exc = future.exception()          # execute() records its own failures; this is a last resort
                if exc is not None:
                    fail(exc, 'branch', futures[future])
    finally:
        commits.put(None)
        thread.join()
    if errors:
        from explore.practice_loop import PracticeBoundaryError
        roots = [e for e in errors if not isinstance(e, lanes.Aborted)] or errors
        raise next((e for e in roots if isinstance(e, PracticeBoundaryError)), roots[0])
    bank = _read_memory_tree(str(memory_dir))
    notes_in_bank = sorted(n for n in bank if n.startswith(protocol.NOTE_DIR + '/'))
    result = {'arm': arm, 'attempt': attempt, 'wave_index': wave_index, 'projects': len(own),
              'outcomes': {str(k): v for k, v in sorted(outcomes.items())}, 'commit_order': order,
              'notes_written': len(state.board.notes), 'notes_in_final_bank': notes_in_bank,
              'memory_manifest': _manifest(bank), 'memory_dir': str(memory_dir),
              'journal_dir': str(journal_dir),
              'journal_manifest': __import__('rsiagent_return_v3.records',fromlist=['tree']).tree(journal_dir)}
    _atomic_json(wave_dir / 'PHASE1_RESULT.json', result)
    emit('PHASE1_WAVE_COMPLETED', arm=arm, attempt=attempt, commit_order=order)
    return result

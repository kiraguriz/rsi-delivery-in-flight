"""One exam: a fresh attempt at the original task with a frozen memory (or none), then the native grade.

This is the original's own evaluation (benchmarks/ale/worker.py evaluation, used for its baseline and its Phase 3):
the same loop call with the original's evaluation settings (protocol.exam_config), the memory mounted read-only and
listed in the opening message by the original's memory preamble, nothing written back. The Actor has the original's
two tools and no stop tool; an attempt ends when its Verifier accepts it, when the original's loop finds it stalled,
or at the task's time limit or this run's turn limit, and is graded as it stands in every case.

The request scope is 'assessment', the name our sending layer knows an exam by.

The public lock is written before the grader runs; the grade is never shown to any role.
"""
import dataclasses
import time
from pathlib import Path

from rsiagent_return_v3.records import claim, tree, utc
from . import protocol as p


def evaluate(root, row, spec, memory_dir, *, environment, lane, scope, grade, guard=lambda: None,
             clock=time.monotonic, known=lambda exc: None):
    """row: dict(id, kind, seed); memory_dir: a frozen memory tree, or None for an attempt without memory.

    known(exc): for an Actor ending whose results are all known (a reply cut off at a cap, an incomplete reply), a
    dict describing it; the candidate is then graded as it stands (user rule 2026-11-04). None: the exception stands.
    """
    from core.actor import build_system
    from core.loop import run_with_resume
    from core.trace import ArtifactSink
    from explore.practice_loop import _listing, _read_memory_tree
    from rsi_share_v33.memory import memory_preamble
    root = Path(root)
    memory = _read_memory_tree(str(memory_dir)) if memory_dir else {}
    before = tree(memory_dir) if memory_dir else {}
    claim(root / 'START.json', dict(utc=utc(), row=row, memory_manifest=before))
    vm, sessions, started, outcome, sink = None, {}, clock(), None, None
    try:
        guard()
        vm = environment.target(memory=memory)
        cfg = p.exam_config(spec['agent_seconds'], str(memory_dir) if memory else '')
        sink = ArtifactSink(str(root / 'actor'))
        try:
            with scope(lane, 'assessment', row['id'], row['seed']):
                result, history = run_with_resume(
                    spec['instruction'], vm, cfg, sink, opening_extra=memory_preamble(_listing(memory)) if memory else '',
                    verifier_sessions=sessions, ask_user=lambda question: p.NO_USER)
            sink.save_transcript(build_system(cfg), history)
            sink.save_result(dataclasses.asdict(result))
            outcome = dict(state='actor_ended', actor_status=result.status, turns=result.iters,
                           verifier_route=getattr(result, 'verifier_route', None))
        except BaseException as exc:
            ending = known(exc)
            if ending is None:
                raise
            sink.save_result(dict(status='interrupted_known', wall_secs=clock() - started, **ending))
            outcome = dict(state='actor_ended', actor_status='interrupted_known', **ending)
        finally:
            for session in sessions.values():
                session.close_executor()
        if memory_dir and tree(memory_dir) != before:
            raise RuntimeError('An exam changed its frozen memory')
        claim(root / 'PUBLIC_LOCK.json', dict(utc=utc(), row=row, outcome=outcome, memory_manifest=before,
              public_artifacts=tree(root / 'actor'), active_seconds=clock() - started, scores_read=False))
        score = grade(vm, root / 'grading', root / 'PUBLIC_LOCK.json')
        reward = (score.get('rewards') or {}).get('reward') if isinstance(score, dict) else None
        if type(reward) not in (int, float) or reward not in (0, 1):
            raise RuntimeError('The native grade has no valid binary reward; the exam stays unscored')
        claim(root / 'RESULT.json', dict(row=row, state='scored', outcome=outcome))
        return dict(id=row['id'], kind=row['kind'], state='scored', actor_status=outcome['actor_status'])
    except BaseException as exc:
        record = dict(utc=utc(), row=row, state='interrupted', error=type(exc).__name__, detail=str(exc)[:1500])
        if not (root / 'PUBLIC_LOCK.json').exists():
            claim(root / 'PUBLIC_LOCK.json', dict(record, scores_read=False))
        claim(root / 'INTERRUPTION.json', record)
        raise
    finally:
        if vm is not None:
            vm.close()

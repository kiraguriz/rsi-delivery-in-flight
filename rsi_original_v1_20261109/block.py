"""One block of the original pipeline on one task at one Actor effort.

    exams without memory -> Phase 1 -> exams on the Phase 1 memory -> Phase 2 -> exams on the final memory

The comparison with our own version uses the last exams (the complete original) and reports the middle ones beside them
(the original's first phase alone). Practice time is each phase's wall clock; practice tokens are read from the request
records by phase afterwards. This module reads no score: an exam's native grade stays in its own folder.

The caller supplies the guests, the request lanes and the grader, so the same code runs on Docker with the real clients
and on directory guests with scripted models (test_original.py).
"""
import concurrent.futures
import time
from pathlib import Path

from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, utc
from . import protocol as p
from .harness import Harness, seed_of

PARTS = ('none', 'phase1', 'exam1', 'phase2', 'exam2')


def run(output, spec, *, effort, block, seed, environment, make_lane, grade, fence_roots, guard=lambda: None,
        parts=PARTS, exams=p.EXAMS, exam_workers=1, clock=time.monotonic):
    """Runs the block's parts in order and returns its public record (no scores)."""
    activate()
    from llm.client import install_transport
    from rsi_share_v33 import fence, lanes, tb2, protocol as shared
    from rsi_share_v33.memory import install as install_memory_path
    from . import exam, phases
    p.effort_check(effort)
    unknown = [part for part in parts if part not in PARTS]
    if unknown:
        raise ValueError('Unknown block parts: ' + ', '.join(unknown))
    root = Path(output)
    root.mkdir(parents=True, exist_ok=False)
    claim(root / 'BLOCK.json', dict(utc=utc(), block=block, seed=seed, task=spec['task'], effort=effort,
                                    parts=list(parts), exams=exams, upstream_commit=p.UPSTREAM_COMMIT))
    # the shared guest and fence helpers read the task from their own module
    shared.bind_task(dict(task=spec['task'], dir=spec['dir'], image=spec['image'],
                          target_inputs=spec['target_inputs'], agent_seconds=spec['agent_seconds']))
    # process-local pieces the Docker guests need (CHANGES.zh-CN.md): an absolute memory path in the preamble, the
    # grader-path guard, and guest checks that do not need python3 in the task image
    install_memory_path()
    fence.install_program_guard()
    tb2.install_guest_checks()
    install_transport(lanes.Router())
    gate = fence.Fence.prepare(root / 'PUBLIC_FENCE.json', roots=tuple(fence_roots))
    hooks = gate.hooks()
    events = root / 'EVENTS.jsonl'
    from rsiagent_return_v3.records import event
    harness = Harness(seconds=spec['agent_seconds'], block_seed=seed,
                      emit=lambda kind, **fields: event(events, kind, **fields)).install()
    record = dict(block=block, task=spec['task'], effort=effort, parts={})

    def examine(kind, memory_dir):
        rows = [dict(id=f'b{block:02d}-{kind}-e{k}', kind=kind, test=k, seed=seed_of(seed, 'exam', kind, k))
                for k in range(1, exams + 1)]
        started = clock()

        def one(row):
            guard()
            return exam.evaluate(root / 'exams' / row['id'], row, spec, memory_dir, environment=environment,
                                 lane=make_lane(row['id']), scope=lanes.scope, grade=grade, guard=guard)

        with concurrent.futures.ThreadPoolExecutor(max_workers=exam_workers) as pool:
            done = list(pool.map(one, rows))
        return dict(positions=done, wall_seconds=clock() - started)

    try:
        memory1 = memory2 = None
        if 'none' in parts:
            record['parts']['none'] = examine('none', None)
        if 'phase1' in parts:
            guard()
            result = phases.phase1(root / 'phase1', spec, environment=environment, hooks=hooks, corpus=gate.path,
                                   harness=harness, lane=make_lane(f'b{block:02d}-phase1'), clock=clock)
            memory1 = result['memory_dir']
            record['parts']['phase1'] = {k: v for k, v in result.items() if k != 'memory'}
        if 'exam1' in parts:
            if memory1 is None:
                raise RuntimeError('The Phase 1 exams need Phase 1')
            record['parts']['exam1'] = examine('phase1', memory1)
        if 'phase2' in parts:
            if memory1 is None:
                raise RuntimeError('Phase 2 starts from the Phase 1 memory')
            guard()
            result = phases.phase2(root / 'phase2', spec, memory1, environment=environment, hooks=hooks,
                                   corpus=gate.path, harness=harness, lane=make_lane(f'b{block:02d}-phase2'),
                                   clock=clock)
            memory2 = result['memory_dir']
            record['parts']['phase2'] = {k: v for k, v in result.items() if k != 'memory'}
        if 'exam2' in parts:
            if memory2 is None:
                raise RuntimeError('The final exams need Phase 2')
            record['parts']['exam2'] = examine('phase2', memory2)
        record.update(utc=utc(), status='complete', scores_read=False)
        claim(root / 'BLOCK_RESULT.json', record)
        return record
    except BaseException as exc:
        claim(root / 'BLOCK_INTERRUPTION.json', dict(utc=utc(), status='interrupted', error=type(exc).__name__,
                                                     detail=str(exc)[:1500], parts_done=sorted(record['parts']),
                                                     scores_read=False))
        raise
    finally:
        harness.uninstall()
        install_transport(None)

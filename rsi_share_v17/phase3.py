"""Phase 3: frozen-memory exams on the original task: each arm's bank and empty memory, interleaved.

Upstream's frozen-memory attempt (run_with_resume: the Actor and its Verifier, Curriculum and memory updates
off), as Codex's adapter runs it. Per block: protocol.EXAMS_PER_ARM exams with each arm's bank and
protocol.EMPTY_EXAMS with empty memory; exam k of every condition uses the same seed. Each exam sends through
its own lane, so a failed request ends that exam only.

An exam that ends normally is locked and then graded, whatever its end status or Verifier route (upstream
grades every finished attempt); the status is recorded with it. An exam stopped by an exception (an unknown
request, a container failure) is an interruption: never graded, rerun once with a new seed, then missing.
An exam cut by a coordinator stop (no unknown request in its lane) is marked STOPPED.json: not graded, not
counted, and started again from the beginning when the block continues (pilot.py). Scores are written only
into the exam's own grading/SCORE.json and RESULT.json; the shared status file carries states only, and the
analysis reads scores only at the end of the experiment (analyze.py final).

v7: the exam Actor's requests carry the framework's own fold notice (core.loop._memory_revisit(cfg, "fold")) for
the transport to add after a provider compaction, as the framework adds it after its own fold; it is empty for an
exam without memory, as in the framework.

v13: the exam Actor's own loop stops at the task's official agent limit (protocol.CAP_SECONDS), as in the screening;
an exam that ends there is locked and graded like any other normal end (status safety_ceiling).
"""
import dataclasses
import hashlib
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, save, tree, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from . import lanes, protocol, transport
from .protocol import role_config

EMPTY = 'empty'
NO_HINTS = 'All public task inputs are available in this environment. No extra hints are available.'
MEMORY_READ = re.compile(r'(?:~|/home/user|\$HOME)/\.memory')


def seed(block_seed, *parts):
    text = ':'.join(str(p) for p in (block_seed,) + parts)
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:4], 'big') & 0x7fffffff


def positions(arms, block_seed, attempt=1):
    """Every exam of the block, interleaved by k. Attempt 2 is the rerun of an interrupted exam."""
    rows = []
    count = max(protocol.EXAMS_PER_ARM, protocol.EMPTY_EXAMS)
    for k in range(1, count + 1):
        for arm in tuple(arms) + (EMPTY,):
            if k > (protocol.EMPTY_EXAMS if arm == EMPTY else protocol.EXAMS_PER_ARM):
                continue
            suffix = '' if attempt == 1 else f'-r{attempt}'
            rows.append({'id': f't{k:02d}-{arm}{suffix}', 'test': k, 'arm': arm, 'attempt': attempt,
                         'seed': seed(block_seed, 'phase3', k) if attempt == 1
                         else seed(block_seed, 'phase3', k, arm, f'attempt{attempt}')})
    return rows


def memory_reads(actor_dir):
    """How many programs the exam Actor ran name ~/.memory (its own programs only: not the opening message,
    which names ~/.memory in every exam, and not its Verifier's)."""
    return sum(1 for path in sorted(Path(actor_dir).glob('iter_*/program.*'))
               if MEMORY_READ.search(path.read_text(errors='ignore')))


def evaluate(factory, output, position, memory_root, memory_volume, *, grader, lane):
    activate()
    from core.actor import build_system
    from core.loop import _memory_revisit, run_with_resume
    from core.trace import ArtifactSink
    from explore.charter import memory_preamble
    from explore.practice_loop import _listing, _read_memory_tree
    root = Path(output) / 'phase3' / position['id']
    claim(root / 'START.json', dict(utc=utc(), position=position))
    task = protocol.public_task()
    with_memory = position['arm'] != EMPTY
    original = tree(memory_root) if with_memory else {}
    vm, sessions, start = None, {}, time.monotonic()
    try:
        vm = factory.create(task['image'], role='target', memory_volume=memory_volume)
        cfg = role_config('target', memory_dir=str(memory_root) if with_memory else '')
        cfg.wall_clock_secs = protocol.CAP_SECONDS        # v13: the task's official agent limit (v5-v12: none)
        memory = _read_memory_tree(str(memory_root)) if with_memory else {}
        sink = ArtifactSink(str(root / 'actor'))
        with lanes.scope(lane, 'phase3', position['id'], position['seed']), \
                transport.fold_notices({'target': _memory_revisit(cfg, 'fold')}):
            try:
                result, history = run_with_resume(task['instruction'], vm, cfg, sink,
                                                  opening_extra=memory_preamble(_listing(memory)),
                                                  verifier_sessions=sessions, ask_user=lambda q: NO_HINTS)
            finally:
                for session in sessions.values():
                    session.close_executor()
        sink.save_transcript(build_system(cfg), history)
        sink.save_result(dataclasses.asdict(result))
        if with_memory and tree(memory_root) != original:
            raise InfrastructureFailure('Frozen host memory changed')
        public = dict(utc=utc(), position=position, actor_status=result.status, verifier_route=result.verifier_route,
                      grounded_verdict=(result.status in {'done', 'evolve'}
                                        and result.verifier_route in {'HANDOFF', 'EVOLVE'}),
                      verifier_report_sha256=hashlib.sha256((result.verifier_report or '').encode()).hexdigest(),
                      public_artifacts=tree(root / 'actor'), attached_memory=original,
                      memory_reads=memory_reads(root / 'actor'), active_wall_seconds=time.monotonic() - start,
                      cap_seconds=protocol.CAP_SECONDS, official_score_read=False, experience_updates_allowed=False)
        claim(root / 'PUBLIC_LOCK.json', public)
        score = grader(vm, root / 'grading', root / 'PUBLIC_LOCK.json')
        claim(root / 'RESULT.json', dict(position=position, state='scored', score=score,
                                         actor_status=result.status, verifier_route=result.verifier_route,
                                         active_wall_seconds=public['active_wall_seconds'],
                                         cap_seconds=protocol.CAP_SECONDS))
        return dict(position=position, state='scored')
    except Exception as exc:
        if not (root / 'PUBLIC_LOCK.json').exists():
            claim(root / 'PUBLIC_LOCK.json', dict(utc=utc(), position=position, state='infrastructure_interruption',
                                                exception=type(exc).__name__, detail=str(exc),
                                                public_artifacts=tree(root / 'actor') if (root / 'actor').exists() else {},
                                                official_score_read=False))
        claim(root / 'INTERRUPTION.json', dict(utc=utc(), exception=type(exc).__name__, detail=str(exc)))
        raise
    finally:
        if vm is not None:
            vm.close()


def run(factory, output, banks, *, grader, make_lane, block_seed, arms=protocol.ARMS, done=(), interrupted=(),
        workers=protocol.EXAM_PARALLEL, stopping=lambda: False):
    """banks: arm -> host memory directory. done: exam ids finished in an earlier run of this block (carried
    over, not rerun); interrupted: exam ids interrupted there (their rerun is attempt 2). Under a coordinator
    stop no exam is rerun or counted missing: an exam it cut is marked STOPPED, one with an unknown request
    is an interruption left for the block's continuation."""
    from explore.practice_loop import _read_memory_tree
    image = protocol.public_task()['image']
    volumes = {arm: factory.memory_volume(image, _read_memory_tree(str(path))) for arm, path in banks.items()}
    volumes[EMPTY] = factory.memory_volume(image, {})
    rows, missing = [], []
    first = {p['id']: p for p in positions(arms, block_seed)}
    retry = {p['id'][:-3]: p for p in positions(arms, block_seed, attempt=2)}
    todo = [p for i, p in first.items() if i not in done and i not in interrupted]
    todo += [retry[i] for i in first if i in interrupted]
    status = Path(output) / 'PHASE3_STATUS.json'

    def submit(pool, position):
        lane = make_lane('exam-' + position['id'])
        future = pool.submit(evaluate, factory, output, position, banks.get(position['arm']),
                             volumes[position['arm']], grader=grader, lane=lane)
        return future, lane

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='rsi-phase3') as pool:
        futures = {}
        for p in todo:
            future, lane = submit(pool, p)
            futures[future] = (p, lane)
        while futures:
            for future in as_completed(list(futures)):
                position, lane = futures.pop(future)
                try:
                    rows.append(future.result())
                except Exception as exc:
                    error = f'{type(exc).__name__}: {exc}'
                    root = Path(output) / 'phase3' / position['id']
                    if stopping() and not lane.fatal.is_set():
                        claim(root / 'STOPPED.json', dict(utc=utc(), error=error))
                        rows.append(dict(position=position, state='stopped', error=error))
                    elif stopping():
                        rows.append(dict(position=position, state='interrupted_after_stop', error=error))
                    elif position['attempt'] < protocol.EXAM_ATTEMPTS:
                        rerun = retry[position['id']]
                        future, rerun_lane = submit(pool, rerun)
                        futures[future] = (rerun, rerun_lane)
                        rows.append(dict(position=position, state='interrupted_rerun', error=error))
                    else:
                        missing.append(position['id'])
                        rows.append(dict(position=position, state='missing', error=error))
                save(status, dict(utc=utc(), positions=[{'id': r['position']['id'], 'state': r['state']}
                                                        for r in rows], carried_over=sorted(done)))
                break
    return rows, missing

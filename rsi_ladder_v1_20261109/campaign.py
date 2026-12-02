"""A cell's blocks, one after the other; in a block its parts in protocol.order.

Each part is followed by its exams. An exam and one of our attempts end the same way (opus-live-round1's rules):

  the Actor ends                       settle its requests, lock what is public, then grade the candidate twice in a
                                       row, one grading at a time in the whole run; the first is the native score
  a known interruption                 (a Verifier reply cut off at its cap every time, an incomplete Luna reply, a
                                       request over the input bound): graded as it stands (user rule 2026-11-04)
  an unknown Luna request              the position ends unscored; never resent; the run goes on
  a Docker failure on its container    the position ends unscored; the run goes on
  the grader gives no binary reward    the position ends unscored; the run goes on
More than protocol.UNKNOWN_POSITIONS_MAX unknown or DOCKER_POSITIONS_MAX Docker endings stop the run.

The original's two phases are single units: one of the endings above inside a phase ends the block's original part
there (recorded, later phases and their exams not run) and the run goes on; anything else stops the run for review.

Context carries what differs between a real run and an offline one: the runtime (guests and request lanes), the
grader, the candidate archive, and the two bookkeeping steps around a position (settle, close).
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_original_v1_20261109 import exam, phases
from rsi_original_v1_20261109.environment import Environment
from rsi_original_v1_20261109.harness import Harness
from rsi_ours_v1_20261109 import delivery, groups, notes, protocol as ours
from rsi_ours_v1_20261109.attempts import Attempts
from . import protocol as p

GRADE_LOCK = threading.Lock()
KNOWN = dict(
    position_input_bound='A Luna request stayed above the input bound after trimming; never sent (zero cost)',
    position_cap_truncated='Every Verifier reply in one step was cut off at the output cap (known results)',
    position_incomplete='A Luna reply ended incomplete (usage booked); never decoded or resent')
STATES = ('completed', 'interrupted_known', 'interrupted_unknown', 'interrupted_docker', 'grade_failed')


def known_ending(exc):
    """A position ending whose results are all known, as a dict; None for anything else."""
    from opus_git_stagger_v1_20261103 import verifier_cap
    from opus_hard_screen_v7_20261104 import cpa_refusal
    cut = verifier_cap.cause(exc)
    if cut is not None:
        return dict(kind='position_cap_truncated', request_ids=list(cut.attempts))
    partial = cpa_refusal.incomplete(exc)
    if partial is not None:
        return dict(kind='position_incomplete', request_ids=[partial])
    if cpa_refusal.too_large(exc):
        return dict(kind='position_input_bound', request_ids=[])
    return None


def lost_request(exc):
    from opus_hard_screen_v7_20261104 import cpa_refusal
    return cpa_refusal.lost(exc)


def docker_failure(exc):
    from opus_effort_screen_v1_20261106.campaign import docker_failure as find
    return find(exc)


class Context:
    def __init__(self, runtime, spec, image, *, grade, archive, settle, close, write, fence_roots,
                 admit=lambda: True, stopping=lambda exc: False, exams=p.EXAMS, exam_slots=p.EXAM_SLOTS,
                 stagger=ours.STAGGER_SECONDS, tick=1.):
        self.runtime, self.spec, self.image = runtime, spec, image
        self.grade, self.archive, self.settle, self.close, self.write = grade, archive, settle, close, write
        self.fence_roots, self.admit, self.stopping = tuple(fence_roots), admit, stopping
        self.exams, self.exam_slots, self.stagger, self.tick = exams, exam_slots, stagger, tick
        self.attempts = Attempts(runtime, spec, image, archive=archive)
        self.schedule = runtime.root / 'SCHEDULE.jsonl'
        self.tally, self.unknown, self.docker = threading.Lock(), [], []
        self.pool = None

    def position(self, row):
        return self.runtime.root / 'positions' / row['id']


def prepare(spec):
    """Process-local pieces the guests and the original's loops need, before the first position: the task the shared
    guest helpers read from their own module, an absolute memory path in the memory preamble, the grader-path guard,
    guest checks that need no python3 in the task image, and the request router (every model request of this process
    then goes through a lane; without it the framework would look for a client of its own)."""
    activate()
    from llm.client import install_transport
    from rsi_share_v33 import fence, lanes, tb2, protocol as shared
    from rsi_share_v33.memory import install as install_memory_path
    shared.bind_task(dict(task=spec['task'], dir=spec['dir'], image=spec['image'],
                          target_inputs=spec['target_inputs'], agent_seconds=spec['agent_seconds']))
    install_memory_path()
    fence.install_program_guard()
    tb2.install_guest_checks()
    install_transport(lanes.Router())


# ---- how a position ends ---------------------------------------------------------------------------------------------

def unscored(ctx, row, exc):
    """An ending without a score that lets the run go on (its state), or re-raises exc."""
    root = ctx.position(row)
    lost = lost_request(exc)
    if lost is not None:
        with ctx.tally:
            ctx.unknown.append(row['id'])
            if len(ctx.unknown) > p.UNKNOWN_POSITIONS_MAX:
                raise RuntimeError('Too many positions ended with an unknown Luna request; the run stops') from exc
        claim(root / 'INTERRUPTED_UNKNOWN.json', dict(
            utc=utc(), position=row['id'], request_id=lost, scored=False, replay_prohibited=True,
            counts_as='unscored (result unknown)',
            reason='A Luna request forwarded upstream ended without a result (unknown, risk retained)'))
        event(ctx.schedule, 'position_unknown', position=row['id'], request_id=lost, epoch=time.time())
        ctx.settle(row, lost=lost)
        return 'interrupted_unknown'
    failed = None if ctx.stopping(exc) else docker_failure(exc)
    if failed is None:
        raise exc
    with ctx.tally:
        ctx.docker.append(row['id'])
        if len(ctx.docker) > p.DOCKER_POSITIONS_MAX:
            raise RuntimeError('Too many positions ended with a Docker failure; the run stops') from exc
    claim(root / 'INTERRUPTED_DOCKER.json', dict(utc=utc(), position=row['id'], detail=failed[:300], scored=False,
                                                 counts_as='unscored (its container\'s state is not known)'))
    event(ctx.schedule, 'position_docker_failure', position=row['id'], epoch=time.time())
    ctx.settle(row)
    return 'interrupted_docker'


def grade_twice(ctx, row, vm):
    """The native score after the public lock, then a second grading of the same candidate (reported only)."""
    root = ctx.position(row)
    lock = root / 'PUBLIC_LOCK.json'
    with GRADE_LOCK:
        started = time.time()
        score = ctx.grade(vm, root / 'grading', lock)
        reward = (score.get('rewards') or {}).get('reward') if isinstance(score, dict) else None
        if type(reward) not in (int, float) or reward not in (0, 1):
            raise RuntimeError('Missing original binary reward')
        try:
            ctx.grade(vm, root / 'grading2', lock)
        except Exception as exc:
            if ctx.stopping(exc):
                raise
            claim(root / 'GRADE2_FAILED.json', dict(utc=utc(), error=type(exc).__name__, detail=str(exc)[:300],
                                                    reported_only=True))
        event(ctx.schedule, 'graded', position=row['id'], seconds=round(time.time() - started, 1), epoch=time.time())
    return score


def grade_failed(ctx, row, exc):
    if ctx.stopping(exc):
        raise exc
    claim(ctx.position(row) / 'GRADE_FAILED.json', dict(
        utc=utc(), position=row['id'], error=type(exc).__name__, detail=str(exc)[:300], scored=False,
        reason='The native grader gave no binary reward'))
    event(ctx.schedule, 'position_grade_failed', position=row['id'], epoch=time.time())
    return 'grade_failed'


def attempt(ctx, row):
    """One of our group attempts, to its end state."""
    root = ctx.position(row)
    try:
        state = 'completed'
        try:
            ctx.attempts(row)
        except BaseException as exc:
            ending = known_ending(exc)
            if ending is None:
                return unscored(ctx, row, exc)
            claim(root / 'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'], scored=True,
                                                        counts_as='graded as is (user rule 2026-11-04)',
                                                        reason=KNOWN[ending['kind']], **ending))
            event(ctx.schedule, ending['kind'], position=row['id'], epoch=time.time())
            state = 'interrupted_known'
        ctx.settle(row)
        group = row['group']
        facts = delivery.audit(root, row, ctx.attempts.boards[group], ctx.attempts.modes[group])
        public = root / 'PUBLIC_LOCK.json'
        claim(ctx.runtime.root / 'position_locks' / row['id'] / 'PUBLIC_LOCK.json', dict(
            utc=utc(), scores_read=False, position=row['id'], group=group, mode=row['mode'], k=row['k'],
            public_lock_sha256=sha(public), delivery_sha256=sha(root / 'DELIVERY.jsonl'), **facts))
        try:
            grade_twice(ctx, row, ctx.attempts.vms[row['id']])
        except Exception as exc:
            return grade_failed(ctx, row, exc)
        claim(root / 'RESULT.json', dict(row=row, utc=utc(), state='scored', ending=state))
        event(ctx.schedule, 'position_scored', position=row['id'], epoch=time.time())
        return state
    finally:
        ctx.close(row)


def examine_one(ctx, row, memory_dir):
    """One exam, to its end state."""
    root = ctx.position(row)
    seen = {}

    def known(exc):
        ending = known_ending(exc)
        if ending is not None:
            seen.update(ending)
            claim(root / 'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'], scored=True,
                                                        counts_as='graded as is (user rule 2026-11-04)',
                                                        reason=KNOWN[ending['kind']], **ending))
            event(ctx.schedule, ending['kind'], position=row['id'], epoch=time.time())
        return ending

    graded = {}

    def grade(vm, folder, lock):
        ctx.settle(row)
        ctx.archive(vm, root / 'candidate', 'BEFORE_GRADING')
        try:
            return grade_twice(ctx, row, vm)
        except Exception as exc:
            graded['failure'] = exc
            raise
    factory = ctx.runtime.factory(row['id'], task=ctx.spec['task'])
    lane = ctx.runtime.backend(row['id'])
    from rsi_share_v33 import lanes
    try:
        event(ctx.schedule, 'position_start', position=row['id'], exam_kind=row['kind'], epoch=time.time())
        try:
            exam.evaluate(root, row, ctx.spec, memory_dir, environment=Environment(factory, ctx.image), lane=lane,
                          scope=lanes.scope, grade=grade, guard=ctx.runtime.guard, known=known)
        except BaseException as exc:
            if 'failure' in graded:
                return grade_failed(ctx, row, graded['failure'])
            return unscored(ctx, row, exc)
        event(ctx.schedule, 'position_scored', position=row['id'], epoch=time.time())
        return 'interrupted_known' if seen else 'completed'
    finally:
        ctx.close(row)


def examine(ctx, block, kind, memory_dir):
    """One set of exams, exam_slots at once, started stagger seconds apart; returns their end states."""
    rows = p.exam_rows(block, kind, ctx.spec['task'], ctx.exams)
    started = time.time()
    event(ctx.schedule, 'exams_start', block=block, exam_kind=kind, memory=memory_dir is not None, epoch=started)
    with ThreadPoolExecutor(max_workers=ctx.exam_slots) as pool:
        futures = []
        for index, row in enumerate(rows):
            ctx.runtime.guard()
            if index:
                time.sleep(ctx.stagger)
            while not ctx.admit():
                ctx.runtime.guard()
                time.sleep(ctx.tick)
            futures.append(pool.submit(examine_one, ctx, row, memory_dir))
        states = {row['id']: future.result() for row, future in zip(rows, futures)}
    return dict(kind=kind, memory=memory_dir is not None, positions=states, wall_seconds=time.time() - started)


# ---- the parts of a block --------------------------------------------------------------------------------------------

def original_part(ctx, block):
    from rsi_share_v33 import fence
    base = ctx.runtime.root / 'blocks' / f'b{block:02d}' / 'original'
    gate = fence.Fence.prepare(base / 'PUBLIC_FENCE.json', roots=ctx.fence_roots)
    hooks = gate.hooks()
    harness = Harness(seconds=ctx.spec['agent_seconds'], block_seed=p.block_seed(block),
                      emit=lambda kind, **fields: event(base / 'EVENTS.jsonl', kind, **fields)).install()
    out, memory = {}, None
    try:
        for phase in ('phase1', 'phase2'):
            name = p.lane_name(block, phase)
            row = dict(id=name)
            ctx.runtime.guard()
            environment = Environment(ctx.runtime.factory(name, task=ctx.spec['task']), ctx.image)
            lane = ctx.runtime.backend(name)
            event(ctx.schedule, 'phase_start', block=block, phase=phase, epoch=time.time())
            try:
                try:
                    if phase == 'phase1':
                        result = phases.phase1(base / phase, ctx.spec, environment=environment, hooks=hooks,
                                               corpus=gate.path, harness=harness, lane=lane)
                    else:
                        result = phases.phase2(base / phase, ctx.spec, memory, environment=environment, hooks=hooks,
                                               corpus=gate.path, harness=harness, lane=lane)
                except BaseException as exc:
                    lost, ending = lost_request(exc), known_ending(exc)
                    failed = docker_failure(exc)
                    if ctx.stopping(exc) or (lost is None and ending is None and failed is None):
                        raise
                    record = dict(status='interrupted', error=type(exc).__name__, detail=str(exc)[:500],
                                  unknown_request=lost, known=ending, docker=failed)
                    claim(base / (phase + '_INTERRUPTED.json'), dict(utc=utc(), block=block, **record))
                    event(ctx.schedule, 'phase_interrupted', block=block, phase=phase, epoch=time.time())
                    ctx.settle(row, lost=lost)
                    out[phase] = record
                    break
                ctx.settle(row)
            finally:
                ctx.close(row)
            memory = result['memory_dir']
            out[phase] = {k: v for k, v in result.items() if k != 'memory'}
            event(ctx.schedule, 'phase_end', block=block, phase=phase, epoch=time.time())
            out['exams_' + phase] = examine(ctx, block, p.EXAM_KINDS[phase], memory)
    finally:
        harness.uninstall()
    return out


def ours_part(ctx, block, name):
    mode = ours.MODES[name]
    rows = ours.rows(block, name, ctx.spec['task'], p.block_seed(block))
    base = ctx.runtime.root / 'blocks' / f'b{block:02d}' / name
    mine = {}

    def launch(row):
        mine[row['id']] = ctx.pool.submit(attempt, ctx, row)
        return mine[row['id']]
    record = groups.run_group(ctx.runtime, mode, rows, ctx.attempts, launch=launch, write=ctx.write,
                              admit=ctx.admit, stagger=ctx.stagger, tick=ctx.tick)
    states = {rid: future.result() for rid, future in mine.items()}      # every attempt locked and graded
    note = ctx.attempts.boards[rows[0]['group']].get()
    memory = notes.note_memory(note, base / 'exam_memory') if note is not None else None
    return dict(group=rows[0]['group'], seconds=record['seconds'], practice_seconds=record['practice_seconds'],
                source=record['source'], note=None if note is None else note['sha256'], attempts=states,
                exams=examine(ctx, block, mode.short, memory))


def run_block(ctx, block, parts=p.PARTS):
    order = p.order(block, parts)
    root = ctx.runtime.root / 'blocks' / f'b{block:02d}'
    claim(root / 'START.json', dict(utc=utc(), epoch=time.time(), block=block, seed=p.block_seed(block), order=order,
                                    task=ctx.spec['task']))
    event(ctx.schedule, 'block_start', block=block, order=list(order), epoch=time.time())
    record = dict(block=block, order=list(order), parts={})
    for part in order:
        ctx.runtime.guard()
        started = time.time()
        if part == 'none':
            record['parts'][part] = examine(ctx, block, 'none', None)
        elif part == 'original':
            record['parts'][part] = original_part(ctx, block)
        else:
            record['parts'][part] = ours_part(ctx, block, part)
        record['parts'][part]['part_seconds'] = time.time() - started
    record.update(utc=utc(), scores_read=False)
    claim(root / 'BLOCK.json', record)
    event(ctx.schedule, 'block_end', block=block, epoch=time.time())
    return record


def run(ctx, blocks, parts=p.PARTS, *, fits=lambda block: True):
    """Runs the blocks in order. fits(block): whether a block's worst case still fits the run's clock; a block that
    does not is not started."""
    from llm.client import install_transport
    prepare(ctx.spec)
    done, not_started = [], []
    try:
        with ThreadPoolExecutor(max_workers=16) as pool:
            ctx.pool = pool
            for block in blocks:
                ctx.runtime.guard()
                if not fits(block):
                    not_started.append(block)
                    event(ctx.schedule, 'block_not_started', block=block, epoch=time.time(),
                          reason='Its worst case no longer fitted the clock')
                    continue
                done.append(run_block(ctx, block, parts))
    finally:
        install_transport(None)
    return dict(blocks=done, not_started=not_started)

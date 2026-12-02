"""The frozen positions, at most six at once; each is locked before its own native score.

opus-persist1's campaign, with a shared cap for the QEMU tasks and no new position while the VM's real available memory is low. The stop refusal lives in the Luna client (persist.py); this file never sees it.

opus-sparql-note1's rules (a position ended by a stop, the Verifier cap, a known-incomplete reply or a request too large
to send is graded as is; an unknown Luna request ends it unscored, the third stops the run) on opus-hard-screen7's
position loop and lock. Four things came with opus-new-screen1:

- Starts follow the frozen order, a position whose task is at its cap (none here) is passed by the next one, and a position that no longer fits the clock stays unstarted, so the run never cuts itself off mid-position.
- Grading that gives no binary reward ends only its own position, unscored: the grader runs the candidate, and one
  candidate must not end a six-hour run.
- A Docker control failure on a position's own container ends only that position; the third stops the run.
- On a pressure hard stop every running container is removed, so a grader cannot hold the host for up to an hour.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from . import protocol as p
from .archive import preserve
from opus_hard_screen_v7_20261104 import cpa_refusal
from opus_hard_screen_v7_20261104.campaign import lock_position, settle_position
from opus_hard_screen_v7_20261104.positions import ScreenPositions
from opus_git_static_v6_20261103.campaign import close_position
from opus_git_stagger_v1_20261103 import verifier_cap
from rsiagent_return_v3.records import claim, event, sha, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from rsi_share_v33 import tb2
from shared_nrp_v1_49.shutdown import StopRequested

KNOWN = dict(
    position_input_bound='A Luna request stayed above the input bound after trimming; never sent (zero cost)',
    position_cap_truncated='Every Verifier reply in one step was cut off at the output cap (known results)',
    position_incomplete='A Luna reply ended incomplete (usage booked); never decoded or resent')
KINDS = ('completed', 'interrupted_known', 'interrupted_unknown', 'interrupted_docker', 'grade_failed')


def usable(runtime):
    """When this run's own work must end: the runtime refuses new operations from here on."""
    return runtime.deadline-p.FINAL_MARGIN_SECONDS


def chain(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        yield exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__


def stopping(runtime, exc):
    """Whether this failure is the run ending (stop request, pressure, clock), not one position's."""
    return (runtime.stop.is_set() or time.time() >= usable(runtime)
            or any(isinstance(e, StopRequested) for e in chain(exc)))


def docker_failure(exc):
    """The message of a Docker control failure behind an exception, or None (never a stop, budget or model failure)."""
    for e in chain(exc):
        if isinstance(e, InfrastructureFailure) and str(e).startswith('Docker '):
            return str(e)
    return None


def native_grade(runtime, row, positions):
    """The native grader under the task's own limit, shortened only to end before the clock's final margin."""
    root = runtime.root/'positions'/row['id']
    lock = runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json'
    if p.read(lock)['scores_read'] is not False:
        raise RuntimeError('Score before position lock')
    spec = p.task(row['task'])
    left = int(usable(runtime)-time.time())
    if left < 60:
        raise RuntimeError('No time left for grading')
    verifier = dict(spec['metadata']['verifier'], timeout_sec=min(spec['metadata']['verifier']['timeout_sec'], left))
    score = tb2.grade(positions.vms[row['id']], root/'grading', root/'PUBLIC_LOCK.json',
                      dict(spec, metadata=dict(spec['metadata'], verifier=verifier)))
    reward = (score.get('rewards') or {}).get('reward')
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise RuntimeError('Missing original binary reward')
    claim(root/'RESULT.json', dict(row=row, utc=utc(), reward=reward, native_original_candidate=True,
        position_pregrade_lock_sha256=sha(lock), candidate_public_lock_sha256=sha(root/'PUBLIC_LOCK.json')))
    return reward


def pressure_hard(runtime):
    try:
        return p.read(runtime.root/'PRESSURE.json').get('mode') == 'hard'
    except (OSError, ValueError):
        return False


def kill_active(runtime):
    """End running programs and graders so their workers return; each worker still releases its own lease."""
    for factory in list(runtime.factories):
        for vm in list(getattr(factory, 'active', {}).values()):
            factory.docker.call('rm', '-f', vm.name, timeout=180, check=False)


def memory_allows(runtime):
    """A new position needs the VM's real available memory; no reading (a test or the first seconds) does not hold it back."""
    try:
        state = p.read(runtime.root/'PRESSURE.json')
    except (OSError, ValueError):
        return True
    available = state.get('guest_available_mib')
    return available is None or available >= p.START_MIN_AVAILABLE_MIB


def run(runtime, *, images, actor=None, lock=lock_position, grade=native_grade, workers=p.WORKERS,
        stagger=p.STAGGER_SECONDS, rows=None, tick=1.):
    """images: task -> local image id, resolved by the zero-model preflight (never pulled)."""
    actor = actor or ScreenPositions(runtime, {t: p.task(t) for t in p.TASKS}, images, archive=preserve)
    rows = rows if rows is not None else p.remaining()
    schedule = runtime.root/'SCHEDULE.jsonl'
    unknown, docker, tally = [], [], threading.Lock()

    def finish(row, kind):
        """Lock the public record first, then read the native score."""
        if lock(runtime, row, actor).get('scores_read') is not False:
            raise RuntimeError('Candidate audit already read scores')
        runtime.guard()
        try:
            grade(runtime, row, actor)
        except Exception as exc:
            if stopping(runtime, exc):
                raise
            claim(runtime.root/'positions'/row['id']/'GRADE_FAILED.json', dict(utc=utc(), position=row['id'],
                task=row['task'], error=type(exc).__name__, scored=False, siblings_continue=True,
                reason='The native grader gave no binary reward'))
            event(schedule, 'position_grade_failed', position=row['id'], task=row['task'], epoch=time.time())
            return 'grade_failed', row['id']
        event(schedule, 'position_scored', position=row['id'], task=row['task'], epoch=time.time())
        return kind, row['id']

    def one(row):
        try:
            try:
                actor(row)
            except BaseException as exc:
                cut = verifier_cap.cause(exc)
                partial = None if cut is not None else cpa_refusal.incomplete(exc)
                big = cut is None and partial is None and cpa_refusal.too_large(exc)
                lost = None if cut is not None or partial is not None or big else cpa_refusal.lost(exc)
                failed = None if stopping(runtime, exc) else docker_failure(exc)
                if lost is not None:
                    with tally:
                        unknown.append(row['id'])
                        if len(unknown) > p.UNKNOWN_POSITIONS_MAX:
                            raise RuntimeError('A third position ended with an unknown Luna request; the run stops') from exc
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_UNKNOWN.json', dict(utc=utc(),
                        position=row['id'], task=row['task'], request_id=lost, scored=False, siblings_continue=True,
                        replay_prohibited=True, counts_as='unscored (result unknown)',
                        reason='A Luna request forwarded upstream ended without a result (unknown, risk retained)'))
                    event(schedule, 'position_unknown', position=row['id'], task=row['task'], request_id=lost,
                          epoch=time.time())
                    settle_position(runtime, row, lost=lost)
                    return 'interrupted_unknown', row['id']
                if cut is None and partial is None and not big:
                    if failed is None:
                        raise
                    with tally:
                        docker.append(row['id'])
                        if len(docker) > p.DOCKER_POSITIONS_MAX:
                            raise RuntimeError('A third position ended with a Docker failure; the run stops') from exc
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_DOCKER.json', dict(utc=utc(), position=row['id'],
                        task=row['task'], detail=failed[:300], scored=False, siblings_continue=True,
                        counts_as='unscored (its container\'s state is not known)'))
                    event(schedule, 'position_docker_failure', position=row['id'], task=row['task'], epoch=time.time())
                    settle_position(runtime, row)
                    return 'interrupted_docker', row['id']
                kind = ('position_input_bound' if big else 'position_cap_truncated' if cut is not None
                        else 'position_incomplete')
                ids = [] if big else cut.attempts if cut is not None else [partial]
                claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                    task=row['task'], request_ids=ids, scored=True, siblings_continue=True,
                    counts_as='graded as is (user rule 2026-11-04)', reason=KNOWN[kind]))
                event(schedule, kind, position=row['id'], task=row['task'], request_ids=ids, epoch=time.time())
                settle_position(runtime, row)
                return finish(row, 'interrupted_known')
            settle_position(runtime, row)
            return finish(row, 'completed')
        finally:
            close_position(runtime, row)

    def startable(row, running):
        cap = p.TASK_CAPS.get(row['task'])
        if cap is not None and sum(r['task'] == row['task'] for r in running.values()) >= cap:
            return False
        for group, limit in p.GROUP_CAPS.items():
            if row['task'] in group and sum(r['task'] in group for r in running.values()) >= limit:
                return False
        return p.needed_seconds(row['task']) <= usable(runtime)-time.time()

    out = {k: [] for k in KINDS}
    waiting, running, last = list(rows), {}, None
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                while True:
                    runtime.guard()
                    if (waiting and len(running) < workers and memory_allows(runtime)
                            and (last is None or time.monotonic()-last >= stagger)):
                        row = next((r for r in waiting if startable(r, running)), None)
                        if row is not None:
                            waiting.remove(row)
                            event(schedule, 'position_start', position=row['id'], task=row['task'],
                                  index=rows.index(row), epoch=time.time())
                            running[pool.submit(one, row)] = row
                            last = time.monotonic()
                            continue
                    if not running:
                        if not any(p.needed_seconds(r['task']) <= usable(runtime)-time.time() for r in waiting):
                            break
                        time.sleep(min(tick, .2))
                        continue
                    done, _ = wait(running, timeout=tick, return_when=FIRST_COMPLETED)
                    for future in done:
                        kind, position = future.result()    # a failure leaves the rest to end on the stop
                        running.pop(future)
                        out[kind].append(position)
            except BaseException:
                runtime.stop.set()
                if pressure_hard(runtime):
                    kill_active(runtime)
                raise
        order = [r['id'] for r in rows]
        for row in waiting:
            event(schedule, 'position_not_started', position=row['id'], task=row['task'], epoch=time.time(),
                  reason='It no longer fitted the clock')
        result = {k: sorted(v, key=order.index) for k, v in out.items()}
        result['not_started'] = [r['id'] for r in waiting]
        return result
    except BaseException:
        runtime.stop.set()
        raise


def accounted(result, rows=None):
    """Every position ended, scored or not, exactly once; a position left unstarted means it did not."""
    ids = [r['id'] for r in (rows if rows is not None else p.remaining())]
    seen = [x for k in KINDS for x in result.get(k, [])]
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))

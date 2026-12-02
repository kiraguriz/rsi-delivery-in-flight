"""The frozen positions, at most four at once; each is locked before its own native score.

The re-screen's campaign (opus-sparql-note1's rules: a position ended by a stop, the Verifier cap, a known-incomplete reply
or a request too large to send is graded as is; an unknown Luna request ends it unscored, the third stops the run; a Docker
failure on its own container or a grader without a binary reward ends only that position), with three changes:

- The lock checks that each position got exactly its arm's material (nothing for N, the locked note for M, the fixed text
  for E) and only on its first Actor request.
- Grading runs one at a time across the run, and each candidate is graded twice in a row in its container; the first is the
  native score (RESULT.json), the second is only reported (RESULT2.json).
- The gate: when the eight stage-1 scheduler N positions have all reached their own end, the program reads their native
  scores and decides whether the eight stage-2 scheduler pairs start (protocol.gate_decision); GATE.json records it.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

from opus_effort_screen_v1_20261106.campaign import chain, docker_failure, kill_active, KNOWN, KINDS
from opus_hard_screen_v7_20261104 import cpa_refusal
from opus_hard_screen_v7_20261104.campaign import settle_position
from opus_git_static_v6_20261103.campaign import close_position
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_static_value_20261102.lifecycle import unresolved
from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_share_v33 import tb2
from shared_nrp_v1_49.shutdown import StopRequested
from . import protocol as p
from .positions import NotePositions

GRADE_LOCK = threading.Lock()


def usable(runtime):
    return runtime.deadline-p.FINAL_MARGIN_SECONDS


def stopping(runtime, exc):
    return (runtime.stop.is_set() or time.time() >= usable(runtime)
            or any(isinstance(e, StopRequested) for e in chain(exc)))


def lock_position(runtime, row, positions):
    root = runtime.root/'positions'/row['id']
    public = p.read(root/'PUBLIC_LOCK.json')
    if public.get('scores_read') is not False:
        raise RuntimeError('Public lock must precede native score')
    material = positions.materials.get((row['task'], row['arm']))
    wanted = [material['sha256']] if material else []
    entries = [json.loads(x) for x in (root/'DELIVERY.jsonl').read_text().splitlines()]
    if (not entries or any(x['visible_note_hashes'] != wanted for x in entries)
            or (wanted and entries[0].get('first_injection') is not True)):
        raise RuntimeError('Arm material not delivered consistently')
    for name, h in public['public_artifacts'].items():
        if sha(root/'actor'/name) != h:
            raise RuntimeError('Public file changed before score')
    decisions = root/'DECISIONS.jsonl'
    value = dict(utc=utc(), scores_read=False, position=row['id'], task=row['task'], arm=row['arm'], pair=row['pair'],
        public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_sha256=sha(root/'DELIVERY.jsonl'),
        decisions_sha256=sha(decisions) if decisions.exists() else None, material_hashes=wanted,
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'), unresolved=unresolved(runtime))
    claim(runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json', value)
    return value


def one_grade(runtime, row, positions, folder):
    root = runtime.root/'positions'/row['id']
    spec = p.task(row['task'])
    left = int(usable(runtime)-time.time())
    if left < 60:
        raise RuntimeError('No time left for grading')
    verifier = dict(spec['metadata']['verifier'], timeout_sec=min(spec['metadata']['verifier']['timeout_sec'], left))
    score = tb2.grade(positions.vms[row['id']], root/folder, root/'PUBLIC_LOCK.json',
                      dict(spec, metadata=dict(spec['metadata'], verifier=verifier)))
    reward = (score.get('rewards') or {}).get('reward')
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise RuntimeError('Missing original binary reward')
    return reward


def native_grade(runtime, row, positions):
    """Under the run's one grading lock: the native score, then a second grading of the same candidate (reported only)."""
    root = runtime.root/'positions'/row['id']
    lock = runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json'
    if p.read(lock)['scores_read'] is not False:
        raise RuntimeError('Score before position lock')
    with GRADE_LOCK:
        waited = time.time()
        reward = one_grade(runtime, row, positions, 'grading')
        claim(root/'RESULT.json', dict(row=row, utc=utc(), reward=reward, native_original_candidate=True,
            position_pregrade_lock_sha256=sha(lock), candidate_public_lock_sha256=sha(root/'PUBLIC_LOCK.json')))
        try:
            # A stale reward file or test folder from the first grading must not answer for the second.
            positions.vms[row['id']].run_script('bash', 'rm -rf /logs/verifier /tests', timeout=60)
            second = one_grade(runtime, row, positions, 'grading2')
            claim(root/'RESULT2.json', dict(utc=utc(), reward=second, same_container_after_first=True, reported_only=True))
        except Exception as exc:
            if stopping(runtime, exc):
                raise
            claim(root/'GRADE2_FAILED.json', dict(utc=utc(), error=type(exc).__name__, detail=str(exc)[:300],
                                                  reported_only=True))
        event(runtime.root/'SCHEDULE.jsonl', 'graded', position=row['id'], seconds=round(time.time()-waited, 1),
              epoch=time.time())
    return reward


def pressure_hard(runtime):
    try:
        return p.read(runtime.root/'PRESSURE.json').get('mode') == 'hard'
    except (OSError, ValueError):
        return False


def memory_allows(runtime):
    try:
        state = p.read(runtime.root/'PRESSURE.json')
    except (OSError, ValueError):
        return True
    available = state.get('guest_available_mib')
    return available is None or available >= p.START_MIN_AVAILABLE_MIB


def gate_now(runtime):
    """The gate's inputs once all eight stage-1 scheduler N positions reached their own end (this attempt and earlier
    ones), else None. Reads only those eight native scores."""
    found = p.instances(p.attempts_before()+[runtime.root])
    rewards = []
    for row in p.stage1():
        if row['task'] != p.SCHED or row['arm'] != 'N':
            continue
        final = p.final_folder(found.get(row['base'], []))
        if final is None:
            return None
        rewards.append(p.read(final/'RESULT.json')['reward'] if (final/'RESULT.json').exists() else None)
    return p.gate_decision(rewards)


def materials_from(runtime):
    out = {}
    for name in p.TASKS:
        out[(name, 'M')] = p.read(runtime.root/'notes'/p.SHORT[name]/'NOTE.json')
    out[(p.SCHED, 'E')] = p.read(runtime.root/'notes'/'E.json')
    return out


def run(runtime, *, images, actor=None, lock=lock_position, grade=native_grade, workers=p.WORKERS,
        stagger=p.STAGGER_SECONDS, rows=None, tick=1., gate=gate_now):
    actor = actor or NotePositions(runtime, {t: p.task(t) for t in p.TASKS}, images, materials_from(runtime))
    earlier = p.earlier_gate()
    rows = list(rows if rows is not None else p.remaining(earlier))
    decided = earlier
    schedule = runtime.root/'SCHEDULE.jsonl'
    unknown, docker, tally = [], [], threading.Lock()

    def finish(row, kind):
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
                    event(schedule, 'position_unknown', position=row['id'], task=row['task'], request_id=lost, epoch=time.time())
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
                kind = 'position_input_bound' if big else 'position_cap_truncated' if cut is not None else 'position_incomplete'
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

    def startable(row):
        return p.needed_seconds(row['task']) <= usable(runtime)-time.time()

    out = {k: [] for k in KINDS}
    waiting, running, last = list(rows), {}, None
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                while True:
                    runtime.guard()
                    if decided is None:
                        decided = gate(runtime)
                        if decided is not None:
                            claim(runtime.root/'GATE.json', dict(utc=utc(), **decided, stage2_rows=[]
                                if decided['decision'] != 'continue' else [r['id'] for r in p.stage2()]))
                            event(schedule, 'gate', decision=decided['decision'], epoch=time.time())
                            if decided['decision'] == 'continue':
                                more = [r for r in p.remaining(decided) if r['stage'] == 2 and r['id'] not in
                                        {x['id'] for x in rows}]
                                rows += more; waiting += more
                    if (waiting and len(running) < workers and memory_allows(runtime)
                            and (last is None or time.monotonic()-last >= stagger)):
                        row = next((r for r in waiting if startable(r)), None)
                        if row is not None:
                            waiting.remove(row)
                            event(schedule, 'position_start', position=row['id'], task=row['task'], arm=row['arm'],
                                  index=rows.index(row), epoch=time.time())
                            running[pool.submit(one, row)] = row
                            last = time.monotonic()
                            continue
                    if not running:
                        if not waiting or not any(startable(r) for r in waiting):
                            if decided is None and gate(runtime) is not None:
                                continue
                            break
                        time.sleep(min(tick, .2))
                        continue
                    done, _ = wait(running, timeout=tick, return_when=FIRST_COMPLETED)
                    for future in done:
                        kind, position = future.result()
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
        result['rows'] = order
        result['gate'] = decided
        return result
    except BaseException:
        runtime.stop.set()
        raise


def accounted(result, rows=None):
    """Every position this attempt planned (stage 2 included once the gate said continue) ended exactly once."""
    ids = result.get('rows') if rows is None else [r['id'] for r in rows]
    if ids is None:
        return False
    seen = [x for k in KINDS for x in result.get(k, [])]
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))

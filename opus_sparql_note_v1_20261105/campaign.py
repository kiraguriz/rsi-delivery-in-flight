"""Thirty-two frozen positions (sixteen N/M pairs), at most four at once; each is locked before its own native score.

opus-sched-note2's schedule and rules (opus-hard-screen7's start gate, lock before score, note checks in the lock),
with one change from the user's rule of 2026-11-04 (the native score decides, and a position that ends without a
Verifier verdict is still graded): the three ways a position ends early with known results are now graded as is, like
a stop. They are: every Verifier reply in a step cut off at the cap, a known-incomplete Luna reply, and a request too
large to send even after trimming. A position whose Luna request stays unknown still ends unscored (never resent; the
third such position stops the run). Any other failure stops the run.
"""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import protocol as p
from .positions import NotePositions
from opus_hard_screen_v7_20261104 import cpa_refusal
from opus_git_static_v6_20261103.campaign import StartGate, close_position
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_static_value_20261102.lifecycle import unresolved
from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_share_v33 import tb2


def unresolved_with_positions(runtime):
    """This run's unsettled requests, each with the position its receipt names (None while pending)."""
    rows = []
    for provider, path in runtime.combined.paths.items():
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
            for rid, state, receipt in db.execute(
                    "SELECT id,state,receipt FROM calls WHERE run_id=? AND state IN ('pending','unknown','known_missing_usage')",
                    (runtime.run_id,)):
                try:
                    position = json.loads(receipt or '{}').get('position')
                except ValueError:
                    position = None
                rows.append(dict(provider=provider, id=rid, state=state, position=position))
    return rows


def settle_position(runtime, row, *, lost=None, budget=120):
    """opus-hard-screen7's settle: a Luna unknown is held only by the position it was sent for."""
    backend = getattr(runtime, 'position_backends', {}).get(row['id'])
    if backend is not None and not backend.drain(budget=max(0, min(budget, runtime.deadline-time.time()))):
        raise RuntimeError('Position requests did not settle; no grading')
    rows = unresolved_with_positions(runtime)
    held = [r for r in rows if r['state'] != 'pending' and not (
        r['provider'] == 'luna' and r['state'] == 'unknown' and r['position'] is not None
        and (r['position'] != row['id'] or r['id'] == lost))]
    event(runtime.root/'LIFECYCLE.jsonl', 'position_return_check', position=row['id'], lost=lost, unresolved=rows,
          sibling_pending_allowed=not held)
    if held:
        raise RuntimeError('Unknown or missing usage retained; no replay')


def lock_position(runtime, row, positions):
    root = runtime.root/'positions'/row['id']
    public = p.read(root/'PUBLIC_LOCK.json')
    if public.get('scores_read') is not False:
        raise RuntimeError('Public lock must precede native score')
    note = p.read(runtime.root/'NOTE.json')['sha256']
    wanted = [note] if row['arm'] == 'M' else []
    entries = [json.loads(x) for x in (root/'DELIVERY.jsonl').read_text().splitlines()]
    if (not entries or any(x['visible_note_hashes'] != wanted for x in entries)
            or (row['arm'] == 'M' and entries[0].get('first_injection') is not True)):
        raise RuntimeError('Note assignment not delivered consistently')
    for name, h in public['public_artifacts'].items():
        if sha(root/'actor'/name) != h:
            raise RuntimeError('Public file changed before score')
    decisions = root/'DECISIONS.jsonl'
    value = dict(utc=utc(), scores_read=False, position=row['id'], arm=row['arm'], pair=row['pair'],
        public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_sha256=sha(root/'DELIVERY.jsonl'),
        decisions_sha256=sha(decisions) if decisions.exists() else None, note_hashes=wanted,
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'), unresolved=unresolved(runtime),
        semantic_adoption_not_inferred=True)
    claim(runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json', value)
    return value


def native_grade(runtime, row, positions):
    root = runtime.root/'positions'/row['id']
    lock = runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json'
    if p.read(lock)['scores_read'] is not False:
        raise RuntimeError('Score before position lock')
    score = tb2.grade(positions.vms[row['id']], root/'grading', root/'PUBLIC_LOCK.json', p.task(row['task']))
    reward = (score.get('rewards') or {}).get('reward')
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise RuntimeError('Missing original binary reward')
    claim(root/'RESULT.json', dict(row=row, utc=utc(), reward=reward, native_original_candidate=True,
        position_pregrade_lock_sha256=sha(lock), candidate_public_lock_sha256=sha(root/'PUBLIC_LOCK.json')))
    return reward


KNOWN = dict(
    position_input_bound='A Luna request stayed above the input bound after trimming; never sent (zero cost)',
    position_cap_truncated='Every Verifier reply in one step was cut off at the output cap (known results)',
    position_incomplete='A Luna reply ended incomplete (usage booked); never decoded or resent')


def run(runtime, *, images, material=None, actor=None, lock=lock_position, grade=native_grade, workers=p.WORKERS,
        stagger=p.STAGGER_SECONDS, rows=None):
    """images: task -> local image id, resolved by the zero-model preflight (never pulled); material: the locked note."""
    actor = actor or NotePositions(runtime, {p.TASK: p.task()}, images, material)
    rows = rows or p.positions()
    gate = StartGate(len(rows), stagger)
    schedule = runtime.root/'SCHEDULE.jsonl'
    unknown, tally = [], threading.Lock()

    def finish(row):
        """Lock the public record first, then read the native score."""
        if lock(runtime, row, actor).get('scores_read') is not False:
            raise RuntimeError('Candidate audit already read scores')
        runtime.guard()
        grade(runtime, row, actor)
        event(schedule, 'position_scored', position=row['id'], epoch=time.time())

    def one(index, row):
        gate.wait(index, runtime.guard)
        event(schedule, 'position_start', position=row['id'], arm=row['arm'], pair=row['pair'], index=index,
              epoch=time.time())
        try:
            try:
                actor(row)
            except BaseException as exc:
                cut = verifier_cap.cause(exc)
                partial = None if cut is not None else cpa_refusal.incomplete(exc)
                big = cut is None and partial is None and cpa_refusal.too_large(exc)
                lost = None if cut is not None or partial is not None or big else cpa_refusal.lost(exc)
                if cut is None and partial is None and not big and lost is None:
                    raise
                if lost is not None:
                    with tally:
                        unknown.append(row['id'])
                        if len(unknown) > p.UNKNOWN_POSITIONS_MAX:
                            raise RuntimeError('A third position ended with an unknown Luna request; the run stops') from exc
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_UNKNOWN.json', dict(utc=utc(),
                        position=row['id'], arm=row['arm'], pair=row['pair'], request_id=lost, scored=False,
                        siblings_continue=True, replay_prohibited=True, counts_as='pair left out (result unknown)',
                        reason='A Luna request forwarded upstream ended without a result (unknown, risk retained)'))
                    event(schedule, 'position_unknown', position=row['id'], request_id=lost, epoch=time.time())
                    settle_position(runtime, row, lost=lost)
                    return 'interrupted_unknown', row['id']
                kind = ('position_input_bound' if big else 'position_cap_truncated' if cut is not None
                        else 'position_incomplete')
                ids = [] if big else cut.attempts if cut is not None else [partial]
                claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                    arm=row['arm'], pair=row['pair'], request_ids=ids, scored=True, siblings_continue=True,
                    counts_as='graded as is (user rule 2026-11-04)', reason=KNOWN[kind]))
                event(schedule, kind, position=row['id'], request_ids=ids, epoch=time.time())
                settle_position(runtime, row)
                finish(row)
                return 'interrupted_known', row['id']
            settle_position(runtime, row)
            finish(row)
            return 'completed', row['id']
        finally:
            close_position(runtime, row)

    out = dict(completed=[], interrupted_known=[], interrupted_unknown=[])
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(one, i, row) for i, row in enumerate(rows)]
            try:
                for future in as_completed(futures):
                    kind, position = future.result()
                    out[kind].append(position)
            except BaseException:
                runtime.stop.set()
                for future in futures:
                    future.cancel()
                raise
        order = [r['id'] for r in rows]
        return {k: sorted(v, key=order.index) for k, v in out.items()}
    except BaseException:
        runtime.stop.set()
        raise


def accounted(result, rows=None):
    """Every position ended scored (finished, or interrupted with known results and graded as is) or with one unknown
    Luna request, exactly once."""
    ids = [r['id'] for r in rows or p.positions()]
    seen = result['completed']+result['interrupted_known']+result.get('interrupted_unknown', [])
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))

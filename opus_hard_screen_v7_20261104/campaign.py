"""Sixteen frozen positions, at most four at once; each is locked before its own native score.

opus-git-static7's schedule: the start gate (frozen order, spacing), lock before score, a position whose Verifier
replies were all cut off at the output cap ends unscored with known results while the others continue, and any
other failure stops the run. Here every position grades against its own task, and the lock checks that no note
reached any Actor. A Luna request that stays unknown ends only the position it was sent for (unscored, its risk
retained, never resent); the third such position stops the run. A known-incomplete Luna reply ends only its own
position too (unscored, usage booked, never resent), and so does a request too large to send even after trimming.
"""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import protocol as p, cpa_refusal
from .positions import ScreenPositions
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
    """opus-git-static6's settle, except that a Luna unknown is held only by the position it was sent for.

    That position ends with it (lost); any other position settles past it, since the position it belongs to ends
    on its own (interrupted, or the run stops). Every other unsettled state still stops the run.
    """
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
    entries = [json.loads(x) for x in (root/'DELIVERY.jsonl').read_text().splitlines()]
    if not entries or any(x['visible_note_hashes'] for x in entries):
        raise RuntimeError('A screened Actor received a note')
    for name, h in public['public_artifacts'].items():
        if sha(root/'actor'/name) != h:
            raise RuntimeError('Public file changed before score')
    decisions = root/'DECISIONS.jsonl'
    value = dict(utc=utc(), scores_read=False, position=row['id'], task=row['task'],
        public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_sha256=sha(root/'DELIVERY.jsonl'),
        decisions_sha256=sha(decisions) if decisions.exists() else None,
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'), unresolved=unresolved(runtime))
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


def run(runtime, *, images, actor=None, lock=lock_position, grade=native_grade, workers=p.WORKERS,
        stagger=p.STAGGER_SECONDS, rows=None):
    """images: task -> local image id, resolved by the zero-model preflight (never pulled)."""
    actor = actor or ScreenPositions(runtime, {t: p.task(t) for t in p.TASKS}, images)
    rows = rows or p.positions()
    gate = StartGate(len(rows), stagger)
    schedule = runtime.root/'SCHEDULE.jsonl'
    unknown, tally = [], threading.Lock()

    def one(index, row):
        gate.wait(index, runtime.guard)
        event(schedule, 'position_start', position=row['id'], task=row['task'], index=index, epoch=time.time())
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
                if big:
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                        task=row['task'], request_ids=[], scored=False, siblings_continue=True,
                        reason='A Luna request stayed above the input bound after trimming; never sent (zero cost)'))
                    event(schedule, 'position_input_bound', position=row['id'], task=row['task'], epoch=time.time())
                    settle_position(runtime, row)
                    return 'interrupted_known', row['id']
                if cut is not None:
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                        task=row['task'], request_ids=cut.attempts, scored=False, siblings_continue=True,
                        reason='Every Verifier reply in one step was cut off at the output cap (known results)'))
                    event(schedule, 'position_cap_truncated', position=row['id'], task=row['task'], epoch=time.time())
                    settle_position(runtime, row)
                    return 'interrupted_known', row['id']
                if partial is not None:
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                        task=row['task'], request_ids=[partial], scored=False, siblings_continue=True,
                        reason='A Luna reply ended incomplete (usage booked); never decoded, graded or resent'))
                    event(schedule, 'position_incomplete', position=row['id'], task=row['task'], request_id=partial,
                          epoch=time.time())
                    settle_position(runtime, row)
                    return 'interrupted_known', row['id']
                with tally:
                    unknown.append(row['id'])
                    if len(unknown) > p.UNKNOWN_POSITIONS_MAX:
                        raise RuntimeError('A third position ended with an unknown Luna request; the run stops') from exc
                claim(runtime.root/'positions'/row['id']/'INTERRUPTED_UNKNOWN.json', dict(utc=utc(), position=row['id'],
                    task=row['task'], request_id=lost, scored=False, siblings_continue=True, replay_prohibited=True,
                    reason='A Luna request forwarded upstream ended without a result (unknown, risk retained)'))
                event(schedule, 'position_unknown', position=row['id'], task=row['task'], request_id=lost,
                      epoch=time.time())
                settle_position(runtime, row, lost=lost)
                return 'interrupted_unknown', row['id']
            settle_position(runtime, row)
            if lock(runtime, row, actor).get('scores_read') is not False:
                raise RuntimeError('Candidate audit already read scores')
            runtime.guard()
            grade(runtime, row, actor)
            event(schedule, 'position_scored', position=row['id'], task=row['task'], epoch=time.time())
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
    """Every position ended scored or interrupted (cap truncation or one unknown Luna request), exactly once."""
    ids = [r['id'] for r in rows or p.positions()]
    seen = result['completed']+result['interrupted_known']+result.get('interrupted_unknown', [])
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))

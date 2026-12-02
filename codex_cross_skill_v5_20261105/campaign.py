"""Frozen positions of either stage, at most two at once; each is locked before its native score.

Same scheduling as opus-git-static6 (frozen order, starts at least STAGGER_SECONDS apart, a position
is scored only after its own requests settle). The pre-score lock also fixes skill use read from
public programs and the first-submission moment, so both are decided before any score is seen.

Native scores decide success (user, 2026-11-04). Three endings stop only their own position and its candidate is
scored as it is, like a position that reaches its time limit: a verifier request cut off at the output cap three
times (known tokens), a known-incomplete Luna reply (usage booked) and a Luna request too large to send (never sent,
no ledger row). A Luna request that stays unknown also ends only its position, which stays unscored (risk retained;
its pair leaves the comparison); the third such position stops the run, and so does any other failure. Nothing is
resent. A scored position gets one native score: its final candidate on the live container, with its QEMU still running.
"""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import protocol as p, skill, verifier_cap, transport
from .position import Positions
from opus_git_static_v6_20261103.campaign import StartGate, close_position
from opus_static_value_20261102.lifecycle import unresolved
from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_share_v33 import tb2


def materials():
    peer = p.read(p.SKILL_MATERIAL)
    if skill.digest(skill.validate_files(peer['files'])) != peer['skill_sha256'] or peer.get('selftest_passed') is not True:
        raise RuntimeError('Peer skill missing, changed or not self-tested')
    return peer


def expected_hashes(arm, peer):
    if arm == 'S' and not peer:
        raise RuntimeError('S requires the peer skill')
    return [peer['skill_sha256']] if arm == 'S' else []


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

    That position ends with it (lost); any other position settles past it, since the position it belongs to
    ends on its own (interrupted, or the run stops). Every other unsettled state still stops the run.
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


def unscored_skill_use(runtime, row):
    """Skill use of a position that ends unscored, read from its public programs (no score exists for it)."""
    root = runtime.root/'positions'/row['id']
    if not (root/'PUBLIC_LOCK.json').exists():
        return None
    use = skill.adoption(root)
    claim(root/'SKILL_USE.json', dict(utc=utc(), scores_read=False, scored=False, arm=row['arm'], **use))
    return use


def first_submission_record(root, public):
    """The locked first-submission moment: absent when the position never submitted."""
    first = root/'FIRST_SUBMISSION.json'
    moment = public.get('first_submission')
    if moment is None:
        if first.exists() or public.get('first_submission_sha256') is not None:
            raise RuntimeError('First-submission record without its moment')
        return None
    if not first.exists() or public.get('first_submission_sha256') != sha(first):
        raise RuntimeError('First submission recorded without its file')
    info = p.read(first)
    if info['epoch'] != moment['epoch']:
        raise RuntimeError('First-submission record does not match its moment')
    return info


def lock_position(runtime, row, positions):
    peer = getattr(positions, 'peer', None)
    root = runtime.root/'positions'/row['id']
    public = p.read(root/'PUBLIC_LOCK.json')
    if public.get('scores_read') is not False:
        raise RuntimeError('Public lock must precede native score')
    entries = [x for x in (json.loads(y) for y in (root/'DELIVERY.jsonl').read_text().splitlines())
               if x.get('kind') == 'request_input']
    wanted = expected_hashes(row['arm'], peer)
    if not entries or any(x['visible_note_hashes'] != wanted for x in entries):
        raise RuntimeError('Static assignment not delivered consistently')
    if (root/'SKILL_INSTALL.json').exists() != (row['arm'] == 'S'):
        raise RuntimeError('Skill files installed outside S or missing in S')
    for name, h in public['public_artifacts'].items():
        if sha(root/'actor'/name) != h:
            raise RuntimeError('Public file changed before score')
    first = first_submission_record(root, public)
    use = skill.adoption(root)
    claim(root/'SKILL_USE.json', dict(utc=utc(), scores_read=False, arm=row['arm'], **use))
    value = dict(utc=utc(), scores_read=False, position=row['id'], arm=row['arm'],
        public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_sha256=sha(root/'DELIVERY.jsonl'),
        decisions_sha256=sha(root/'DECISIONS.jsonl') if (root/'DECISIONS.jsonl').exists() else None,
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'),
        first_submission_sha256=sha(root/'FIRST_SUBMISSION.json') if first else None,
        first_submission_epoch=first['epoch'] if first else None,
        skill_hashes=wanted, skill_use_sha256=sha(root/'SKILL_USE.json'),
        skill_ran=use['ran'], semantic_adoption_not_inferred=True, unresolved=unresolved(runtime))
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


def run(runtime, *, actor=None, lock=lock_position, grade=native_grade, workers=p.WORKERS,
        stagger=p.STAGGER_SECONDS, rows=None):
    rows = rows or p.remaining_positions()
    if actor is None:
        peer = materials() if any(r['arm'] == 'S' for r in rows) else None
        names = {r['task'] for r in rows}
        actor = Positions(runtime, {n: p.task(n) for n in names}, {n: p.IMAGES[n] for n in names}, peer=peer)
    gate = StartGate(len(rows), stagger)
    schedule = runtime.root/'SCHEDULE.jsonl'
    unknown, tally = [], threading.Lock()

    def scored(row):
        if lock(runtime, row, actor).get('scores_read') is not False:
            raise RuntimeError('Candidate audit already read scores')
        runtime.guard()
        grade(runtime, row, actor)

    def one(index, row):
        gate.wait(index, runtime.guard)
        event(schedule, 'position_start', position=row['id'], index=index, epoch=time.time())
        root = runtime.root/'positions'/row['id']
        try:
            try:
                actor(row)
            except BaseException as exc:
                cut = verifier_cap.cause(exc)
                partial = None if cut is not None else transport.incomplete(exc)
                big = cut is None and partial is None and transport.too_large(exc)
                lost = None if cut is not None or partial is not None or big else transport.lost(exc)
                if cut is None and partial is None and not big and lost is None:
                    raise
                if cut is not None or partial is not None or big:
                    settle_position(runtime, row)
                    if cut is not None:
                        cause, ids = 'verifier_cap', cut.attempts
                        reason = 'Every attempt of one verifier request ended at the output cap (known truncations)'
                    elif partial is not None:
                        cause, ids = 'luna_incomplete', [partial]
                        reason = 'A Luna reply ended incomplete (usage booked); never decoded or resent'
                    else:
                        cause, ids = 'luna_input_bound', []
                        reason = 'A Luna request exceeded the client\'s local input bound; never sent (no ledger row, zero cost)'
                    claim(root/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'], arm=row['arm'],
                        cause=cause, reason=reason, request_id=ids[0] if ids else None, request_ids=ids,
                        scored_as_is=True, siblings_continue=True))
                    event(schedule, 'position_interrupted_known', position=row['id'], cause=cause, epoch=time.time())
                    scored(row)
                    event(schedule, 'position_scored', position=row['id'], as_is=True, epoch=time.time())
                    return 'interrupted_known', row['id']
                with tally:
                    unknown.append(row['id'])
                    if len(unknown) > p.UNKNOWN_POSITIONS_MAX:
                        raise RuntimeError('A third position ended with an unknown Luna request; the run stops') from exc
                settle_position(runtime, row, lost=lost)
                claim(root/'INTERRUPTED_UNKNOWN.json', dict(utc=utc(), position=row['id'], arm=row['arm'],
                    request_id=lost, scored=False, siblings_continue=True, replay_prohibited=True,
                    reason='A Luna request ended without a result (unknown, risk retained); its pair leaves the comparison'))
                unscored_skill_use(runtime, row)
                event(schedule, 'position_interrupted_unknown', position=row['id'], request_id=lost, epoch=time.time())
                return 'interrupted_unknown', row['id']
            settle_position(runtime, row)
            scored(row)
            event(schedule, 'position_scored', position=row['id'], epoch=time.time())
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
    """Every position ended exactly once: scored (normally, or as it is after a cap truncation, an incomplete or a
    too-large request), or unscored after an unknown reply."""
    if not isinstance(result, dict):
        return False
    ids = [r['id'] for r in rows or p.remaining_positions()]
    seen = result.get('completed', [])+result.get('interrupted_known', [])+result.get('interrupted_unknown', [])
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))

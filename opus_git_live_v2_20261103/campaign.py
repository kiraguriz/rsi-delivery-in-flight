"""Source and three receivers start together; each receiver is locked before its own score.

The source is never scored. Its writer runs in the background and its final note is
written when it ends; receivers still running then get it. Receivers are settled, their
delivery and public files locked, then natively graded while their services stay up.
"""
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import protocol as p
from .mechanism import LivePositions
from opus_git_static_v6_20261103.campaign import StartGate, settle_position, close_position
from rsiagent_return_v3.records import claim, event, sha, utc
from opus_static_value_20261102.lifecycle import unresolved
from rsi_share_v33 import tb2


def lock_position(runtime, row, positions):
    root = runtime.root/'positions'/row['id']
    public = p.read(root/'PUBLIC_LOCK.json')
    if public.get('scores_read') is not False:
        raise RuntimeError('Public lock must precede native score')
    for name, h in public['public_artifacts'].items():
        if sha(root/'actor'/name) != h:
            raise RuntimeError('Public file changed before score')
    delivery = p.read(root/'PUBLIC_DELIVERY_LOCK.json')
    if row['arm'] != 'L' and delivery['note_ids_received']:
        raise RuntimeError('Only live receivers may receive notes')
    value = dict(utc=utc(), scores_read=False, position=row['id'], arm=row['arm'],
        public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_lock_sha256=sha(root/'PUBLIC_DELIVERY_LOCK.json'),
        delivery_sha256=sha(root/'DELIVERY.jsonl'), note_ids_received=delivery['note_ids_received'],
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'),
        semantic_adoption_not_inferred=True, unresolved=unresolved(runtime))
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
    actor = actor or LivePositions(runtime)
    rows = rows or p.positions()
    gate = StartGate(len(rows), stagger)
    completed = []

    def one(index, row):
        gate.wait(index, runtime.guard)
        event(runtime.root/'SCHEDULE.jsonl', 'position_start', position=row['id'], index=index, epoch=time.time())
        try:
            actor(row)
            settle_position(runtime, row)
            if row['arm'] == 'source':
                event(runtime.root/'SCHEDULE.jsonl', 'source_ended', position=row['id'], epoch=time.time())
                return row['id']
            if lock(runtime, row, actor).get('scores_read') is not False:
                raise RuntimeError('Candidate audit already read scores')
            runtime.guard()
            grade(runtime, row, actor)
            event(runtime.root/'SCHEDULE.jsonl', 'position_scored', position=row['id'], epoch=time.time())
            return row['id']
        finally:
            close_position(runtime, row)

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(one, i, row): row for i, row in enumerate(rows)}
            try:
                for future in as_completed(futures):
                    completed.append(future.result())
            except BaseException:
                runtime.stop.set()
                for future in futures:
                    future.cancel()
                raise
        order = [r['id'] for r in rows]
        return sorted(completed, key=order.index)
    except BaseException:
        runtime.stop.set()
        raise

"""Three blocks, one at a time. In each, the source starts first and its receivers 240, 260 and 280 s later.

A receiver's delivery and public files are locked before its own native score; the source is
never scored. A position whose Verifier replies were all cut off at the output cap ends unscored
with known results and stays in the denominator; its siblings continue. Any other failure stops
the run, as before.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import protocol as p, verifier_cap
from opus_git_static_v6_20261103.campaign import settle_position, close_position
from opus_static_value_20261102.lifecycle import unresolved
from rsiagent_return_v3.records import claim, event, sha, utc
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
    carried = [e for e in map(json.loads, (root/'DELIVERY.jsonl').read_text().splitlines())
               if e['kind'] == 'actor_request' and e['note_ids']]
    if row['arm'] == 'N' and delivery['note_ids_received']:
        raise RuntimeError('N may not receive notes')
    if row['arm'] == 'O' and any(not e['source_ended'] for e in carried):
        raise RuntimeError('O received a note before its source ended')
    value = dict(utc=utc(), scores_read=False, position=row['id'], arm=row['arm'], block=row['block'],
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


def run_block(runtime, block, actor, *, lock=lock_position, grade=native_grade, clock=time.monotonic, sleep=time.sleep):
    schedule = runtime.root/'SCHEDULE.jsonl'
    origin, began = {}, threading.Event()

    def wait(row):
        if row['start_after'] == 0:
            return
        while not began.wait(.2):
            runtime.guard()
        while True:
            runtime.guard()
            left = origin['t']+row['start_after']-clock()
            if left <= 0:
                return
            sleep(min(left, .5))

    def one(row):
        wait(row)
        if row['start_after'] == 0:
            origin['t'] = clock(); began.set()
        event(schedule, 'position_start', position=row['id'], block=block['id'], slot=row['slot'],
              after_source=round(clock()-origin['t'], 3), epoch=time.time())
        try:
            try:
                actor(row)
            except BaseException as exc:
                cut = verifier_cap.cause(exc)
                if cut is None:
                    raise
                claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                    arm=row['arm'], block=block['id'], request_ids=cut.attempts, scored=False, siblings_continue=True,
                    reason='Every Verifier reply in one step was cut off at the output cap (known results)'))
                event(schedule, 'position_cap_truncated', position=row['id'], block=block['id'], epoch=time.time())
                settle_position(runtime, row)
                return 'interrupted_known', row['id']
            settle_position(runtime, row)
            if row['arm'] == 'source':
                event(schedule, 'source_ended', position=row['id'], block=block['id'], epoch=time.time())
                return 'completed', row['id']
            if lock(runtime, row, actor).get('scores_read') is not False:
                raise RuntimeError('Candidate audit already read scores')
            runtime.guard()
            grade(runtime, row, actor)
            event(schedule, 'position_scored', position=row['id'], block=block['id'], epoch=time.time())
            return 'completed', row['id']
        finally:
            close_position(runtime, row)

    out = dict(completed=[], interrupted_known=[])
    with ThreadPoolExecutor(max_workers=p.WORKERS) as pool:
        futures = [pool.submit(one, row) for row in block['rows']]
        try:
            for future in as_completed(futures):
                kind, position = future.result()
                out[kind].append(position)
        except BaseException:
            runtime.stop.set()
            for future in futures:
                future.cancel()
            raise
    order = [r['id'] for r in block['rows']]
    return {k: sorted(v, key=order.index) for k, v in out.items()}


def run(runtime, *, positions, lock=lock_position, grade=native_grade, blocks=None,
        clock=time.monotonic, sleep=time.sleep):
    """positions(block) returns that block's BlockPositions; blocks run strictly one after another."""
    result = dict(completed=[], interrupted_known=[])
    try:
        for block in blocks or p.blocks():
            runtime.guard()
            event(runtime.root/'SCHEDULE.jsonl', 'block_start', block=block['id'], epoch=time.time())
            done = run_block(runtime, block, positions(block), lock=lock, grade=grade, clock=clock, sleep=sleep)
            for key in result:
                result[key] += done[key]
            event(runtime.root/'SCHEDULE.jsonl', 'block_end', block=block['id'], epoch=time.time(), **done)
        return result
    except BaseException:
        runtime.stop.set()
        raise


def accounted(result, rows=None):
    """Every position ended scored (receivers), ended (sources) or interrupted with known results."""
    ids = [r['id'] for r in rows or p.positions()]
    seen = result['completed']+result['interrupted_known']
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))

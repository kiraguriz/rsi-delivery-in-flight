"""Six frozen positions, at most four at once; each is locked before its own native score.

Starts follow the frozen order and are at least STAGGER_SECONDS apart, which spreads the
dependency installs that triggered the 11/03 host guard. A position is scored only after
its own requests settle; sibling requests may still be pending, unknowns stop the run.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import protocol as p
from opus_static_value_20261102.position import Positions
from opus_static_value_20261102.lifecycle import position_finished, unresolved
from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_share_v33 import tb2


def lock_position(runtime, row, positions):
    material = p.read(p.HERE/'MATERIAL.json')
    root = runtime.root/'positions'/row['id']
    public = p.read(root/'PUBLIC_LOCK.json')
    if public.get('scores_read') is not False:
        raise RuntimeError('Public lock must precede native score')
    entries = [json.loads(x) for x in (root/'DELIVERY.jsonl').read_text().splitlines()]
    wanted = [material['sha256']] if row['arm'] == 'M' else []
    if not entries or any(x['visible_note_hashes'] != wanted for x in entries):
        raise RuntimeError('Static assignment not delivered consistently')
    for name, h in public['public_artifacts'].items():
        if sha(root/'actor'/name) != h:
            raise RuntimeError('Public file changed before score')
    value = dict(utc=utc(), scores_read=False, position=row['id'],
        public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_sha256=sha(root/'DELIVERY.jsonl'),
        decisions_sha256=sha(root/'DECISIONS.jsonl'),
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'),
        note_hashes=wanted, semantic_adoption_not_inferred=True, unresolved=unresolved(runtime))
    claim(runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json', value)
    return value


def native_grade(runtime, row, positions):
    root = runtime.root/'positions'/row['id']
    lock = runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json'
    if p.read(lock)['scores_read'] is not False:
        raise RuntimeError('Score before position lock')
    score = tb2.grade(positions.vms[row['id']], root/'grading', root/'PUBLIC_LOCK.json', p.task())
    reward = (score.get('rewards') or {}).get('reward')
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise RuntimeError('Missing original binary reward')
    claim(root/'RESULT.json', dict(row=row, utc=utc(), reward=reward, native_original_candidate=True,
        position_pregrade_lock_sha256=sha(lock), candidate_public_lock_sha256=sha(root/'PUBLIC_LOCK.json')))
    return reward


def settle_position(runtime, row, budget=120):
    backend = getattr(runtime, 'position_backends', {}).get(row['id'])
    if backend is not None and not backend.drain(budget=max(0, min(budget, runtime.deadline-time.time()))):
        raise RuntimeError('Position requests did not settle; no grading')
    position_finished(runtime)


def _position_of(factory):
    output = getattr(factory, 'output', None)
    return output.name if output is not None else getattr(factory, 'position', None)


def close_position(runtime, row):
    with runtime.mutex:
        mine = [f for f in runtime.factories if _position_of(f) == row['id']]
    candidate = runtime.root/'positions'/row['id']/'candidate/BEFORE_GRADING.json'
    for factory in reversed(mine):
        live = list(getattr(factory, 'active', {}).values()) or getattr(factory, 'vms', [])
        if any(not vm.closed for vm in live) and not candidate.exists():
            factory.preserve_scene = True
            claim(runtime.root/'PRESERVED_SCENES'/row['id']/'REASON.json',
                  dict(reason='Candidate archive failed; original VM/lease retained', native_score_not_replayed=True))
        else:
            factory.close()


class StartGate:
    """Position i starts after position i-1 started and at least `seconds` later."""
    def __init__(self, count, seconds, *, clock=time.monotonic, sleep=time.sleep):
        self.events = [threading.Event() for _ in range(count)]
        self.starts = [None]*count
        self.seconds, self.clock, self.sleep = seconds, clock, sleep

    def wait(self, index, guard):
        try:
            if index:
                while not self.events[index-1].wait(.5):
                    guard()
                if self.starts[index-1] is None:
                    raise RuntimeError('Earlier frozen position did not start; no later start')
                while (left := self.starts[index-1]+self.seconds-self.clock()) > 0:
                    guard()
                    self.sleep(min(1, left))
            guard()
            self.starts[index] = self.clock()
        finally:
            self.events[index].set()


def run(runtime, *, actor=None, lock=lock_position, grade=native_grade, workers=p.WORKERS,
        stagger=p.STAGGER_SECONDS, rows=None):
    actor = actor or Positions(runtime, {p.TASK: p.task()}, {p.TASK: p.IMAGE},
                               material=p.read(p.HERE/'MATERIAL.json'))
    rows = rows or p.positions()
    gate = StartGate(len(rows), stagger)
    completed = []

    def one(index, row):
        gate.wait(index, runtime.guard)
        event(runtime.root/'SCHEDULE.jsonl', 'position_start', position=row['id'], index=index, epoch=time.time())
        try:
            actor(row)
            settle_position(runtime, row)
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

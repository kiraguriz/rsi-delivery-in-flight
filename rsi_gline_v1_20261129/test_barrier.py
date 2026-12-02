"""Exercise the installed refill loop, real writer thread, delivery hooks and both sides of the deadline."""
from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
from queue import Queue
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from rsi_bline_v1_20261114 import tasks
from rsi_ours_v1_20261109 import protocol as ours
from . import delivery, plan, scheduler


@pytest.fixture
def mode():
    with patch.dict(os.environ, CLINE_CELL='g1-low-cmhc'), patch.object(tasks, 'task', return_value=dict(
            task='llm-inference-batching-scheduler', image='fixture', agent_seconds=1800, target_inputs=())):
        from . import bind
        bind()
    return ours.MODES[plan.SPLIT]


def material(group, source, now):
    note = 'synthetic note'
    return dict(text=note, sha256=ours.digest(note), frozen_at=now, source=source,
                group=group, writer_replies=1)


class Clock:
    def __init__(self):
        self.now = 100.
        self.wall_offset = 0.
        self.cond = threading.Condition()

    def time(self):
        return self.now + self.wall_offset

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        with self.cond:
            self.cond.wait(.002)

    def set(self, now):
        with self.cond:
            self.now = now
            self.cond.notify_all()


@pytest.mark.parametrize(('delay', 'has_material', 'reason'), [
    (15, True, 'note'), (15, False, 'no_note'), (59.999, True, 'note'),
    (60, True, 'timeout'), (61, True, 'timeout'),
])
@pytest.mark.parametrize('hold', [False, True])
def test_timed_group(tmp_path, monkeypatch, mode, delay, has_material, reason, hold):
    if hold:
        from . import protocol
        monkeypatch.setattr(protocol, 'CELL_ID', 'gs-low-cmhc-1')
        mode = ours.MODES[plan.HOLD]
    clock = Clock()
    monkeypatch.setattr(scheduler, 'time', clock)
    board_class = delivery.Board
    monkeypatch.setattr(delivery, 'Board', lambda *args: board_class(*args, clock=clock.time))
    held, finish, cancel = threading.Event(), threading.Event(), threading.Event()
    class Group(delivery.Group):
        def try_register(self, position, now):
            ok = super().try_register(position, now)
            if not ok:
                held.set()
            return ok
    monkeypatch.setattr(delivery, 'Group', Group)
    def guard():
        if cancel.is_set():
            raise RuntimeError('fixture ended')
    rt = SimpleNamespace(root=tmp_path, guard=guard)
    attempts = SimpleNamespace(boards={}, modes={}, groups={})
    rows = ours.rows(1, mode.name, 'fixture', 1)
    gid = rows[0]['group']
    started, hooks, futures = Queue(), {}, {}
    def launch(row):
        pos = row['id']
        hook = delivery.original.Delivery(row, tmp_path / 'positions' / pos, attempts.boards[gid],
                                          clock.time(), early=False)
        hooks[pos] = hook
        hook.inject('first request')
        futures[pos] = Future()
        started.put(pos)
        return futures[pos]
    def write(rt, name, source):
        assert finish.wait(5)
        return material(name, source, clock.time()) if has_material else None
    def end(k, status, epoch=None):
        row = rows[k-1]
        attempts.groups[gid].on_end(row, dict(actor_status=status), clock.time() if epoch is None else epoch)
        futures[row['id']].set_result(None)
    def expect(k):
        assert started.get(timeout=3) == rows[k-1]['id']
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(scheduler.run_group, rt, mode, rows, attempts, launch=launch, write=write, tick=.002)
        try:
            for k in range(1,5):
                clock.set(100+40*(k-1))
                expect(k)
            clock.set(265)
            end(1, 'done', epoch=240)
            assert held.wait(3)
            clock.set(266)
            end(2, 'done')  # A second freed slot; keep the original writer and source.
            group = attempts.groups[gid]
            with group.cond:
                assert len(group.starts) == 4 and group.source['position'] == rows[0]['id']
            if delay > 60:
                clock.set(325)
                with group.cond:
                    group.cond.notify_all()
                expect(5)  # The writer is still running here.
            clock.set(265+delay)
            if delay > 60:
                clock.wall_offset = -120  # The refill was already registered at the deadline.
            finish.set()
            group.writer_thread.join(3)
            clock.wall_offset = 0
            assert not group.writer_thread.is_alive()
            if delay <= 60:
                expect(5)
            released = 265+min(60, delay)
            for r in rows[2:4]:
                hooks[r['id']].inject('post-release request')
            for k in range(6,9):
                clock.set(released+40*(k-5))
                end(k-3, 'safety_ceiling')
                expect(k)
            clock.set(clock.time()+1)
            for k in range(6,9):
                end(k, 'safety_ceiling')
            record = job.result(timeout=3)
        finally:
            cancel.set()
            finish.set()
    path = tmp_path / 'groups' / gid
    barrier = json.loads((path / 'BARRIER.json').read_text())
    assert barrier == record['barrier'] and barrier['reason'] == reason
    assert barrier['source_epoch'] == 240 and barrier['source_to_registered_seconds'] == 25
    assert barrier['registered_epoch'] == 265 and barrier['deadline'] == 325
    assert barrier['waited_seconds'] == pytest.approx(min(60, delay))
    assert barrier['held_starts'] == 1 and barrier['free_slots'] == 2 and barrier['unstarted'] == 4
    assert barrier['running_at_release'] == [r['id'] for r in rows[2:4]]
    assert list(record['starts'].values()) == [100,140,180,220, released, released+40, released+80, released+120]
    roster_file = path / ('HOLD.json' if hold else 'SPLIT.json')
    assert roster_file.exists() == (reason == 'note')
    assert (path/'LATE_NOTE.json').exists() == (reason == 'timeout')
    if reason == 'note':
        split = json.loads(roster_file.read_text())
        assert split['in_flight'] == barrier['running_at_release']
        assert split['ready_epoch'] < barrier['deadline']
        if hold:
            assert not any(h.sent for h in hooks.values())
            assert split['withhold'] == split['in_flight']
            assert not list((tmp_path/'positions').glob('*/DELIVERED.json'))
            for r in rows:
                entries = delivery.original.lines(tmp_path/'positions'/r['id']/'DELIVERY.jsonl')
                assert entries and all(e['visible_note_hashes']==[] and not e['first_injection'] for e in entries)
        else:
            assert all(hooks[r['id']].sent for r in rows[4:])
            assert all(json.loads((tmp_path/'positions'/r['id']/'DELIVERED.json').read_text())['request_ordinal'] == 1
                       for r in rows[4:])
    else:
        assert not any(h.sent for h in hooks.values())
        assert group.writer_outcome['state'] == ('no_note' if reason=='no_note' else 'no_note_late')
        if reason == 'timeout':
            late = json.loads((path/'LATE_NOTE.json').read_text())
            assert late['late_epoch'] == 265+delay-(120 if delay>60 else 0) and late['sha256'] == group.writer_outcome['sha256']
            assert group.writer_outcome['replies'] == 1 and 'text' not in late
    events = [json.loads(line) for line in (tmp_path/'SCHEDULE.jsonl').read_text().splitlines()]
    assert [(e['position'],e['epoch']) for e in events if e['kind']=='position_start'] == list(record['starts'].items())
    assert [e['kind'] for e in events if e['kind'].startswith('barrier_')] == ['barrier_start','barrier_end']
    assert record['seconds'] == record['practice_seconds'] == clock.time()-100

    from . import review
    public = dict(group=gid, source_position=rows[0]['id'], finished=True, has_note=record['note'] is not None,
                  split=json.loads(roster_file.read_text()) if record['note'] else None)
    public_rows = [dict(received=h.sent) for h in hooks.values()]
    review.barrier_records(review.c.CELL_ID, path, public, record, events, public_rows)
    if hold and reason == 'note':
        split['withhold'] = []
        with pytest.raises(ValueError, match='HOLD'):
            review.evidence.check_split(review.c.CELL_ID, gid, split['ready_epoch'], rows[0]['id'], split)
        with pytest.raises(ValueError, match='carried a note'):
            review.check_delivery(tmp_path, gid, dict(id=rows[-1]['id'], saw_note=True), None, None, None)
    if reason == 'timeout':
        with pytest.raises(ValueError, match='split or note'):
            review.evidence.check_barrier(review.c.CELL_ID, dict(public, split={}), public_rows)
        with pytest.raises(ValueError, match='carried a note'):
            review.evidence.check_barrier(review.c.CELL_ID, public, [dict(saw_note=True)])
    bad_events = list(events)
    fifth = next(e for e in events if e.get('position') == rows[4]['id'])
    bad_events.remove(fifth)
    bad_events.insert(next(i for i,e in enumerate(bad_events) if e['kind']=='barrier_end'), fifth)
    with pytest.raises(ValueError, match='inside barrier'):
        review.barrier_records(review.c.CELL_ID, path, public, record, bad_events, public_rows)
    bad_end = [dict(e, epoch=0) if e['kind']=='barrier_end' else e for e in events]
    with pytest.raises(ValueError, match='barrier release'):
        review.barrier_records(review.c.CELL_ID, path, public, record, bad_end, public_rows)


@pytest.mark.parametrize('source', [True, False])
def test_group_after_all_starts(tmp_path, mode, source):
    rt = SimpleNamespace(root=tmp_path, guard=lambda: None)
    rows = ours.rows(1, plan.SPLIT, 'fixture', 1)
    group = rows[0]['group']
    attempts = SimpleNamespace(boards={}, modes={}, groups={})
    def launch(row):
        g = attempts.groups[group]
        status = 'done' if source and row['k']==8 else 'safety_ceiling'
        g.on_end(row, dict(actor_status=status), g.board.clock())
        future = Future()
        future.set_result(None)
        return future
    record = scheduler.run_group(rt, mode, rows, attempts, launch=launch, write=lambda *_:None, stagger=0)
    assert (tmp_path/'groups'/group/'BARRIER.json').exists() == source
    if source:
        assert record['barrier']['reason'] == 'no_note'
        assert record['barrier']['held_starts'] == record['barrier']['unstarted'] == 0
    else:
        assert record['barrier'] is None


def test_concurrent_registration_and_publication_at_deadline(tmp_path, mode):
    # Each worker reads the same clock under cond. Include backward steps after expiry.
    # Every round begins with blocked registrations; rotate which side of the boundary wins.
    for n in range(32):
        times = iter([159.99, 159.99, 160.01, 160.02] + [160.03]*10)
        gid = 'b01-sx'
        board = delivery.Board(gid, tmp_path/str(n)/'groups'/gid, clock=lambda:159.99)
        group = delivery.Group(SimpleNamespace(root=tmp_path/str(n)), mode, gid, range(8), board,
                               write=None, stagger=40, tick=.01, monotonic=lambda:next(times))
        source = gid+'-a1'
        group.source = dict(position=source, epoch=100)
        group.state = 'waiting'
        group.registered_epoch, group.registered_mono, group.deadline = 100, 100, 160
        group.starts = {source: 20, gid+'-a2': 60}
        group.started_before_source = list(group.starts)
        group.ended[source] = group.source
        gate = threading.Barrier(4)
        def compete(k):
            gate.wait(3)
            if k == n%4:
                return board.set(material(gid,source,159))
            for _ in range(3):
                with group.cond:
                    if group.try_register(gid+f'-a{k+3}', board.clock()):
                        break
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(compete, range(4)))
        if board.note:
            split = json.loads((board.root/'SPLIT.json').read_text())
            assert split['in_flight'] == [gid+'-a2'] and split['ready_epoch'] < 160
        else:
            assert group.barrier['reason'] == 'timeout' and len(group.starts)>2
            assert (board.root/'LATE_NOTE.json').exists() and not (board.root/'SPLIT.json').exists()


@pytest.mark.parametrize('failure', ['writer', 'other_attempt', 'guard'])
def test_failures_while_waiting_do_not_admit_next_start(tmp_path, monkeypatch, mode, failure):
    held, finish, cancel = threading.Event(), threading.Event(), threading.Event()
    class Gate(delivery.Group):
        def try_register(self, position, now):
            allowed = super().try_register(position, now)
            if not allowed:
                held.set()
            return allowed
    monkeypatch.setattr(delivery, 'Group', Gate)
    error = RuntimeError(failure)
    def guard():
        if cancel.is_set():
            raise RuntimeError('fixture ended')
        if failure == 'guard' and finish.is_set():
            raise error
    rt = SimpleNamespace(root=tmp_path, guard=guard)
    attempts = SimpleNamespace(boards={}, modes={}, groups={})
    rows = ours.rows(1, plan.SPLIT, 'fixture', 1)
    name = rows[0]['group']
    earlier = Future()
    started = []
    def launch(row):
        started.append(row['id'])
        if row['k'] == 4:
            attempts.groups[name].on_end(rows[0], dict(actor_status='done'), 1)
        return Future()
    def write(*_):
        assert finish.wait(5)
        if failure == 'writer':
            raise error
        return None
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(scheduler.run_group, rt, mode, rows, attempts, launch=launch, write=write,
                          stagger=0, tick=.01, others={'earlier': earlier})
        try:
            assert held.wait(3)
            if failure == 'other_attempt':
                earlier.set_exception(error)
            finish.set()
            with pytest.raises(RuntimeError) as raised:
                job.result(3)
            assert raised.value is error
        finally:
            cancel.set()
            finish.set()
            if attempts.groups[name].writer_thread:
                attempts.groups[name].writer_thread.join(3)
    assert started == [r['id'] for r in rows[:4]]
    if failure == 'writer':
        group = attempts.groups[name]
        with group.cond:
            assert group.writer_error is error and group.writer_outcome['state'] == 'error'
            assert group.state == 'waiting' and group.barrier is None
        assert not (group.board.root / 'BARRIER.json').exists()


@pytest.mark.parametrize('has_note', [False, True])
def test_timeout_at_sixty_after_all_eight_started(tmp_path, monkeypatch, mode, has_note):
    clock = Clock()
    finish, writing = threading.Event(), threading.Event()
    monkeypatch.setattr(scheduler, 'time', clock)
    cls = delivery.Board
    monkeypatch.setattr(delivery, 'Board', lambda *args: cls(*args, clock=clock.time))
    rows = ours.rows(1, plan.SPLIT, 'fixture', 1)
    gid = rows[0]['group']
    rt = SimpleNamespace(root=tmp_path, guard=lambda: None)
    attempts = SimpleNamespace(boards={}, modes={}, groups={})
    def launch(row):
        g = attempts.groups[gid]
        if row['k'] != 7:
            status = 'done' if row['k'] == 8 else 'safety_ceiling'
            g.on_end(row, dict(actor_status=status), clock.time())
        return Future()
    def write(rt, group, source):
        writing.set()
        assert finish.wait(5)
        return material(group, source, clock.time()) if has_note else None
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(scheduler.run_group, rt, mode, rows, attempts, launch=launch, write=write,
                          stagger=0, tick=.005)
        try:
            assert writing.wait(3)
            group = attempts.groups[gid]
            with group.cond:
                assert len(group.starts) == 8
                clock.set(160)
                assert group.cond.wait_for(lambda: group.state == 'timeout', timeout=3)
            clock.set(175)
            finish.set()
            group.on_end(rows[6], dict(actor_status='safety_ceiling'), clock.time())
            record = job.result(3)
        finally:
            finish.set()
            attempts.groups[gid].on_end(rows[6], dict(actor_status='safety_ceiling'), clock.time())
    barrier = json.loads((group.board.root/'BARRIER.json').read_text())
    assert record['barrier'] == barrier
    assert barrier['reason'] == 'timeout' and barrier['waited_seconds'] == pytest.approx(60)
    assert barrier['held_starts'] == 0 and record['writer']['seconds'] == 75
    assert record['writer']['state'] == ('no_note_late' if has_note else 'no_note')
    assert (group.board.root/'LATE_NOTE.json').exists() == has_note
    assert not (group.board.root/'SPLIT.json').exists()
    events = [json.loads(line)['kind'] for line in group.schedule.read_text().splitlines()]
    assert events.count('barrier_start') == events.count('barrier_end') == 1


def test_release_is_idempotent_across_threads(tmp_path, mode):
    gid, source = 'b01-sx', 'b01-sx-a1'
    board = delivery.Board(gid, tmp_path / gid)
    g = delivery.Group(SimpleNamespace(root=tmp_path), mode, gid, range(8), board, write=None, stagger=0, tick=.01)
    with g.cond:
        g.state = 'waiting'
        g.registered_epoch, g.registered_mono, g.deadline = 100, 20, 160
        g.source = dict(position=source, epoch=90)
        g.starts[source], g.ended[source] = 1, dict(epoch=90)
        g.started_before_source = [source]
    race = threading.Barrier(2)
    def expire(_):
        race.wait(3)
        with g.cond:
            g.release('timeout', 160, 80)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(expire, range(2)))
    assert json.loads((board.root/'BARRIER.json').read_text())['reason'] == 'timeout'
    assert [json.loads(line)['kind'] for line in g.schedule.read_text().splitlines()] == ['barrier_end']


@pytest.mark.parametrize('completed', [1, 2])
def test_timeout_stops_next_writer_request(tmp_path, mode, completed):
    from . import writer
    clock = Clock()
    gid, rid = 'b01-sx', 'b01-sx-a1'
    board = delivery.Board(gid, tmp_path / 'groups' / gid, clock=clock.time)
    actor = tmp_path / 'positions' / rid / 'actor/iter_01'
    actor.mkdir(parents=True)
    (actor/'program.py').write_text('sizes = [64, 128, 256, 512, 1024]')
    calls = []
    def ask(*_):
        calls.append(len(calls)+1)
        if len(calls) == completed:
            clock.set(175)
        return '{"note":""}', {}, str(len(calls))
    def write(rt, group, source):
        return writer.write_note(rt, group, source, dict(task='fixture', instruction='Synthetic task'), ask=ask)
    rt = SimpleNamespace(root=tmp_path, guard=lambda: None)
    group = delivery.Group(rt, mode, gid, range(8), board, write=write, stagger=0, tick=.01,
                           monotonic=clock.monotonic)
    group.starts[rid] = 90
    group.on_end(dict(id=rid), dict(actor_status='done'), 95)
    group.writer_thread.join(3)
    assert not group.writer_thread.is_alive() and group.writer_error is None
    assert calls == list(range(1,completed+1)) and group.barrier['reason'] == 'timeout'
    note_dir = tmp_path / 'notes' / gid
    no_note = json.loads((note_dir/'NO_NOTE.json').read_text())
    assert no_note['reason'] == 'late' and no_note['replies'] == completed
    assert not (note_dir/'writer'/str(completed+1)/'RESULT.json').exists()


@pytest.mark.parametrize(('failure', 'state', 'kind'), [
    ('lost', 'unknown', 'writer_unknown'),
    ('cut', 'no_note_incomplete', 'writer_incomplete'),
    ('too_large', 'no_note_incomplete', 'writer_incomplete'),
])
def test_classified_writer_endings_keep_events(tmp_path, mode, failure, state, kind):
    from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
    gid, source = 'b01-sx', 'b01-sx-a1'
    def write(*_):
        if failure == 'cut':
            raise KnownIncompleteAssessment('req', source)
        outcome = 'unknown' if failure == 'lost' else 'local_input_bound_exceeded'
        raise CPAError(outcome, request_id='req')
    rt = SimpleNamespace(root=tmp_path, guard=lambda: None)
    board = delivery.Board(gid, tmp_path / gid)
    group = delivery.Group(rt, mode, gid, range(8), board, write=write, stagger=0, tick=.01)
    group.starts[source] = board.clock()
    group.on_end(dict(id=source), dict(actor_status='done'), board.clock())
    group.writer_thread.join(3)
    with group.cond:
        assert group.writer_error is None and group.writer_outcome['state'] == state
        assert group.state == 'no_note' and group.writer_outcome['seconds'] >= 0
    events = [json.loads(line) for line in group.schedule.read_text().splitlines()]
    row, = [e for e in events if e['kind'] == kind]
    assert row['request_id'] == group.writer_outcome['request_id'] == (None if failure == 'too_large' else 'req')


def test_only_monotonic_elapsed_time_can_expire_wait(tmp_path, mode):
    gid, source = 'b01-sx', 'b01-sx-a1'
    clock, finish = Clock(), threading.Event()
    board = delivery.Board(gid, tmp_path / gid, clock=clock.time)
    def write(*_):
        assert finish.wait(5)
    g = delivery.Group(SimpleNamespace(root=tmp_path), mode, gid, range(8), board, write=write,
                       monotonic=clock.monotonic, stagger=0, tick=.01)
    g.starts[source] = 10
    g.on_end(dict(id=source), dict(actor_status='done'), 15)
    try:
        clock.set(159.99)
        clock.wall_offset = 3600
        with g.cond:
            assert not g.try_register(gid+'-a2', clock.time())
            assert g.state == 'waiting' and g.barrier is None
        clock.set(160)
        clock.wall_offset = -80
        with g.cond:
            assert g.try_register(gid+'-a2', clock.time())
            assert g.state == 'timeout'
            assert g.barrier['released_epoch'] < g.barrier['registered_epoch']
            assert g.barrier['waited_seconds'] == 60 and g.barrier['source_to_registered_seconds'] == 85
    finally:
        finish.set()
        g.writer_thread.join(3)

"""Offline only. Run this package in a dedicated interpreter."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
import json
import sqlite3
import time

import pytest

from . import budget, drive, launch, plan, runner, review, write_lock
from . import modes
from rsi_ladder_v1_20261109 import campaign
from rsi_ladder_v1_20261109.test_ladder import Once, context
from rsiagent_return_v3.records import claim
from llm.client import install_transport

c = runner.c


def test_points_and_schedules():
    schedules = set()
    assert len(plan.POINTS) == 11
    assert plan.formal_cell('s2-medium-eig') == 'b2-medium-eig' and plan.formal_cell('s3-none-ptcli') == 'b2-none-ptcli'
    assert plan.POINTS['b2-none-ptcli']['effort'] == 'none' and plan.POINTS['b2-low-pmars']['task'] == 'build-pmars'
    assert len({p['seed'] for p in plan.POINTS.values()}) == len(plan.POINTS)
    with pytest.raises(ValueError):
        plan.formal_cell('b2-low-eig')
    assert [cell for cell, p in plan.POINTS.items() if p['dev']] == [plan.DEV]
    for cell, point in plan.POINTS.items():
        orders = plan.schedule(point['seed'])
        assert orders == plan.schedule(point['seed']) and len(orders) == 8
        schedules.add(orders)
        core = [tuple(p for p in row if p != plan.SERIAL) for row in orders]
        assert set(core) == set(permutations((plan.ROUND, plan.NEW, plan.FINISH)))
        for name in plan.PARTS[:3]:
            assert sorted(Counter(row.index(name) for row in core).values()) == [2, 3, 3]
        serial = [r for r in orders if plan.SERIAL in r]
        assert sorted(r.index(plan.SERIAL) for r in serial) == [0, 1, 2, 3]
        for rows, count in ((serial, 2), (orders, 4)):
            assert sum(r.index(plan.FINISH) < r.index(plan.NEW) for r in rows) == count
        assert plan.run_id(cell, 2) == f'rsi-bline2-{cell[3:]}2'
    assert len(schedules) == len(plan.POINTS)


def test_lock_runner_and_sq_routes(tmp_path, monkeypatch):
    import writer_concrete_v2_20261115 as writer
    import pressure_stale_wait_v1_20261115 as stale
    assert c.lock()['block']['order'] == list(map(list, c.SCHEDULE))
    assert c.lock()['haiku_ceiling_usd'] == 93.83 and writer.active() and stale.adopted()
    assert c.BLOCK_WORST_SECONDS == 14 * (c.SPEC['agent_seconds'] + 600) + 1200
    assert campaign.run is runner.ladder.run and campaign.run_block is modes.run_block
    assert runner.base.verify_package is runner.verify_package
    assert runner.runtime.create_clients is runner.create_clients
    assert runner.pilot_preflight.run is runner.preflight.run
    for short in ('nw', 'sq'):
        assert c.pilot.ours.own(f'b01-{short}-a1') and c.pilot.ours.WRITER.fullmatch(f'writer-b01-{short}-r2')
        assert review.pilot.POSITION.fullmatch(f'b01-{short}-a1')
    assert not c.enough({'primary': list(range(8)), 'wave': list(range(8))})
    assert runner.base.complete(dict(next_block=9, not_started=[]))
    assert not runner.base.complete(dict(next_block=8, not_started=[8]))
    assert launch.paths(c.CELL_ID, 2)[0].name == 'launch-' + c.run_id(2) + '.log'
    monkeypatch.setattr(c, 'HERE', tmp_path)
    monkeypatch.setitem(budget.CELL_WORK_HOURS, c.CELL_ID, 0)
    monkeypatch.setattr(c, 'CELL_WORK_SECONDS', 0)
    with pytest.raises(ValueError, match='limits'):
        runner.verify_package()
    assert c.lock()['budget_pending']
    monkeypatch.setitem(budget.CELL_WORK_HOURS, c.CELL_ID, 12)
    monkeypatch.setitem(budget.CELL_HAIKU_USD, c.CELL_ID, 2.)
    monkeypatch.setattr(c, 'CELL_HAIKU_USD', 2.)
    monkeypatch.setitem(budget.CELL_LIMITS[c.CELL_ID], 'budget_usd', 3.)
    monkeypatch.setitem(budget.CELL_LIMITS[c.CELL_ID], 'max_tokens', 10000)
    monkeypatch.setitem(budget.CELL_LIMITS[c.CELL_ID], 'max_requests', 20)
    monkeypatch.setattr(c, 'CELL_WORK_SECONDS', 43200)
    path = write_lock.write()
    assert not c.lock()['budget_pending']
    assert path == runner.lock_path()
    assert json.loads(path.read_text()) == json.loads(json.dumps(c.lock()))
    assert runner.base.p.sha(runner.base.p.HERE / 'LOCK.json') == runner.pilot_sha(path)
    with pytest.raises(FileExistsError):
        write_lock.write()


@pytest.mark.parametrize('give_note', [True, False])
def test_sequential_actor_and_writer_end_before_next_start(tmp_path, give_note):
    ctx, world, settled = context(tmp_path, Once())
    ctx.grade = lambda *args: {'rewards': {'reward': 1}}  # no score files
    writer_ends = []
    write = ctx.write
    def slow_writer(*args):
        time.sleep(.04)  # longer than the fixture stagger, including the no-note case
        note = write(*args) if give_note else None
        writer_ends.append(time.time())
        return note

    ctx.write = slow_writer
    campaign.prepare(ctx.spec)
    try:
        with ThreadPoolExecutor(max_workers=2) as ctx.pool:
            part = modes.previous.ours_part(ctx, 1, plan.SERIAL)
    finally:
        install_transport(None)
    assert list(part['attempts'].values()) == ['completed'] * 8
    root = ctx.runtime.root
    value = review.collect({1: root})
    group, = value['groups']
    rows = sorted(value['rows'], key=lambda row: row['n'])
    assert len(rows) == 8 and all(r['part'] == 'sq' for r in rows)
    assert group['source_position'] == rows[0]['id'] and len(writer_ends) == 1
    assert rows[1]['start_epoch'] >= writer_ends[0]
    assert all(a['end_epoch'] <= b['start_epoch'] for a, b in zip(rows, rows[1:]))
    assert [r['note_delivered'] for r in rows] == [False] + [give_note] * 7
    if give_note:
        assert group['note_ready_seconds'] >= 0 and not any(r['running_at_note_ready'] for r in rows)
        assert rows[0]['requests_after_note_ready'] == 0
        assert all(r['delivery_request'] == 1 and r['delivery_seconds'] >= 0
                   and r['requests_after_note_ready'] > 0 for r in rows[1:])
        # Preserve valid on-finish evidence, but move the start to just before publication.
        folder = root / 'positions' / rows[1]['id']
        start = json.loads((folder / 'START.json').read_text())
        start['epoch'] = group['note_ready_epoch'] - 1
        (folder / 'START.json').write_text(json.dumps(start))
        board = ctx.attempts.boards[group['group']]
        with pytest.raises(RuntimeError, match='sequential'):
            modes.audit(folder, start['row'], board, modes.SEQUENTIAL)
    else:
        assert group['note_ready_epoch'] is None
        assert all(r['delivery_request'] is None and r['running_at_note_ready'] is None for r in rows)


def test_block_execution_review_and_resumption_count_only_planned_groups(tmp_path, monkeypatch):
    ctx, _, _ = context(tmp_path, Once())
    root = ctx.runtime.root
    observed = []
    def scripted_part(ctx, block, mode):
        name = f'b{block:02d}-{plan.SHORT[mode]}'
        ids = {f'{name}-a{k}': 'completed' for k in range(1, 9)}
        starts = dict.fromkeys(ids, 1.)
        ends = {key: dict(status='done', epoch=2.) for key in ids}
        group = dict(group=name, block=block, mode=dict(name=mode), first_start_epoch=1., starts=starts,
                     positions=list(ids), actor_ends=ends, seconds=1., practice_seconds=1., memory_wait_seconds=0)
        claim(root / 'groups' / name / 'GROUP.json', group)
        observed.append((block, mode))
        return dict(group=name, attempts=ids)

    monkeypatch.setattr(modes.previous, 'ours_part', scripted_part)
    blocks = [next(i for i in range(1, 9) if len(c.order(i)) == n) for n in (3, 4)]
    for block in blocks:
        record = campaign.run_block(ctx, block, c.PARTS)
        assert list(record['parts']) == record['order'] == list(c.order(block))
        groups = runner.cell.groups_of(root, record)
        assert c.whole(record, groups) and c.pairs_of(record, groups) == ['primary', 'wave']
        groups[plan.ROUND]['writer'] = dict(state='unknown')
        assert not c.whole(record, groups) and c.pairs_of(record, groups) == ['primary']
        groups[plan.ROUND]['writer'] = dict(state='no_note')
        record['parts'][plan.NEW]['attempts'].clear()
        assert c.pairs_of(record, groups) == ['wave']
    assert observed == [(b, a) for b in blocks for a in c.order(b)]
    claim(root / 'TERMINAL.json', {})
    claim(root / 'CLEANUP.json', dict(elapsed_seconds=15))
    value = review.lock('fixture', tmp_path / 'locked', {1: root})
    assert value['scores_read'] is False and len(value['groups']) == 7
    for row in value['blocks']:
        assert row['whole'] and set(row['clean']) == set(c.order(row['block']))
    with pytest.raises(FileExistsError):
        review.lock('fixture', tmp_path / 'locked', {1: root})
    # A block started and then lost is never replayed, even without BLOCK.json.
    claim(root / 'blocks/b07/START.json', dict(block=7))
    monkeypatch.setattr(runner.cell, 'ledger_use', lambda *a: dict.fromkeys(c.CELL_LIMITS, 0))
    before = runner.cell.before(2, roots={1: root})
    assert before['next_block'] == max(*blocks, 7) + 1
    assert before['pairs']['primary'] == sorted(blocks)


def test_shared_runner_resumes_at_last_block_and_keeps_delivery_in_lock(tmp_path):
    from . import analyze
    ctx, _, _ = context(tmp_path, Once())
    root = ctx.runtime.root = tmp_path / c.run_id(2)
    ctx.schedule = root / 'SCHEDULE.jsonl'
    lock = tmp_path / f'LOCK.{c.CELL_ID}.json'
    claim(lock, c.lock())
    claim(root / 'WORK_START.json', dict(lock_sha256=analyze.digest(lock)))
    ctx.grade = lambda *args: {'rewards': {'reward': 1}}
    before = dict(whole=[], next_block=8, pairs={'primary': [2], 'wave': []})
    result = campaign.run(ctx, [1], before=before)
    record, = result['blocks']
    assert record['block'] == 8 and record['order'] == list(c.order(8))
    assert list(record['parts']) == record['order']
    assert result['pairs'] == {'primary': [2, 8], 'wave': [8]} and runner.complete(result)
    claim(root / 'TERMINAL.json', dict(failure=None, result=result))
    claim(root / 'CLEANUP.json', dict(passed=True))
    assert drive.ended(root)['clean'] and drive.ended(root)['last_block_run']
    value = review.lock('scripted final block', tmp_path / 'review', {2: root})
    loaded = analyze.load_reviews([tmp_path / 'review'], tmp_path)[c.CELL_ID]
    assert loaded['blocks'][8]['groups_started_order'] == list(c.order(8))
    assert loaded['lock_sha256'] == value['processes'][0]['lock_sha256']
    assert value['blocks'][0]['whole'] and len(value['rows']) == 8 * len(c.order(8))
    nw = next(g for g in value['groups'] if g['mode'] == plan.NEW)
    for row in (r for r in value['rows'] if r['part'] == 'nw'):
        eligible = row['start_epoch'] >= nw['note_ready_epoch']
        assert row['note_delivered'] == eligible
        assert row['delivery_request'] == (1 if eligible else None)


def test_incomplete_group_keeps_nw_evidence_and_zero_request_peer(tmp_path):
    root = tmp_path / 'leg'
    name = 'b01-nw'
    claim(root / 'notes' / name / 'SOURCE.json', dict(source=name + '-a1'))
    (root / 'groups' / name).mkdir(parents=True)
    (root / 'groups' / name / 'BOARD.jsonl').write_text(json.dumps(dict(kind='note_ready', ready_epoch=10)))
    expected = [(4., 12., [5.], False), (6., 15., [8., 12.], False), (11., 16., [12.], True)]
    for n, (start, end, reqs, delivered) in enumerate(expected, 1):
        pos = root / 'positions' / f'{name}-a{n}'
        claim(pos / 'START.json', dict(epoch=start))
        claim(pos / 'PUBLIC_LOCK.json', dict(ended_epoch=end, note_delivered=delivered))
        (pos / 'DELIVERY.jsonl').write_text('\n'.join(json.dumps(dict(epoch=t)) for t in reqs))
        if delivered:
            claim(pos / 'DELIVERED.json', dict(request_ordinal=1, elapsed_seconds=1.))
    rows = review.collect({1: root})
    assert rows['groups'][0]['note_ready_seconds'] == 6 and not rows['groups'][0]['finished']
    assert [r['running_at_note_ready'] for r in rows['rows']] == [True, True, False]
    assert [r['requests_after_note_ready'] for r in rows['rows']] == [0, 1, 1]
    assert [r['delivery_request'] for r in rows['rows']] == [None, None, 1]


def test_joint_budget_and_room(tmp_path):
    dbfile = tmp_path / 'usage.sqlite'
    with sqlite3.connect(dbfile) as db:
        db.execute('CREATE TABLE calls(run_id, estimated_usd, reserved_usd, actual_tokens, reserved_tokens)')
        db.executemany('INSERT INTO calls VALUES (?,?,?,?,?)',
                       [('rsi-bscreen-low-eig1', 2., 3., 4, 10), ('rsi-bline2-low-eig1', None, 3., None, 10),
                        ('rsi-ladder-low-sched1', 4., 5., 10, 10)])
    for prefix, ending in zip(budget.RUN_PREFIXES, ('CLEANUP', 'ABANDONED')):
        root = tmp_path / (prefix + 'low-eig1')
        claim(root / 'WORK_START.json', dict(epoch=100.))
        claim(root / (ending + '.json'), dict(elapsed_seconds=1800.))
    use = budget.round_use(dict(haiku=dbfile), tmp_path, now=7300.)
    assert use == dict(budget_usd=5., max_requests=2, max_tokens=14, haiku_usd=5., hours=1.)
    limits = dict(budget_usd=30., max_requests=10, max_tokens=20)
    # The Haiku check counts the cell's Haiku guard, not its whole budget_usd (2026-11-19).
    assert budget.room(use, limits, 95, 20.) == []
    assert budget.room(use, limits, 95, 20.01) == ['haiku_usd'] and budget.room(use, limits, 95, 0.) == ['haiku_usd']
    assert set(budget.room(dict(use, budget_usd=54., max_requests=60000, haiku_usd=25.), limits, 96, 1.)) == {
        'budget_usd', 'max_requests', 'haiku_usd', 'hours'}


def test_haiku_guard_left_by_earlier_legs(tmp_path, monkeypatch):
    dbfile = tmp_path / 'haiku.sqlite'
    cell = 'b2-medium-eig'
    with sqlite3.connect(dbfile) as db:
        db.execute('CREATE TABLE calls(run_id, estimated_usd, reserved_usd)')
        db.executemany('INSERT INTO calls VALUES (?,?,?)', [
            (plan.run_id(cell, 1), .5, 1.08), (plan.run_id(cell, 1), None, 1.08), (plan.run_id(cell, 2), 3., 1.08),
            (plan.run_id('b2-high-sparql', 1), 4., 1.08)])
    monkeypatch.setitem(budget.CELL_HAIKU_USD, cell, 6.)
    assert budget.haiku_left(cell, 1, dbfile) == 6.
    assert budget.haiku_left(cell, 2, dbfile) == pytest.approx(6 - .5 - 1.08)
    assert budget.haiku_left(cell, 3, dbfile) == pytest.approx(6 - .5 - 1.08 - 3)


def test_leg_haiku_client_registers_at_the_cell_guard(monkeypatch, tmp_path):
    seen = []
    def fake(output, **kwargs):
        client = runner.hybrid.ClaudeClient(budget_usd=9., run_id='x')
        seen.append(client)
        raise RuntimeError('stop after construction')
    monkeypatch.setattr(runner.hybrid, 'ClaudeClient', lambda **fields: fields)
    monkeypatch.setattr(runner.ladder, 'create_clients', fake)
    monkeypatch.setattr(runner.budget, 'haiku_left', lambda cell, leg: 2.5)
    with pytest.raises(RuntimeError, match='stop after construction'):
        runner.create_clients(tmp_path)
    assert seen == [dict(budget_usd=2.5, run_id='x')]
    assert runner.hybrid.ClaudeClient(a=1) == dict(a=1)      # the class is put back after construction
    monkeypatch.setattr(runner.budget, 'haiku_left', lambda cell, leg: 0.)
    with pytest.raises(RuntimeError, match='Haiku guard is used up'):
        runner.create_clients(tmp_path)
    # The ladder's --check and verify_package test the Haiku ledger with the cell's Haiku guard, not budget_usd.
    asked = []
    monkeypatch.setattr(runner, 'locked_haiku_room', lambda limits, path=None: asked.append(limits) or 1.)
    monkeypatch.setattr(runner.budget, 'haiku_left', lambda cell, leg: 4.)
    assert runner.ladder.haiku_room is runner.haiku_room
    assert runner.ladder.haiku_room(dict(budget_usd=40.)) == 1. and asked == [dict(budget_usd=4.)]


def test_unknown_haiku_request_ends_only_its_attempt(tmp_path):
    import threading
    from claude_platform_v1.client import ClaudeError
    from opus_hard_screen_v7_20261104.cpa_refusal import CPAError
    from . import haiku_unknown
    assert haiku_unknown.adopted() and campaign.unscored is haiku_unknown.unscored
    settled = []
    class Ctx:
        tally, unknown, schedule = threading.Lock(), [], tmp_path / 'SCHEDULE.jsonl'
        def position(self, row):
            return tmp_path / row['id']
        def settle(self, row, lost=None):
            settled.append((row['id'], lost))
        def stopping(self, exc):
            return False
    ctx, row = Ctx(), dict(id='b01-rd-a3')
    try:
        try:
            raise ClaudeError('unknown', 'haiku-req', 504)
        except ClaudeError as inner:
            raise RuntimeError('checker failed') from inner
    except RuntimeError as exc:
        assert haiku_unknown.unscored(ctx, row, exc) == 'interrupted_unknown'
    record = json.loads((tmp_path / 'b01-rd-a3' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert record['provider'] == 'haiku' and record['request_id'] == 'haiku-req' and not record['scored']
    assert settled == [('b01-rd-a3', 'haiku-req')] and ctx.unknown == ['b01-rd-a3']
    with pytest.raises(ValueError):                       # anything else still stops the leg
        haiku_unknown.unscored(ctx, dict(id='b01-rd-a4'), ValueError('other'))
    with pytest.raises(ClaudeError):                      # a refused Haiku request is not an unknown one
        haiku_unknown.unscored(ctx, dict(id='b01-rd-a4'), ClaudeError('rejected', 'r2', 400))
    luna = CPAError.__new__(CPAError)
    luna.outcome, luna.request_id = 'unknown', 'luna-req'
    assert haiku_unknown.unscored(ctx, dict(id='b01-rd-a5'), luna) == 'interrupted_unknown'
    assert settled[-1] == ('b01-rd-a5', 'luna-req')
    record = json.loads((tmp_path / 'b01-rd-a5' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert 'provider' not in record and 'Luna' in record['reason']


def test_settle_lets_pass_unknown_requests_of_other_attempts_only():
    from . import haiku_unknown
    def r(provider, state, position, rid='x'):
        return dict(provider=provider, state=state, position=position, id=rid)
    row = dict(id='b01-of-a2')
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-of-a5'), row, None)
    assert haiku_unknown.passes(r('luna', 'unknown', 'b01-of-a5'), row, None)
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-of-a2', 'lost'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', 'b01-of-a2', 'mine'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', None), row, None)
    assert not haiku_unknown.passes(r('haiku', 'known_missing_usage', 'b01-of-a5'), row, None)


def test_driver_requires_clean_end_and_stops_in_order(tmp_path, monkeypatch):
    assert not drive.ended(tmp_path)['clean']
    claim(tmp_path / 'CLEANUP.json', dict(passed=True))
    claim(tmp_path / 'TERMINAL.json', dict(result=dict(next_block=9, not_started=[])))
    assert drive.ended(tmp_path)['clean'] and drive.ended(tmp_path)['last_block_run']
    (tmp_path / 'TERMINAL.json').write_text(json.dumps(dict(result=dict(next_block=8, not_started=[8]))))
    assert not drive.ended(tmp_path)['last_block_run']
    claim(tmp_path / 'FAILURE.json', {})
    assert not drive.ended(tmp_path)['clean']
    calls = []
    def leg(cell, number):
        calls.append((cell, number))
        return len(calls) < 2
    monkeypatch.setattr(drive, 'leg', leg)
    named = drive.parse(['b2-medium-cfi:2', 'b2-low-mjcf', plan.DEV])
    assert drive.main(named) == 1 and calls == [('b2-medium-cfi', 2), ('b2-low-mjcf', 1)]
    for invalid in ([], ['b2-low-mjcf:0'], ['s2-low-mjcf'], [plan.DEV, 'b2-medium-cfi']):
        with pytest.raises(SystemExit):
            drive.parse(invalid)


def test_sequential_wait_surfaces_earlier_grading_failure(monkeypatch):
    from concurrent.futures import Future
    from threading import Condition
    from types import SimpleNamespace
    from opus_live_round_v1_20261109.campaign import Group

    first, current = Future(), Future()
    watched = SimpleNamespace(ended={'a': {}}, writer_thread=None, writer_error=None, cond=Condition(), tick=0)
    guard_calls = []
    def guard():
        guard_calls.append(1)
        assert len(guard_calls) == 1, 'previous failure was missed during wait'
    watched.runtime = SimpleNamespace(guard=guard)
    watched.wait_until = Group.wait_until.__get__(watched)
    def original(runtime, mode, rows, attempts, *, launch):
        for row in rows:
            launch(row)
    def launch_row(row):
        if row['id'] == 'a':
            return first
        first.set_exception(RuntimeError('earlier grading failed'))
        return current
    monkeypatch.setattr(modes, 'original_group', original)
    with pytest.raises(RuntimeError, match='earlier grading failed'):
        modes.run_group(None, modes.SEQUENTIAL, [dict(id=k, group='sq') for k in ('a', 'b')],
                        SimpleNamespace(groups={'sq': watched}), launch=launch_row)
    assert not current.done()


def test_second_batch_cells_bind(tmp_path):
    import subprocess
    import sys
    code = (f'from {__package__} import protocol as c; '
            'print(c.CELL["task"], c.CELL["effort"], c.SPEC["agent_seconds"], "none" in c.original.EFFORTS)')
    for cell, expected in (('b2-none-ptcli', 'pytorch-model-cli none 900 True'),
                           ('b2-low-pmars', 'build-pmars low 900 False')):
        result = subprocess.run([sys.executable, '-B', '-c', code], env=launch.environment(cell, '1'),
                                cwd=launch.HERE.parent, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[-2000:]
        assert result.stdout.strip() == expected


@pytest.mark.parametrize(('cell', 'leg', 'message'), [('unknown', '1', 'Unknown BLINE_CELL'),
                                                    (plan.DEV, '0', 'positive integer'),
                                                    (plan.DEV, 'abc', 'positive integer')])
def test_bad_cell_or_leg_fails_at_binding(cell, leg, message):
    import subprocess
    import sys
    result = subprocess.run([sys.executable, '-B', '-c', f'from {__package__} import protocol'],
                            env=launch.environment(cell, leg), cwd=launch.HERE.parent, capture_output=True, text=True)
    assert result.returncode and 'ValueError: ' + ('LADDER_LEG must be a ' if leg != '1' else '') + message in result.stderr


def test_driver_logs_checked_limits_and_lifecycle(monkeypatch, capsys):
    from types import SimpleNamespace
    from datetime import datetime
    monkeypatch.setattr(drive.subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout='{"leg_limits":{"max_requests":123}}'))
    monkeypatch.setattr(launch, 'start', lambda *a: SimpleNamespace(pid=42, wait=lambda: 0))
    monkeypatch.setattr(drive, 'ended', lambda *a: dict(clean=True, last_block_run=True))
    assert drive.leg(plan.DEV, 2)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 3 and all(datetime.fromisoformat(s.split()[0]).tzinfo for s in lines)
    assert 'leg_limits={"max_requests": 123}' in lines[0] and 'launched' in lines[1] and 'ended' in lines[2]


def test_block_loop_failure_keeps_where_it_raised(tmp_path, monkeypatch):
    def statement_that_fails(*args, **kwargs):
        raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(runner, 'ladder_run', statement_that_fails)
    monkeypatch.setattr(runner.base.p, 'OUTPUT', tmp_path)
    assert campaign.run is runner.run is runner.ladder.run
    with pytest.raises(sqlite3.OperationalError, match='database is locked'):
        campaign.run('ctx', [1], ())
    trace = (tmp_path / 'FAILURE_TRACE.txt').read_text()
    assert 'statement_that_fails' in trace and 'database is locked' in trace
    monkeypatch.setattr(runner, 'ladder_run', lambda *a, **k: 'result')
    assert campaign.run('ctx', [1], ()) == 'result'


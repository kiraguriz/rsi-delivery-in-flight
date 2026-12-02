"""Scripted attempts, real scheduler/delivery/sender, directory records and local SQLite only."""
from collections import defaultdict
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from rsi_bline_v1_20261114 import tasks
from rsi_cline_v1_20261123 import modes as cline_modes
from . import budget, drive, launch, plan, write_lock, analyze

# Exercise the split group in the scripted block, using only public fixture metadata.
with patch.dict(os.environ, CLINE_CELL='g1-low-cmhc'), patch.object(tasks, 'task', return_value=dict(
        task='custom-memory-heap-crash', image='fixture', agent_seconds=1800, target_inputs=())):
    from . import runner, review
from . import modes, cleanup
from .test_analysis import fixture_locks
from rsi_bline_v2_20261118.test_analysis import make_ledgers, insert
from rsi_ladder_v1_20261109 import campaign
from rsi_ours_v1_20261109 import attempts
from rsi_ours_v1_20261109.test_ours import luna_client, Clock, Bodies, material, call, ReplyStream, PROGRAM
from rsi_share_v33.client import ROUTE
from model_providers_v2 import responses
from model_providers_v2.native_tools import definitions
from . import writer
from rsiagent_return_v3.records import claim

c = runner.c


@pytest.fixture(autouse=True)
def bound_cell(monkeypatch):
    monkeypatch.setenv('CLINE_CELL', c.CELL_ID)
    monkeypatch.setattr(c.pilot, 'task', lambda name=None: c.SPEC)


@pytest.mark.parametrize('entry', ['write_lock', 'runner', 'drive', 'review', 'launch', 'analyze'])
def test_old_cells_refused_by_entry_points(entry, tmp_path):
    code = """
from pytest import MonkeyPatch
from rsi_gline_v1_20261129.conftest import block_live_io
block_live_io(MonkeyPatch())
import os, runpy, sys
from pathlib import Path
from unittest.mock import patch
from rsi_cline_v2_20261124 import plan as v2
from rsi_cline_v3_20261124 import plan as v3
from rsi_cline_v4_20261124 import plan as v4
from rsi_gline_v1_20261129 import budget, plan
from rsi_bline_v1_20261114 import tasks
from rsi_fline_v1_20261127 import plan as fline

root, entry = sys.argv[1:]
budget.OUT_ROOT = Path(root)
args = {'write_lock': [], 'runner': ['--check'], 'review': ['--lock', '--out', root, '--comment', 'fixture'],
        'launch': ['--authorization', 'unused'], 'analyze': ['--public', root]}
module = 'rsi_gline_v1_20261129.' + entry
with patch.object(tasks, 'task', side_effect=AssertionError('unexpected task access')), \
     patch('subprocess.Popen', side_effect=AssertionError('unexpected child process')):
    from rsi_dline_v1_20261125 import plan as dline
    from rsi_eline_v1_20261127 import plan as eline
    for name in sorted(set(fline.POINTS) | set(eline.POINTS) | set(dline.POINTS) | set(v2.POINTS) | set(v3.POINTS) | set(v4.POINTS)):
        os.environ['CLINE_CELL'] = name
        sys.argv = [module, *args.get(entry, [name])]
        try:
            runpy.run_module(module, run_name='__main__')
        except (ValueError, SystemExit, KeyError) as exc:
            assert name in str(exc), (entry, name, exc)
        else:
            raise AssertionError((entry, name, 'accepted'))
"""
    process = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path), entry], cwd=launch.HERE.parent,
                             env=launch.environment(c.CELL_ID, 1), capture_output=True, text=True)
    assert process.returncode == 0, process.stderr
    assert not list(tmp_path.iterdir())


def test_actual_request_bodies(tmp_path):
    replies = [ReplyStream([call('program', PROGRAM)]) for _ in range(8)]
    http = Bodies(replies)
    luna = runner.auto.adopt_client(luna_client(tmp_path, http, Clock(), c.CELL['effort']))
    cache_key = 'prompt-cache-v1:' + '0'*64
    for mode in plan.PARTS:
        for writer in (False, True):
            short = plan.SHORT[mode]
            name = f'writer-b01-{short}-r2' if writer else f'b01-{short}-a2-r2'
            role = 'target' if not writer else 'aux'  # force writer recognition by position alone
            route = dict(position=name, lane=name, phase='assessment', framework_role=role)
            token = ROUTE.set(route)
            try:
                if not writer:
                    assert luna.recovery_note(route) == modes.original_protocol.EXAM_RECOVERY_NOTE
                luna.generate(system='system', items=[responses.message('user', 'identical input')],
                              tools=None if writer else definitions('actor'), cache_key=cache_key)
            finally:
                ROUTE.reset(token)
    assert len(http.bodies) == 2
    for body in http.bodies[::2]:
        assert [t['name'] for t in body['tools']] == ['program', 'done']
        assert body['reasoning']['effort'] == c.CELL['effort'] and body['tool_choice'] == 'auto'
        assert body['prompt_cache_key'] == cache_key
    assert 'tools' not in http.bodies[1]
    assert modes.free('b01-sx-a1') and modes.free('b01-sx-a1-r2') and not modes.free('writer-b01-sx-r2')
    assert modes.ours.WRITER.fullmatch('writer-b01-sx') and modes.ours.WRITER.fullmatch('writer-b01-sx-r2')
    assert all(b == http.bodies[1] and b['reasoning']['effort'] == 'high' for b in http.bodies[1::2])


@pytest.mark.parametrize(('has_note', 'empty_roster'), [(True, False), (False, False), (True, True)])
def test_block_through_analysis(tmp_path, monkeypatch, fixture_locks, has_note, empty_roster):
    drained = threading.Event()
    cell, number = c.CELL_ID, c.BLOCKS
    root = tmp_path / c.run_id()
    files = make_ledgers(tmp_path)
    monkeypatch.setattr(budget, 'LEDGERS', files)
    monkeypatch.setattr(c, 'HERE', tmp_path)
    lock = write_lock.write()
    claim(root / 'WORK_START.json', dict(lock_sha256=analyze.digest(lock)))
    luna = runner.auto.adopt_client(luna_client(tmp_path, Bodies([]), Clock(), c.CELL['effort']))
    luna.stop_refusals = root / 'transport/STOP_REFUSALS.jsonl'
    requests = defaultdict(list)
    first_four = defaultdict(lambda: threading.Barrier(4))
    def refusing(**kwargs):
        route = ROUTE.get()
        body = luna.body(kwargs['system'], kwargs['items'], kwargs.get('tools'), cache_key=kwargs.get('cache_key'))
        rid = route['position']
        requests[rid].append(body)
        # The peer wants to leave. It may call only a tool offered in this body.
        wants_stop = rid.endswith('-a2') and len(requests[rid]) == 1
        name = 'stop' if wants_stop and any(t['name']=='stop' for t in body.get('tools', [])) else 'program'
        text = ''
        if rid.startswith('writer-'):
            note = 'Use sizes 64, 128, 256, 512 and 1024 for the batches.' if has_note and len(requests[rid]) > 1 else ''
            text = json.dumps(dict(note=note))
        return SimpleNamespace(output=[dict(type='function_call', name=name, arguments='{}')],
                               text=text, receipt={}, request_id='fixture')
    monkeypatch.setattr(luna, 'refusing', refusing)
    runtime = SimpleNamespace(root=root, guard=lambda: None, luna=luna)
    def write(rt, group, source):
        if empty_roster:
            assert drained.wait(5)
        return writer.write_note(rt, group, source, dict(task='fixture', instruction='Synthetic task'))
    ctx = campaign.Context(runtime, dict(task='fixture', image='fixture', target_inputs=(), agent_seconds=30,
                                        dir=str(tmp_path)), 'fixture', grade=lambda *_: dict(rewards=dict(reward=1)),
                           archive=None, settle=lambda *_: None, close=lambda *_: None, write=write,
                           fence_roots=(), stagger=0., tick=.002)
    class Actors(attempts.Attempts):
        def __call__(self, row):
            name, group, k = row['id'], row['group'], row['k']
            folder = root / 'positions' / name
            started = time.time()
            claim(folder/'START.json', dict(epoch=started))
            board = self.boards[group]
            hook = attempts.Delivery(row, folder, board, started, early=False)
            scope = ROUTE.set(dict(position=name, lane=name, framework_role='target', phase='assessment'))
            try:
                def ask():
                    luna.generate(system='system', tools=definitions('actor'),
                                  items=[responses.message('user', hook.inject('observation'))])
                ask()
                if k <= 4:
                    first_four[group].wait(timeout=10)
                if empty_roster and 2 <= k <= 4:
                    g = self.groups[group]
                    with g.cond:
                        assert g.cond.wait_for(lambda: g.source is not None, timeout=5)
                if k != 1 and not (empty_roster and k <= 4):
                    g = self.groups[group]
                    with g.cond:
                        assert g.cond.wait_for(lambda: g.writer_outcome is not None, timeout=10)
                    ask()
                    ask()
                if k == 1:
                    actor = folder / 'actor/iter_01'
                    actor.mkdir(parents=True)
                    (actor/'program.py').write_text('sizes = [64, 128, 256, 512, 1024]')
                end = time.time()
                outcome = dict(state='actor_ended',
                                   actor_status='safety_ceiling' if empty_roster and 2 <= k <= 4 else 'done')
                self.vms[name] = None
                self.on_actor_end(row, outcome, end)
                if empty_roster and k <= 4:
                    g = self.groups[group]
                    with g.cond:
                        if len(g.ended) == 4:
                            drained.set()
                claim(folder/'PUBLIC_LOCK.json', dict(outcome=outcome, ended_epoch=end,
                                                      active_seconds=end-started, note_delivered=hook.sent))
            finally:
                ROUTE.reset(scope)
    ctx.attempts = Actors(runtime, ctx.spec, 'fixture')
    before = dict(whole=[], next_block=number, pairs={k: [] for k in c.COMPARISONS})
    result = runner.run(ctx, [number], before=before)
    record, = result['blocks']
    assert record['order'] == list(c.order(number)) and result['whole_blocks'] == [number]
    assert not result['pairs']
    groups = runner.cell.groups_of(root, record)
    for name in plan.PARTS:
        fault = dict(groups, **{name: dict(groups[name], writer=dict(state='unknown'))})
        assert not c.whole(record, fault)
        assert c.pairs_of(record, fault) == []
    claim(root/'TERMINAL.json', dict(failure=None, result=result))
    claim(root/'CLEANUP.json', dict(passed=True, elapsed_seconds=1))
    assert drive.ended(root, cell)['last_block_run']
    with sqlite3.connect(files['luna']) as db:
        for lane, bodies in requests.items():
            for i, body in enumerate(bodies):
                insert(db, f'{lane}/{i}', root.name, lane)
    with sqlite3.connect(files['haiku']) as db:
        for lane in requests:
            if not lane.startswith('writer-'):
                insert(db, lane, root.name, lane)
    out = tmp_path/'review'
    value = review.lock('scripted block', out, {1:root})
    assert len(value['rows']) == 8
    group, = value['groups']
    assert group['writer_replies'] == (2 if has_note else 3)
    assert group['empty_retries'] == (1 if has_note else 2)
    assert group['no_note_reason'] == (None if has_note else 'empty')
    assert group['clean'] and group['haiku_usd'] == pytest.approx(.08)
    assert value['summary']['note_groups'] == int(has_note)
    gid = group['group']
    assert requests['writer-'+gid][0]['reasoning']['effort'] == 'high'
    split_path = root / 'groups' / gid / 'SPLIT.json'
    assert split_path.exists() == has_note
    split = group['split']
    if has_note:
        peers = group['peers']
        assert len(peers) == (0 if empty_roster else 3) and group['source_position'] not in split['in_flight']
        assert plan.draw(cell, gid, split['in_flight']) == {k: split[k] for k in ('order','coin','deliver','withhold')}
        assert all(p['received'] == (p['arm'] == 'deliver') and p['requests_after_ready'] >= 2 for p in peers)
        later = [r for r in value['rows'] if r['id'] not in split['in_flight'] and r['start_epoch'] > split['ready_epoch']]
        assert later and all(r['delivery_request'] == 1 for r in later)
    else:
        assert split is None and group['peers'] == []
    assert all(not r['stop_tool'] and r['audit_passed'] for r in value['rows'])
    assert sum(r['stop_refusals'] for r in value['rows']) == 0
    opts = dict(locks=tmp_path, ledgers=files, data=tmp_path)
    # A different cell with any existing numbered leg must have its own public lock.
    other = next(c2 for c2 in plan.DRIVE_ORDER if c2 != cell)
    missing = tmp_path / plan.run_id(other)
    missing.mkdir()
    with pytest.raises(ValueError, match='Missing locked'):
        analyze.analyze(tmp_path/'results/ANALYSIS', [out], score=lambda *_:pytest.fail('premature score read'), **opts)
    missing.rmdir()
    with pytest.raises(ValueError, match='admission decision'):
        analyze.analyze(tmp_path/'results/ANALYSIS', [out], score=lambda *_:pytest.fail('round still open'), **opts)
    claim(tmp_path/'results'/other/'NOT_STARTED.json', dict(cell=other, reason='Insufficient round budget: hours'))
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    drive.end_unit(cell, 'synthetic single-block ending')
    unknown = split['deliver'][0] if has_note and not empty_roster else ''
    scored = analyze.analyze(tmp_path/'results/ANALYSIS', [out], score=lambda _, r: None if r['id']==unknown else 1,
                             score2=lambda *_:0, **opts)
    assert scored['reading']['round'] == 'incomplete'
    assert scored['reading']['correct'] is scored['reading']['time'] is None
    assert len(scored['grade_agreement']['disagreements']) == 8-int(bool(unknown))
    assert scored['writer']['empty_retried_groups'] == 1
    assert scored['writer']['note_after_retry'] == int(has_note)
    assert scored['grade_agreement']['same_reading']
    row = scored['all_positions'][cell]['split_free']
    assert (row['planned'], row['started'], row['not_started'], row['unknown']) == (192,8,184,int(bool(unknown)))
    if empty_roster:
        assert group['has_note'] and group['in_flight_count'] == 0 and split['in_flight'] == []
        assert scored['public']['summary'][cell]['notes'] == 1 and scored['peers'] == []
    if has_note and not empty_roster:
        assert cell in scored['first_grade']['correctness']['excluded']
        assert all(p['tokens'] > 0 and p['tokens_upper'] >= p['tokens'] for p in scored['peers'])
        corrupt = dict(split, deliver=[])
        split_path.write_text(json.dumps(corrupt))
        with pytest.raises(ValueError, match='seeded draw'):
            review.collect({1:root}, ledgers=files)
    with pytest.raises(FileExistsError):
        analyze.analyze(tmp_path/'results/ANALYSIS', [out], score=lambda *_:pytest.fail(), **opts)
    value['blocks'][0]['order'] = ['new_only']
    (out/review.NAME).write_text(json.dumps(value))
    with pytest.raises(ValueError, match='actual order'):
        analyze.prepare([out], locks=tmp_path, ledgers=files)


@pytest.mark.parametrize('rc', [0, 71])
def test_cleanup_original_exception_and_split_streams(monkeypatch, tmp_path, rc):
    from rsi_share_v33 import tb2
    from rsiagent_return_v3.docker_vm import DockerVM
    from rsiagent_return_v3.transport import InfrastructureFailure
    pos = tmp_path/'positions/b01-sx-a2'
    factory = SimpleNamespace(output=pos, guard=lambda:None, docker=cleanup.Docker(None))
    vm = DockerVM(factory, 'fixture', None, None, 'verifier')
    obj = SimpleNamespace(vm=vm, clone=vm, workspace='/tmp')
    calls = []
    def fake(self, *args, data, **kwargs):
        calls.append(data)
        return subprocess.CompletedProcess([], rc, b'o'*4100, b'e'*4100)
    monkeypatch.setattr(cleanup.Docker.__bases__[0], 'call', fake)
    log = tmp_path/'CLEAN_TMP_FAILURES.jsonl'
    if rc:
        with pytest.raises(InfrastructureFailure, match='^Private verifier temporary cleanup failed$'):
            tb2.RefusingVerifier._run_isolated(obj,'bash','','true',1)
        row, = [json.loads(line) for line in log.read_text().splitlines()]
        assert row['position']==pos.name and row['utc'] and row['exit_code']==rc
        assert row['stdout']=='o'*4000 and row['stderr']=='e'*4000 and len(calls)==1
    else:
        assert tb2.RefusingVerifier._run_isolated(obj,'bash','','true',1).exit_code==0
        assert len(calls)==2 and not log.exists()


def test_interrupted_block_is_not_repeated(tmp_path):
    cell, block = c.CELL_ID, 2
    root = tmp_path/c.run_id()
    files = make_ledgers(tmp_path)
    order = c.order(block)
    # Leave the completed group in an interrupted block.
    claim(root/'blocks/b02/START.json', dict(order=order))
    claim(root/'ABANDONED.json', dict(elapsed_seconds=12, reason='fixture'))
    for mode in order:
        gid = f'b02-{plan.SHORT[mode]}'
        claim(root/'groups'/gid/'GROUP.json', dict(group=gid, mode=dict(name=mode)))
        for n in range(1,9):
            pos=root/'positions'/f'{gid}-a{n}'
            claim(pos/'START.json', {})
            (pos/'RESULT.json').touch()  # Presence only; the contents could not be parsed.
    state = runner.cell.before(2, roots={1:root}, ledgers=files)
    assert state['next_block']==3 and state['whole']==[]
    assert state['pairs']== {}


def test_failure_trace_and_haiku_guard(monkeypatch,tmp_path):
    from rsi_bline_v2_20261118 import haiku_unknown
    assert haiku_unknown.adopted()
    monkeypatch.setattr(c.pilot, 'OUTPUT', tmp_path)
    def fail(*args):
        raise RuntimeError('fixture failure')
    monkeypatch.setattr(runner, 'ladder_run', fail)
    with pytest.raises(RuntimeError, match='fixture failure'):
        campaign.run()
    assert 'raise RuntimeError' in (tmp_path/'FAILURE_TRACE.txt').read_text()
def test_corrective_turn_and_near_limit_input(tmp_path, monkeypatch):
    from dataclasses import replace
    from rsi_share_v33.client import estimate, KnownIncompleteAssessment
    luna = runner.auto.adopt_client(luna_client(tmp_path, Bodies([]), Clock(), c.CELL['effort']))
    turns = defaultdict(list)
    def short_then_ok(**kwargs):
        pos = ROUTE.get()['position']
        body = luna.body(kwargs['system'], kwargs['items'], kwargs['tools'])
        turns[pos].append(body)
        if len(turns[pos]) == 1:
            raise KnownIncompleteAssessment(pos, pos)
        return SimpleNamespace(output=[])
    monkeypatch.setattr(luna, 'refusing', short_then_ok)
    monkeypatch.setattr(luna, 'recover', lambda *_:True)
    # The stop definition alone tips the untrimmed input over the bound.
    tools = definitions('actor')
    items = [responses.message('user', 'x'*50_000)]
    hard = estimate(luna.body('system', items, tools)) + 1
    luna.profile = replace(luna.profile, input_hard_cap=hard)
    from rsi_ours_v1_20261109 import protocol as ours
    import re
    for pos, cls in [('b01-sx-a1', modes.Luna), ('b01-fx-a1', cline_modes.Luna)]:
        with monkeypatch.context() as ref:
            if cls is cline_modes.Luna:
                ref.setattr(ours, 'ATTEMPT', re.compile(ours.ATTEMPT.pattern.replace('sx', 'fx')))
                ref.setattr(modes.sending, 'Luna', cls)
                luna = runner.auto.adopt_client(luna_client(tmp_path, Bodies([]), Clock(), c.CELL['effort']))
                luna.profile = replace(luna.profile, input_hard_cap=hard)
                ref.setattr(luna, 'refusing', short_then_ok)
                ref.setattr(luna, 'recover', lambda *_:True)
            route = ROUTE.set(dict(position=pos, phase='assessment', framework_role='target'))
            try:
                luna.generate(system='system', tools=tools, items=items)
            finally:
                ROUTE.reset(route)
    assert turns['b01-sx-a1'] == turns['b01-fx-a1']
    first, recovery = turns['b01-sx-a1']
    assert first['input'][0] != items[0]
    assert recovery['input'][-1] == responses.message('user', modes.original_protocol.EXAM_RECOVERY_NOTE)
    assert all([t['name'] for t in b['tools']] == ['program', 'done'] for b in (first, recovery))


def test_unknown_haiku_request_ends_only_its_attempt(tmp_path):
    import threading
    from claude_platform_v1.client import ClaudeError
    from opus_hard_screen_v7_20261104.cpa_refusal import CPAError
    from rsi_bline_v2_20261118 import haiku_unknown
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
    ctx, row = Ctx(), dict(id='b01-sx-a3')
    try:
        try:
            raise ClaudeError('unknown', 'haiku-req', 504)
        except ClaudeError as inner:
            raise RuntimeError('checker failed') from inner
    except RuntimeError as exc:
        assert haiku_unknown.unscored(ctx, row, exc) == 'interrupted_unknown'
    record = json.loads((tmp_path / 'b01-sx-a3' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert record['provider'] == 'haiku' and record['request_id'] == 'haiku-req' and not record['scored']
    assert settled == [('b01-sx-a3', 'haiku-req')] and ctx.unknown == ['b01-sx-a3']
    with pytest.raises(ValueError):                       # anything else still stops the leg
        haiku_unknown.unscored(ctx, dict(id='b01-sx-a4'), ValueError('other'))
    with pytest.raises(ClaudeError):                      # a refused Haiku request is not an unknown one
        haiku_unknown.unscored(ctx, dict(id='b01-sx-a4'), ClaudeError('rejected', 'r2', 400))
    luna = CPAError.__new__(CPAError)
    luna.outcome, luna.request_id = 'unknown', 'luna-req'
    assert haiku_unknown.unscored(ctx, dict(id='b01-sx-a5'), luna) == 'interrupted_unknown'
    assert settled[-1] == ('b01-sx-a5', 'luna-req')
    record = json.loads((tmp_path / 'b01-sx-a5' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert 'provider' not in record and 'Luna' in record['reason']


def test_settle_lets_pass_unknown_requests_of_other_attempts_only():
    from rsi_bline_v2_20261118 import haiku_unknown
    def r(provider, state, position, rid='x'):
        return dict(provider=provider, state=state, position=position, id=rid)
    row = dict(id='b01-sx-a2')
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-sx-a5'), row, None)
    assert haiku_unknown.passes(r('luna', 'unknown', 'b01-sx-a5'), row, None)
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-sx-a2', 'lost'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', 'b01-sx-a2', 'mine'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', None), row, None)
    assert not haiku_unknown.passes(r('haiku', 'known_missing_usage', 'b01-sx-a5'), row, None)




def test_real_client_profile_reservations_and_hard_ceiling(tmp_path):
    from claude_platform_v1.client import load_config
    from claude_platform_v1.accounting import BudgetError, Ledger

    assert budget.HAIKU_CONFIG.read_bytes() == (analyze.HERE.parent / 'rsi_eline_v1_20261127/haiku-5-5.toml').read_bytes()
    old = analyze.HERE.parent / 'opus_live_round_v1_20261109' / 'haiku-5-5.toml'
    assert old.read_bytes().replace(b'ceiling_usd = 100.0', b'ceiling_usd = 200.0') == budget.HAIKU_CONFIG.read_bytes()
    assert load_config(old)['budget']['ceiling_usd'] == 100 and budget.HAIKU_BUDGET['ceiling_usd'] == 200
    files = {p: tmp_path / (p + '.sqlite') for p in ('haiku', 'luna')}
    ledger = Ledger(files['haiku'], load_config(old)['budget'])
    ledger.register('history', 'opus', 100., 12, 100, 600, 'fixture')
    ledger.finish(ledger.reserve('history', '/messages', 99.5, 1), 'known', {}, usd=99.5, tokens=1)
    ledger.register('old', 'opus', 3., 12, 100, 600, 'fixture')
    with pytest.raises(BudgetError, match='Cash budget'):
        ledger.reserve('old', '/messages', 1.08, 1)

    # Use the real wrapped constructor and ledger, with no sends and no credentials.
    _, haiku, _ = runner.create_clients(tmp_path, run_id=c.run_id(), effort=c.CELL['effort'],
        limit_seconds=900, limits=c.CELL_LIMITS, deadline=time.time()+600, ledger_paths=files)
    assert haiku.cfg['sha256'] == load_config(budget.HAIKU_CONFIG)['sha256']
    assert haiku.cfg['budget']['ceiling_usd'] == 200 and haiku.prompt_cache
    assert runner.haiku_room(path=files['haiku']) == 99.5
    assert haiku.ledger.reserve(c.run_id(), '/messages', 1.08, 1)
    with sqlite3.connect(files['haiku']) as db:
        assert db.execute('SELECT cash_limit FROM runs WHERE id=?',(c.run_id(),)).fetchone()[0] == c.CELL_HAIKU_USD
    other = Ledger(files['haiku'], budget.HAIKU_BUDGET)
    other.register('other', 'opus', 75., 12, 100, 600, 'fixture')
    other.reserve('other', '/messages', 64.4, 1)
    with pytest.raises(RuntimeError, match='165'):
        runner.haiku_room(path=files['haiku'])
    with pytest.raises(BudgetError, match='Cash budget'):
        haiku.ledger.reserve(c.run_id(), '/messages', 1.08, 1)


def test_fline_known_cuts_and_unknown_streams(tmp_path):
    from luna_incomplete_resend_v1_20261112.test_incomplete_resend import client, ledger, lines
    from luna_resend_v1_20261111 import test_resend as streams
    from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
    position = 'b01-sx-a3'
    path = ledger(tmp_path, [(f'cut{i}', 'known', 'incomplete') for i in range(3)])
    cuts = [KnownIncompleteAssessment(f'cut{i}', position) for i in range(3)]
    luna = client(tmp_path, cuts, path)
    with pytest.raises(KnownIncompleteAssessment):
        luna.refusing(system='fixture', items=[])
    log = tmp_path/'LUNA_INCOMPLETE_RESENDS.jsonl'
    assert [e['resent'] for e in lines(log)] == [True, True, False]
    luna, path = streams.client(tmp_path, [streams.BROKE_LATE]*4)
    token = ROUTE.set(dict(position=position, lane=position))
    try:
        with pytest.raises(CPAError):
            luna.refusing(system='fixture', items=[])
    finally:
        ROUTE.reset(token)
    assert streams.ledger(path)[2] == pytest.approx(1.2)
    assert [e['resent'] for e in streams.log(tmp_path)] == [True, True, True, False]
    counts = review.transport_counts(tmp_path)
    assert counts['LUNA_INCOMPLETE_RESENDS.jsonl']['count'] == 3
    assert counts['LUNA_RESENDS.jsonl']['by'] == [dict(block=1, part='sx', count=4)]

@pytest.mark.parametrize('notes', [
    ['', 'Use sizes 64, 128, 256, 512 and 1024 for the batches.'], ['', '', ''], ['unspecific', '', 'Use sizes 64, 128, 256, 512 and 1024 for the batches.'],
])
def test_empty_writer_replies(tmp_path, notes):
    from . import writer
    from rsi_ours_v1_20261109 import notes as bound
    assert bound.write_note is writer.write_note
    group, rid = 'b01-sx', 'b01-sx-a1'
    actor = tmp_path / 'positions' / rid / 'actor/iter_01'
    actor.mkdir(parents=True)
    (actor/'program.py').write_text('sizes = [64, 128, 256, 512, 1024]')
    inputs = []
    def ask(rt, name, evidence):
        inputs.append(evidence)
        return json.dumps(dict(note=notes[len(inputs)-1])), {}, str(len(inputs))
    result = writer.write_note(SimpleNamespace(root=tmp_path, guard=lambda:None), group, rid,
                               dict(task='fixture', instruction='Synthetic task'), ask=ask)
    root = tmp_path / 'notes' / group
    for k, note in enumerate(notes, 1):
        if not note:
            rejected = json.loads((root / 'writer' / str(k) / 'NOTE_REJECTED.json').read_text())
            assert rejected['reason'] == 'empty note' and rejected['retry'] == (k<3)
            if k < len(notes):
                assert writer.EMPTY_REASON in inputs[k]['previous_reply_rejected']
    if notes[-1]:
        assert result['writer_replies'] == len(inputs) == len(notes)
        assert (root / 'NOTE_LOCK.json').is_file()
    else:
        no_note = json.loads((root / 'NO_NOTE.json').read_text())
        assert result is None and no_note['reason'] == 'empty' and no_note['replies'] == 3


def test_atomic_split_and_withhold_audit(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from . import delivery
    from rsi_ours_v1_20261109.protocol import MODES
    for count in (0, 1, 2, 3, 4, 4, 4, 4):
        gid = 'b01-sx'
        root = tmp_path / str(time.monotonic_ns())
        board = delivery.Board(gid, root)
        ids = [f'{gid}-a{k}' for k in range(2,count+2)]
        group = delivery.Group(SimpleNamespace(root=root), MODES[plan.SPLIT], gid, range(8), board,
                               write=None, stagger=0, tick=.01)
        group.starts = dict.fromkeys([gid+'-a1', *ids], time.time()-1)
        group.source = dict(position=gid+'-a1', epoch=time.time())
        group.ended = {gid+'-a1': group.source}
        group.registered_epoch = time.time()
        group.state = 'waiting'
        group.registered_mono = time.monotonic()
        group.deadline = group.registered_epoch + plan.WAIT_SECONDS
        group.started_before_source = list(group.starts)
        roster = plan.draw(c.CELL_ID, gid, ids)
        gate = threading.Barrier(len(ids)+1)
        stop = threading.Event()
        def reader(rid):
            gate.wait(timeout=5)
            while not stop.is_set():
                assert not (board.view(rid)[0] and rid in roster['withhold'])
            return bool(board.view(rid)[0])
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(reader, rid) for rid in ids]
            gate.wait(timeout=5)
            try:
                board.set(material('fixture', gid, gid+'-a1'))
            finally:
                stop.set()
            assert [f.result() for f in futures] == [rid in roster['deliver'] for rid in ids]
        split = json.loads((root/'SPLIT.json').read_text())
        assert split['in_flight'] == ids and split['ready_epoch'] == board.get()['ready_epoch']
        if roster['withhold']:
            rid = roster['withhold'][0]
            row = dict(id=rid, group=gid, arm='split_free', mode='split_free')
            pos = root / rid
            hook = attempts.Delivery(row, pos, board, time.time(), early=False)
            assert hook.inject('fixture') == 'fixture' and hook.inject('later') == 'later'
            assert not delivery.audit(pos, row, board, MODES['split_free'])['note_delivered']
            log = pos/'DELIVERY.jsonl'
            entries = [json.loads(line) for line in log.read_text().splitlines()]
            entries[-1]['visible_note_hashes'] = [board.get()['sha256']]
            log.write_text('\n'.join(map(json.dumps, entries)))
            with pytest.raises(RuntimeError):
                delivery.audit(pos, row, board, MODES['split_free'])

def test_memory_monitor_owns_only_this_legs_stalls(monkeypatch):
    from task_limit_stall_v1_20261126 import test_stall as samples
    prefix = 'rsi-' + c.run_id() + '-'
    monkeypatch.setattr(samples.live, 'PREFIX', prefix)
    def container(hits, name):
        return samples.row(name=name, hits=hits)
    def replay(name):
        # Each trace represents a separate leg with its own 60-second history.
        monkeypatch.setattr(runner.limit_stall, 'STALL', runner.limit_stall.Stall())
        return samples.read([samples.sample(t, psi, [container(hits, name)])
                             for t, psi, hits in [(0,0,0),(5,.3,100),(10,5.29,100)]], samples.live.Policy())
    assert runner.limit_stall.adopted()
    own = replay(prefix+'target-1')
    assert own[-1][0] == 'ok' and own[-1][2]['task_limit_stall']['full_avg10'] == 5.29
    assert replay('another-run-target-1')[-1][0] == 'pause'

def test_public_review_of_interrupted_publication(tmp_path):
    from . import evidence
    gid, peer = 'b01-sx', 'b01-sx-a2'
    root = tmp_path / c.run_id()
    files = make_ledgers(tmp_path)
    claim(root/'blocks/b01/START.json', dict(order=['split_free']))
    claim(root/'ABANDONED.json', dict(elapsed_seconds=8))
    from rsiagent_return_v3.records import event
    event(root/'SCHEDULE.jsonl', 'group_start', group=gid, mode='split_free', block=1, epoch=1)
    split = dict(schema='rsi-gline/1-split', cell=c.CELL_ID, group=gid, utc='fixture', ready_epoch=5,
                 starts={peer:1}, in_flight=[peer], seed_label=plan.seed_label(c.CELL_ID,gid),
                 **plan.draw(c.CELL_ID,gid,[peer]))
    claim(root/'groups'/gid/'SPLIT.json', split)
    with pytest.raises(ValueError, match='missing barrier'):
        review.collect({1:root}, ledgers=files)


def test_unoffered_item_ends_only_its_attempt(tmp_path, monkeypatch):
    from unoffered_item_ending_v1_20261127.test_ending import IMAGE, CALL
    backend, http = actor_backend(tmp_path, monkeypatch, [[IMAGE, CALL]], 'b05-sx-a1')
    fix = runner.unoffered
    assert fix.adopted()
    calls = []

    class Attempts:
        boards, modes, vms = {'b05-sx': None}, {'b05-sx': None}, {'b05-sx-a1': 'vm'}

        def __call__(self, row):
            (tmp_path / row['id']).mkdir(parents=True)
            (tmp_path / row['id'] / 'PUBLIC_LOCK.json').write_text('{}')
            (tmp_path / row['id'] / 'DELIVERY.jsonl').write_text('')
            from core.actor import build_system
            from rsi_share_v33 import lanes
            with lanes.scope(lanes.Lane(row['id'], backend.chat), 'assessment', row['id'], 1):
                backend.chat('rsi/target', build_system(attempts.configure_actor(900)), 'Synthetic task')

    class Ctx:
        tally, schedule, attempts = threading.Lock(), tmp_path / 'SCHEDULE.jsonl', Attempts()
        runtime = SimpleNamespace(root=tmp_path)

        def position(self, row):
            return tmp_path / row['id']

        def settle(self, row, lost=None):
            calls.append(('settle', row['id'], lost))

        def grade(self, vm, folder, lock):
            calls.append(('grade', folder.name))
            return dict(rewards=dict(reward=0))

        def stopping(self, exc):
            return False

        def close(self, row):
            calls.append(('close', row['id']))

    monkeypatch.setattr(campaign.delivery, 'audit', lambda *a: dict(audit_passed=True))
    row = dict(id='b05-sx-a1', group='b05-sx', mode=plan.SPLIT, k=1)
    assert campaign.attempt(Ctx(), row) == 'interrupted_known'
    record = json.loads((tmp_path / 'b05-sx-a1' / 'INTERRUPTED_KNOWN.json').read_text())
    assert record['kind'] == fix.KIND and record['reason'] == fix.REASON and record['scored'] is True
    assert len(http.bodies) == 1 and [t['name'] for t in http.bodies[0]['tools']] == ['program', 'done']
    assert record['request_ids'] == [backend.last_request_id.get()] and record['item_types'] == ['function_call', 'image_generation_call']
    assert calls == [('settle', 'b05-sx-a1', None), ('grade', 'grading'), ('grade', 'grading2'), ('close', 'b05-sx-a1')]
    result = json.loads((tmp_path / 'b05-sx-a1' / 'RESULT.json').read_text())
    assert result['state'] == 'scored' and result['ending'] == 'interrupted_known'
    kinds = [json.loads(line)['kind'] for line in (tmp_path / 'SCHEDULE.jsonl').read_text().splitlines()]
    assert kinds == [fix.KIND, 'graded', 'position_scored']


def test_checker_request_body_uses_shared_profile_and_cache(tmp_path, monkeypatch):
    from claude_platform_v2.client import ClaudeClient
    from haiku_cache_v1_20261110 import MARK
    from rsi_original_v1_20261109.routing import provider_of

    assert provider_of('rsi/target') == 'luna' and provider_of('rsi/verifier') == 'haiku'
    fields = dict(run_id=c.run_id(), effort='low', limit_seconds=900, limits=c.CELL_LIMITS,
                  deadline=time.time()+600, ledger_paths={p:tmp_path/(p+'.sqlite') for p in ('haiku','luna')})
    _, haiku, _ = runner.create_clients(tmp_path, **fields)
    sent = {}
    class Captured(Exception):
        pass
    def capture(self, path, body, **kwargs):
        sent[path] = body
        if path == '/messages/count_tokens':
            return 3
        raise Captured
    monkeypatch.setattr(ClaudeClient, '_request', capture)
    messages = [dict(role='user', content='synthetic verification')]
    tools = [dict(name='verify', description='fixture', input_schema=dict(type='object'))]
    with pytest.raises(Captured):
        haiku.generate(system='checker', messages=messages, tools=tools)
    count = sent['/messages/count_tokens']
    assert count['tools'] == tools and count['output_config'] == {'effort':'high'}
    assert count['messages'] == messages and 'cache_control' not in count
    body = sent['/messages']
    assert body['cache_control'] == MARK and body['system'] == [dict(type='text', text='checker', cache_control=MARK)]
    assert body['tools'] == tools and body['output_config'] == count['output_config']


def actor_backend(tmp_path, monkeypatch, outputs, position):
    from opus_hybrid_calibration_20261102.transport import Luna as ActorBackend
    # Adopt the same reply handling as create_clients, keeping its log and all calls local.
    monkeypatch.setitem(runner.auto.STATE, 'log', None)
    monkeypatch.setattr(runner.auto.cpa.Backend, 'chat', runner.auto.cpa.Backend.chat)
    runner.auto.adopt_backend(tmp_path / 'no_call.jsonl')
    http = Bodies([ReplyStream(items) for items in outputs])
    client = runner.auto.adopt_client(luna_client(tmp_path, http, Clock(), c.CELL['effort']))
    assert isinstance(client, modes.Luna)
    backend = ActorBackend(tmp_path / 'backend', client=client, run_id='fixture',
                           lane=position, budget_usd=2, max_requests=40, max_tokens=30_000_000, max_seconds=900)
    return backend, http


def test_sx_system_tools_and_no_action_prompt(tmp_path, monkeypatch):
    import re
    from core.actor import build_system, NUDGE
    from rsi_share_v33 import lanes
    pos = 'b02-sx-a2'
    message = dict(type='message', role='assistant', content=[dict(type='output_text', text='Working.')])
    backend, http = actor_backend(tmp_path, monkeypatch, [[message], [call('done', dict(checks=[]))]], pos)
    system = build_system(attempts.configure_actor(900))
    with lanes.scope(lanes.Lane(pos, backend.chat), 'assessment', pos, 1):
        first = backend.chat('rsi/target', system, 'Synthetic task')
        backend.chat('rsi/target', system, NUDGE, history=[
            dict(role='user', content='Synthetic task'), dict(role='assistant', content=first)])
    assert len(http.bodies) == 2 and first == 'Working.'
    for body in http.bodies:
        assert body['instructions'] and [t['name'] for t in body['tools']] == ['program', 'done']
        assert not re.search(r'\b(stop)\b', json.dumps(body), re.IGNORECASE)
    assert 'program' in str(http.bodies[-1]['input'][-1])
    assert 'stop' not in modes.original_protocol.EXAM_RECOVERY_NOTE.lower()


def test_interrupted_after_draw_retains_public_and_scored_fault_table(tmp_path, monkeypatch, fixture_locks):
    from rsiagent_return_v3.records import event
    from . import evidence
    cell, gid = c.CELL_ID, 'b01-sx'
    source, peer = gid+'-a1', gid+'-a2'
    root = tmp_path / c.run_id()
    files = make_ledgers(tmp_path)
    monkeypatch.setattr(c, 'HERE', tmp_path)
    digest = analyze.digest(write_lock.write())
    claim(root/'WORK_START.json', dict(lock_sha256=digest))
    claim(root/'blocks/b01/START.json', dict(order=[plan.SPLIT]))
    claim(root/'ABANDONED.json', dict(elapsed_seconds=8))
    schedule = root/'SCHEDULE.jsonl'
    event(schedule, 'group_start', group=gid, mode=plan.SPLIT, block=1, epoch=1)
    for rid in (source, peer):
        event(schedule, 'position_start', group=gid, position=rid, epoch=1)
        claim(root/'positions'/rid/'START.json', dict(epoch=1))
    event(schedule, 'barrier_start', group=gid, source=source, source_epoch=2, registered_epoch=3, deadline=63, epoch=3)
    # The draw has been sealed just before the interruption. No GROUP or release record exists yet.
    draw = plan.draw(cell, gid, [peer])
    split = dict(schema='rsi-gline/1-split', cell=cell, group=gid, utc='fixture', ready_epoch=5,
                 source_epoch=2, registered_epoch=3, starts={peer:1}, in_flight=[peer],
                 seed_label=plan.seed_label(cell,gid), **draw)
    claim(root/'groups'/gid/'SPLIT.json', split)
    claim(root/'TERMINAL.json', dict(failure=dict(detail='unrecoverable after draw')))
    claim(root/'CLEANUP.json', dict(passed=True, elapsed_seconds=8))
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    drive.end_unit(cell, 'synthetic unrecoverable interruption')
    out = tmp_path/'review'
    monkeypatch.setattr(budget, 'LEDGERS', files)
    value = review.lock('fixture after draw', out, {1:root})
    group, = value['groups']
    assert not group['clean'] and group['in_flight_count'] == 1 and not group['has_note']
    fault, = evidence.summary(value)['unclean_peers']
    assert fault['id'] == peer and fault['arm'] == ('deliver' if peer in draw['deliver'] else 'withhold')
    assert fault['ending'] is None
    other = next(unit for unit in plan.DRIVE_ORDER if unit != cell)
    claim(tmp_path/'results'/other/'NOT_STARTED.json', dict(cell=other, reason='Insufficient round budget: hours'))
    report = analyze.analyze(tmp_path/'results/ANALYSIS', [out], locks=tmp_path, ledgers=files, data=tmp_path,
                             score=lambda *_: 1, score2=lambda *_: 0)
    assert report['unclean_peers'] == [dict(fault, cell=cell, score=1)]
    assert sum(row['deliver_n']+row['withhold_n'] for row in report['first_grade']['time']['per_cell'].values()) == 0


def test_public_checker_and_proxy_fault_counts(tmp_path, monkeypatch):
    from rsiagent_return_v3.records import event
    cell=c.CELL_ID
    root=tmp_path/c.run_id()
    files=make_ledgers(tmp_path)
    gid='b01-sx'
    claim(root/'blocks/b01/START.json',dict(order=[plan.SPLIT]))
    event(root/'SCHEDULE.jsonl','group_start',group=gid,mode=plan.SPLIT,block=1,epoch=1)
    for kind,rid in [('cap_truncation','1'),('cap_truncation','1'),('cap_truncation','2'),
                     ('cap_truncation_exhausted',None)]:
        event(root/'transport/CAP_TRUNCATIONS.jsonl',kind,position=gid+'-a1',request_id=rid,attempt=1)
    event(root/'transport/CPA_REFUSALS.jsonl','cpa_refusal',request_id='r',message='auth_unavailable',
          position='writer-'+gid,wait_seconds=12,elapsed_seconds=.3)
    rejection=dict(reason='note exceeds 2000 characters',request_id='w')
    claim(root/'notes'/gid/'writer/1/NOTE_REJECTED.json',rejection)
    public=review.collect({1:root},ledgers=files)
    group,=public['groups']
    assert group['checker_cuts']==public['processes'][0]['checker_cuts']==dict(replies=2,log_lines=4)
    refusal,=group['faults']
    assert refusal['position']=='writer-'+gid and refusal['utc'] and refusal['wait_seconds']==12
    assert group['writer_rejections']==[rejection]


def test_memory_evidence_is_scoped_to_owned_positions(tmp_path):
    from rsiagent_return_v3.records import event
    rid='b01-sh-a1'
    event(tmp_path/'positions'/rid/'CONTAINERS.jsonl','lease',role='target',name='owned')
    path=tmp_path/'PRESSURE_EVENTS.jsonl'
    def frame(name,counter):
        event(path,'pressure',frame=dict(guest=dict(containers=[dict(name=name,**{'memory.events':counter})])))
    frame('foreign',dict(oom_kill=1))
    assert review.memory_faults(tmp_path,[dict(id=rid)])=={}
    frame('owned',dict(max=3))
    frame('owned',dict(oom_kill=1))
    assert review.memory_faults(tmp_path,[dict(id=rid)])=={'b01-sh':{'task container OOM','task container reached memory limit'}}


@pytest.mark.parametrize('owner', ['owned', 'foreign'])
def test_hard_stop_owner_comes_from_first_hard_sample(tmp_path, owner):
    from rsiagent_return_v3.records import event
    from . import screen
    rid = 'b01-sh-a1'
    event(tmp_path/'positions'/rid/'CONTAINERS.jsonl', 'lease', role='target', name='owned')
    reason = 'new_guest_OOM,new_container_OOM'
    event(tmp_path/'PRESSURE_EVENTS.jsonl', 'pressure', state=dict(mode='ok'),
          frame=dict(guest=dict(containers=[dict(id='earlier', name='owned', **{'memory.events': dict(max=1)})])))
    for name in (owner, 'owned'):
        guest = dict(id='container-id', name=name, **{'memory.events': {}})
        event(tmp_path/'PRESSURE_EVENTS.jsonl', 'pressure', state=dict(mode='hard', reason=reason),
              frame=dict(guest=dict(containers=[guest]), task_cgroup_oom=dict(container_ids=[guest['id']])))
    faults, groups = review.memory_evidence(tmp_path, [dict(id=rid)])
    assert faults['b01-sh'] == {'task container reached memory limit'}
    data = dict(groups=[dict(group='b01-sh', reasons=['missing GROUP.json'], task_faults=sorted(faults['b01-sh']))], processes=[
        dict(failure='Pressure hard stop: '+reason, pressure=reason, pressure_groups=groups)])
    if owner == 'owned':
        assert screen.classify(data)[0] == 'task'
    else:
        with pytest.raises(RuntimeError, match='Unknown public fault'):
            screen.classify(data)


def test_public_unit_cap_requires_evidence_of_exhaustion():
    assert review.cell_limit_stop(dict(result=dict(not_started=[3]))) == 'next block did not fit remaining clock'
    detail = 'Combined request/token/cost budget exhausted, including reservations'
    assert review.cell_limit_stop(dict(failure=dict(type='BudgetError', detail=detail))) == detail
    cash = 'Cash budget cannot admit this request including in-flight/unknown risk'
    assert review.cell_limit_stop(dict(failure=dict(type='BudgetError', detail=cash))) == cash
    assert review.cell_limit_stop(dict(failure=dict(type='BudgetError', detail='Invalid reservation'))) is None


@pytest.mark.parametrize('elapsed,unassigned,passes', [(4200, 0, True), (4201, 0, False), (4200, .02, False)])
def test_scheduler_seconds_and_process_ledger_reach_screen_gate(tmp_path, monkeypatch, elapsed, unassigned, passes):
    from concurrent.futures import Future
    from . import delivery, records, scheduler, screen
    from .test_barrier import Clock as GroupClock
    from rsi_ours_v1_20261109 import protocol as ours

    cell = 'gs-low-cmhc-1'
    monkeypatch.setattr(c, 'CELL_ID', cell)
    root = tmp_path/plan.run_id(cell)
    clock = GroupClock()
    monkeypatch.setattr(scheduler, 'time', clock)
    board = delivery.Board
    monkeypatch.setattr(delivery, 'Board', lambda *args: board(*args, clock=clock.time))
    rt = SimpleNamespace(root=root, guard=lambda: None)
    actors = SimpleNamespace(boards={}, modes={}, groups={})
    mode = ours.MODES[plan.HOLD]
    rows = ours.rows(1, mode.name, 'fixture', 1)
    def launch_row(row):
        folder = root/'positions'/row['id']
        records.once(folder/'START.json', dict(epoch=clock.time()))
        if row['k'] == 8:
            clock.set(100 + elapsed)
        outcome = dict(actor_status='safety_ceiling')
        actors.groups[row['group']].on_end(row, outcome, clock.time())
        records.once(folder/'PUBLIC_LOCK.json', dict(outcome=outcome, ended_epoch=clock.time()))
        future = Future()
        future.set_result(None)
        return future
    scheduler.run_group(rt, mode, rows, actors, launch=launch_row, write=None, stagger=0)
    gid = rows[0]['group']
    files = make_ledgers(tmp_path)
    with sqlite3.connect(files['haiku']) as db:
        insert(db, 'known', root.name, rows[0]['id'])
        db.execute("UPDATE calls SET estimated_usd=.39 WHERE id='known'")
        if unassigned:
            insert(db, 'unassigned', root.name, None, state='pending')
            db.execute("UPDATE calls SET reserved_usd=? WHERE id='unassigned'", (unassigned,))
    public = review.collect({1: root}, ledgers=files)
    group, = public['groups']
    gate = screen.gates(public, {}, {}, 1800, 'clean')
    assert gate['seconds'] == group['seconds'] == records.read(root/'groups'/gid/'GROUP.json')['seconds'] == elapsed
    assert gate['haiku_usd'] == .39 and gate['process_haiku_usd'] == pytest.approx(.39 + unassigned)
    assert gate['gates'][4] is passes


def test_collect_links_oom_to_the_position_missing_its_public_lock(tmp_path, monkeypatch):
    from . import records, screen
    from rsiagent_return_v3.records import event
    cell = 'gs-low-cmhc-1'
    monkeypatch.setattr(c, 'CELL_ID', cell)
    monkeypatch.setattr(c, 'order', lambda _: (plan.HOLD,))
    root = tmp_path/plan.run_id(cell)
    gid = 'b01-sh'
    records.once(root/'TERMINAL.json', dict(result={}))
    records.once(root/'CLEANUP.json', dict(passed=True, elapsed_seconds=10))
    records.once(root/'blocks/b01/START.json', dict(order=[plan.HOLD]))
    event(root/'SCHEDULE.jsonl', 'group_start', group=gid, mode=plan.HOLD, block=1, epoch=1)
    events = root/'PRESSURE_EVENTS.jsonl'
    files = make_ledgers(tmp_path)
    for k in range(1, 3):
        rid = f'{gid}-a{k}'
        pos = root/'positions'/rid
        records.once(pos/'START.json', dict(epoch=k))
        event(pos/'CONTAINERS.jsonl', 'lease', role='actor', name=rid)
        event(root/'SCHEDULE.jsonl', 'position_start', group=gid, position=rid, epoch=k)
        if k == 1:
            records.once(pos/'PUBLIC_LOCK.json', dict(ended_epoch=3, outcome={}))
    def memory(k, **counters):
        guest = dict(name=f'{gid}-a{k}', **{'memory.events': counters})
        event(events, 'pressure', state=dict(mode='ok'), frame=dict(guest=dict(containers=[guest])))
    memory(1, oom_kill=1)
    memory(2, max=10)
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(review.collect({1: root}, ledgers=files))
    memory(2, oom_kill=1)
    public = review.collect({1: root}, ledgers=files)
    assert screen.classify(public)[0] == 'task'
    assert 'task container OOM' in public['rows'][1]['position_faults']

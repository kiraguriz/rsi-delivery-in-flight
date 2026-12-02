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
from . import budget, drive, launch, plan, write_lock, analyze

# Exercise both arms in the scripted block, using only public fixture metadata.
with patch.dict(os.environ, CLINE_CELL='d1-medium-lste'), patch.object(tasks, 'task', return_value=dict(
        task='large-scale-text-editing', image='fixture', agent_seconds=900, target_inputs=())):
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
from opus_live_round_v1_20261109.writer import generate as write_request
from rsiagent_return_v3.records import claim

c = runner.c


@pytest.fixture(autouse=True)
def bound_cell(monkeypatch):
    monkeypatch.setenv('CLINE_CELL', c.CELL_ID)
    monkeypatch.setattr(c.pilot, 'task', lambda name=None: c.SPEC)


@pytest.mark.parametrize(('cell','task','effort','kind','order','folder'), [
    ('d1-none-kvgrpc', 'kv-store-grpc', 'none', 'unused', 'BBBAAAAB', 'continuous-memory-v1/tasks/kv-store-grpc'),
    ('d1-low-chess', 'chess-best-move', 'low', 'unused', 'BBBAABAA', 'cline-v1-tasks/chess-best-move'),
    ('d1-low-eig', 'largest-eigenval', 'low', 'seen', 'BAABAB', 'tb2-screen15-preparation/tasks/largest-eigenval'),
    ('d1-medium-lste', 'large-scale-text-editing', 'medium', 'seen', 'AABABB', 'cline-v1-tasks/large-scale-text-editing'),
])
def test_points_and_orders(cell, task, effort, kind, order, folder):
    assert plan.DRIVE_ORDER == ('d1-none-kvgrpc','d1-low-chess','d1-low-eig','d1-medium-lste')
    assert plan.POINTS[cell] == dict(task=task, effort=effort, kind=kind, blocks=len(order), folder=folder,
                                     seed=2026112601 + plan.DRIVE_ORDER.index(cell))
    assert plan.schedule(cell) == tuple(plan.PARTS if first == 'A' else plan.PARTS[::-1] for first in order)
    assert plan.run_id(cell, 2) == f'rsi-dline1-{cell}-2'


@pytest.mark.parametrize('cell', plan.DRIVE_ORDER)
def test_fresh_interpreter_preflight(cell, tmp_path):
    # Bind exactly one real runner per process. Give its task accessor only fixture metadata,
    # its checks only fake ledgers, and its git-freeze check a simulated clean tree.
    code = """
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
from rsi_dline_v1_20261125.test_analysis import fixture_lock_open
from rsi_dline_v1_20261125 import budget, plan, write_lock
from rsi_bline_v1_20261114 import tasks
from rsi_bline_v2_20261118.test_analysis import make_ledgers
import os
cell = os.environ['CLINE_CELL']
root = Path(sys.argv[1])
budget.OUT_ROOT = root
Path.open = fixture_lock_open(root)
budget.LEDGERS = make_ledgers(root)
tasks.BASE = root
name = plan.POINTS[cell]['task']
rel = plan.POINTS[cell]['folder']
if rel:
    folder = root / rel
    folder.mkdir(parents=True)
    (folder / 'task.toml').write_text('[agent]\\ntimeout_sec=900\\n[verifier]\\ntimeout_sec=900\\n'
                                      '[environment]\\ncpus=1\\nmemory="2G"\\ndocker_image="fixture"\\n')
    (folder / 'instruction.md').write_text('Public synthetic instruction')
if cell == plan.DRIVE_ORDER[0]:
    del os.environ['CLINE_CELL']  # Exercise the default through the same binding path.
from rsi_dline_v1_20261125 import protocol as cfg
import writer_concrete_v3_20261124 as writer
assert writer.active() and cfg.lock()['writer_check'] == writer.RULE
from rsi_dline_v1_20261125 import runner
cfg = runner.c
assert cfg.pilot.IMAGE == cfg.pilot.live.IMAGE  # shared technical marker uses its pinned image ID
assert cfg.pilot.EFFORT_GATE[0][2] == cfg.CELL['effort']
assert cfg.CELL_ID == cell and cfg.original.effort_check(cfg.CELL['effort']) == cfg.CELL['effort']
assert ('none' in cfg.original.EFFORTS) == (cfg.CELL['effort'] == 'none')
assert (cfg.CELL['effort'] == 'none') == any('effort none' in f['what'] for f in runner.fixes.of(cell, 1))
assert {'writer_concrete_v2_20261115', writer.__name__} <= set(runner.PACKAGES)
# Run only the real leg-header path with no blocks left and no environment preparation.
ctx = SimpleNamespace(runtime=SimpleNamespace(root=root), spec={})
with patch.object(runner.campaign, 'prepare'):
    runner.run(ctx, [], before=dict(next_block=cfg.BLOCKS_MAX + 1, whole=[], pairs={}))
leg = json.loads((root / 'LEG.json').read_text())
fix, = [f for f in leg['fixes'] if f['package'] == writer.__name__]
assert all(record in leg['fixes'] for record in cfg.lock()['fixes'])
assert leg['kind'] == cfg.CELL['kind'] and leg['blocks_max'] == cfg.BLOCKS
assert leg['drive_order'] == list(plan.DRIVE_ORDER) and leg['schedule'] == list(map(list, cfg.SCHEDULE))
assert leg['judgment'] == cfg.lock()['judgment'] and leg['predictions'] == cfg.lock()['predictions']
assert leg['cell_id'] == cell and leg['leg'] == fix['cells'][cell] == 1
assert fix['date'] == '2026-11-24' and 'backslashes' in fix['what']
assert all(s in fix['why'] for s in ('rsi-cline2-cq-medium-lste-1', 'b01-nw', 'three', '2 specifics'))
assert cfg.lock()['actor_efforts'] == list(cfg.original.EFFORTS)
assert runner.ledger_wait.adopted()
fix, = [f for f in runner.fixes.of(cell, 1) if f['package'] == runner.ledger_wait.__name__]
assert fix['cells'][cell] == 1
cfg.HERE = root
cfg.pilot.LEDGERS = budget.LEDGERS
lock = write_lock.write()
assert cfg.lock()['schema'] == 'rsi-dline/1-lock'
assert cfg.lock()['block']['order'] == [list(o) for o in plan.schedule(cell)]
assert cfg.lock()['block_worst_seconds'] == len(cfg.PARTS) * 3300
assert set(cfg.COMPARISONS) == {'stop'}
assert cfg.CELL_WORK_SECONDS == cfg.BLOCKS * cfg.BLOCK_WORST_SECONDS
assert cfg.CELL_CLOCK_SECONDS == cfg.CELL_WORK_SECONDS + 1800
assert cfg.lock()['budget_pending'] is False
try:
    write_lock.write()
except FileExistsError:
    pass
else:
    raise AssertionError('lock overwritten')
with patch.object(runner.subprocess, 'check_output', side_effect=['', 'fixture']):
    result = runner.ladder.check()
assert result['commit']=='fixture' and result['leg_limits']==cfg.CELL_LIMITS
assert result['leg_work_seconds']+cfg.pilot.CLEANUP_SECONDS == cfg.CELL_CLOCK_SECONDS
"""
    result = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)], cwd=launch.HERE.parent,
                            env=launch.environment(cell, 1), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('entry', ['write_lock', 'runner', 'drive', 'review', 'launch'])
def test_old_cells_refused_by_entry_points(entry, tmp_path):
    code = """
import os, runpy, sys
from pathlib import Path
from unittest.mock import patch
from rsi_cline_v2_20261124 import plan as v2
from rsi_cline_v3_20261124 import plan as v3
from rsi_cline_v4_20261124 import plan as v4
from rsi_dline_v1_20261125 import budget, plan
from rsi_bline_v1_20261114 import tasks

root, entry = sys.argv[1:]
budget.OUT_ROOT = Path(root)
args = {'write_lock': [], 'runner': ['--check'], 'review': ['--lock', '--out', root, '--comment', 'fixture'],
        'launch': ['--authorization', 'unused']}
module = 'rsi_dline_v1_20261125.' + entry
with patch.object(tasks, 'task', side_effect=AssertionError('unexpected task access')), \
     patch('subprocess.Popen', side_effect=AssertionError('unexpected child process')):
    for name in sorted(set(v2.POINTS) | set(v3.POINTS) | set(v4.POINTS)):
        os.environ['CLINE_CELL'] = name
        sys.argv = [module, *args.get(entry, [plan.DRIVE_ORDER[0], name])]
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
                    assert luna.recovery_note(route) == modes.sending.frozen.RECOVERY_NOTE
                luna.generate(system='system', items=[responses.message('user', 'identical input')],
                              tools=None if writer else definitions('actor'), cache_key=cache_key)
            finally:
                ROUTE.reset(token)
    assert http.bodies[0] == http.bodies[2]
    for body in http.bodies[::2]:
        assert [t['name'] for t in body['tools']] == ['program', 'done', 'stop']
        assert body['reasoning']['effort'] == c.CELL['effort'] and body['tool_choice'] == 'auto'
        assert body['prompt_cache_key'] == cache_key
    assert all(b == http.bodies[1] and b['reasoning']['effort'] == 'high' for b in http.bodies[1::2])


def test_block_through_analysis(tmp_path, monkeypatch, fixture_locks):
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
        return SimpleNamespace(output=[dict(type='function_call', name=name, arguments='{}')],
                               text='fixture note', receipt={}, request_id='fixture')
    monkeypatch.setattr(luna, 'refusing', refusing)
    runtime = SimpleNamespace(root=root, guard=lambda: None, luna=luna)
    def write(rt, group, source):
        text, _, _ = write_request(rt, group, {})
        return material(text, group, source)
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
                if k != 1:
                    g = self.groups[group]
                    with g.cond:
                        assert g.cond.wait_for(lambda: g.writer_outcome is not None, timeout=10)
                    ask()
                end = time.time()
                outcome = dict(state='actor_ended', actor_status='done')
                self.vms[name] = None
                self.on_actor_end(row, outcome, end)
                claim(folder/'PUBLIC_LOCK.json', dict(outcome=outcome, ended_epoch=end,
                                                      active_seconds=end-started, note_delivered=hook.sent))
            finally:
                ROUTE.reset(scope)
    ctx.attempts = Actors(runtime, ctx.spec, 'fixture')
    before = dict(whole=[], next_block=number, pairs={k: [] for k in c.COMPARISONS})
    result = runner.run(ctx, [number], before=before)
    record, = result['blocks']
    assert record['order'] == list(c.order(number)) and result['whole_blocks'] == [number]
    assert result['pairs'] == dict(stop=[number])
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
    assert len(value['rows']) == 16
    for g in value['groups']:
        mode = g['mode']
        assert g['haiku_usd'] == pytest.approx(.08) and g['total_usd'] > .08
        assert requests['writer-'+g['group']][0]['reasoning']['effort'] == 'high'
        peers = g['peers_at_ready']
        assert len(peers) >= 3 and all(p['ending']=='submitted' and p['seconds_after_ready'] >= 0 for p in peers)
        assert all(p['received'] == (mode == plan.FINISH) for p in peers)
        rows = [r for r in value['rows'] if r['mode']==mode]
        assert sum(r['stop_refusals'] for r in rows) == 1
        assert any(r['start_epoch'] >= g['note_ready_epoch'] for r in rows)
        for r in rows:
            assert r['stop_tool']
            assert all(any(t['name']=='stop' for t in b['tools']) == r['stop_tool'] for b in requests[r['id']])
            if r['start_epoch'] >= g['note_ready_epoch']:
                assert r['delivery_request'] == 1
            elif mode == plan.NEW:
                assert r['note_delivered'] is False
    opts = dict(locks=tmp_path, ledgers=files, data=tmp_path)
    scored = analyze.analyze(tmp_path/'out', [out], score=lambda *_:1, score2=lambda _, r:int(r['part'] != 'of'), **opts)
    assert scored['first_grade']['reading']=='incomplete'
    assert len(scored['grade_agreement']['disagreements'])==8
    assert scored['first_grade']['first']['pairs']==1
    assert all(s['planned']==48 and s['started']==8 and s['successes']==8 and s['not_started']==40
               for s in scored['all_positions'][cell].values())
    assert scored['peers'][cell][plan.NEW]['received']==0 and scored['peers'][cell][plan.FINISH]['received']>=3
    assert scored['second_grade']['first']['effect']==-8
    with pytest.raises(FileExistsError):
        analyze.analyze(tmp_path/'out', [out], score=lambda *_:pytest.fail(), **opts)
    # Bad frozen order must fail before the callback can open any score.
    value['blocks'][0]['order'].reverse()
    (out/review.NAME).write_text(json.dumps(value))
    with pytest.raises(ValueError, match='actual order'):
        analyze.analyze(tmp_path/'invalid', [out], score=lambda *_:pytest.fail(), **opts)


@pytest.mark.parametrize('rc', [0, 71])
def test_cleanup_original_exception_and_split_streams(monkeypatch, tmp_path, rc):
    from rsi_share_v33 import tb2
    from rsiagent_return_v3.docker_vm import DockerVM
    from rsiagent_return_v3.transport import InfrastructureFailure
    pos = tmp_path/'positions/b01-of-a2'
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


def test_interrupted_block_pair_survives_resume(tmp_path):
    cell, block = c.CELL_ID, 2
    root = tmp_path/c.run_id()
    files = make_ledgers(tmp_path)
    order = c.order(block)
    # Leave both completed groups in an interrupted block.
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
    assert state['pairs']=={k: [block] if set(pair)<=set(order) else [] for k,pair in plan.PAIRS.items()}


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
    for pos in ('b01-of-a1','b01-nw-a1'):
        route = ROUTE.set(dict(position=pos, phase='assessment', framework_role='target'))
        try:
            luna.generate(system='system', tools=tools, items=items)
        finally:
            ROUTE.reset(route)
    assert turns['b01-of-a1'] == turns['b01-nw-a1']
    assert len(turns['b01-of-a1']) == 2 and turns['b01-of-a1'][0]['input'][0] != items[0]
    assert turns['b01-of-a1'][1]['input'][-1] == responses.message('user', modes.sending.frozen.RECOVERY_NOTE)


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
    ctx, row = Ctx(), dict(id='b01-nw-a3')
    try:
        try:
            raise ClaudeError('unknown', 'haiku-req', 504)
        except ClaudeError as inner:
            raise RuntimeError('checker failed') from inner
    except RuntimeError as exc:
        assert haiku_unknown.unscored(ctx, row, exc) == 'interrupted_unknown'
    record = json.loads((tmp_path / 'b01-nw-a3' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert record['provider'] == 'haiku' and record['request_id'] == 'haiku-req' and not record['scored']
    assert settled == [('b01-nw-a3', 'haiku-req')] and ctx.unknown == ['b01-nw-a3']
    with pytest.raises(ValueError):                       # anything else still stops the leg
        haiku_unknown.unscored(ctx, dict(id='b01-nw-a4'), ValueError('other'))
    with pytest.raises(ClaudeError):                      # a refused Haiku request is not an unknown one
        haiku_unknown.unscored(ctx, dict(id='b01-nw-a4'), ClaudeError('rejected', 'r2', 400))
    luna = CPAError.__new__(CPAError)
    luna.outcome, luna.request_id = 'unknown', 'luna-req'
    assert haiku_unknown.unscored(ctx, dict(id='b01-nw-a5'), luna) == 'interrupted_unknown'
    assert settled[-1] == ('b01-nw-a5', 'luna-req')
    record = json.loads((tmp_path / 'b01-nw-a5' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert 'provider' not in record and 'Luna' in record['reason']


def test_settle_lets_pass_unknown_requests_of_other_attempts_only():
    from rsi_bline_v2_20261118 import haiku_unknown
    def r(provider, state, position, rid='x'):
        return dict(provider=provider, state=state, position=position, id=rid)
    row = dict(id='b01-of-a2')
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-of-a5'), row, None)
    assert haiku_unknown.passes(r('luna', 'unknown', 'b01-of-a5'), row, None)
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-of-a2', 'lost'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', 'b01-of-a2', 'mine'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', None), row, None)
    assert not haiku_unknown.passes(r('haiku', 'known_missing_usage', 'b01-of-a5'), row, None)




def test_real_client_profile_reservations_and_hard_ceiling(tmp_path):
    from claude_platform_v1.client import load_config
    from claude_platform_v1.accounting import BudgetError, Ledger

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
    other.register('other', 'opus', 50., 12, 100, 600, 'fixture')
    other.reserve('other', '/messages', 14., 1)
    with pytest.raises(RuntimeError, match='115'):
        runner.haiku_room(path=files['haiku'])
    with pytest.raises(BudgetError, match='Cash budget'):
        haiku.ledger.reserve(c.run_id(), '/messages', 1.08, 1)


def test_dline_known_cuts_and_unknown_streams(tmp_path):
    from luna_incomplete_resend_v1_20261112.test_incomplete_resend import client, ledger, lines
    from luna_resend_v1_20261111 import test_resend as streams
    from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
    position = 'b01-of-a3'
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
    assert counts['LUNA_RESENDS.jsonl']['by'] == [dict(block=1, part='of', count=4)]

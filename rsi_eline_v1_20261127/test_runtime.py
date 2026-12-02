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

# Exercise the split group in the scripted block, using only public fixture metadata.
with patch.dict(os.environ, CLINE_CELL='e1-low-sched'), patch.object(tasks, 'task', return_value=dict(
        task='llm-inference-batching-scheduler', image='fixture', agent_seconds=900, target_inputs=())):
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


@pytest.mark.parametrize(('cell', 'task', 'seed', 'folder'), [
    ('e1-low-sched', 'llm-inference-batching-scheduler', 2026112711, 'nonsecurity-screen2/tasks'),
    ('e1-low-eig', 'largest-eigenval', 2026112712, 'tb2-screen15-preparation/tasks'),
    ('e1-low-chess', 'chess-best-move', 2026112713, 'cline-v1-tasks'),
])
def test_points_and_orders(cell, task, seed, folder):
    assert plan.DRIVE_ORDER == ('e1-low-sched', 'e1-low-eig', 'e1-low-chess')
    assert plan.POINTS[cell] == dict(task=task, effort='low', blocks=14, folder=f'{folder}/{task}', seed=seed)
    assert plan.schedule(cell) == (('split',),) * 14
    assert plan.run_id(cell, 2) == f'rsi-eline1-{cell}-2'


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
from rsi_eline_v1_20261127.test_analysis import fixture_lock_open
from rsi_eline_v1_20261127 import budget, plan, write_lock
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
from rsi_eline_v1_20261127 import protocol as cfg
import writer_concrete_v3_20261124 as writer
assert writer.active() and cfg.lock()['writer_check'] == writer.RULE
from rsi_eline_v1_20261127 import runner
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
assert 'kind' not in leg and leg['blocks_max'] == cfg.BLOCKS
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
assert cfg.lock()['schema'] == 'rsi-eline/1-lock'
assert cfg.lock()['block']['order'] == [list(o) for o in plan.schedule(cell)]
assert cfg.lock()['block_worst_seconds'] == len(cfg.PARTS) * 3300
assert not cfg.COMPARISONS
assert runner.limit_stall.adopted()
assert runner.fixes.of(cell, 1)[-1]['cells'] == dict.fromkeys(plan.DRIVE_ORDER, 1)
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


@pytest.mark.parametrize('entry', ['write_lock', 'runner', 'drive', 'review', 'launch', 'analyze'])
def test_old_cells_refused_by_entry_points(entry, tmp_path):
    code = """
import os, runpy, sys
from pathlib import Path
from unittest.mock import patch
from rsi_cline_v2_20261124 import plan as v2
from rsi_cline_v3_20261124 import plan as v3
from rsi_cline_v4_20261124 import plan as v4
from rsi_eline_v1_20261127 import budget, plan
from rsi_bline_v1_20261114 import tasks

root, entry = sys.argv[1:]
budget.OUT_ROOT = Path(root)
args = {'write_lock': [], 'runner': ['--check'], 'review': ['--lock', '--out', root, '--comment', 'fixture'],
        'launch': ['--authorization', 'unused'], 'analyze': ['--public', root]}
module = 'rsi_eline_v1_20261127.' + entry
with patch.object(tasks, 'task', side_effect=AssertionError('unexpected task access')), \
     patch('subprocess.Popen', side_effect=AssertionError('unexpected child process')):
    from rsi_dline_v1_20261125 import plan as dline
    for name in sorted(set(dline.POINTS) | set(v2.POINTS) | set(v3.POINTS) | set(v4.POINTS)):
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
    assert len(http.bodies) == 2
    for body in http.bodies[::2]:
        assert [t['name'] for t in body['tools']] == ['program', 'done', 'stop']
        assert body['reasoning']['effort'] == c.CELL['effort'] and body['tool_choice'] == 'auto'
        assert body['prompt_cache_key'] == cache_key
    assert all(b == http.bodies[1] and b['reasoning']['effort'] == 'high' for b in http.bodies[1::2])


@pytest.mark.parametrize('has_note', [True, False])
def test_block_through_analysis(tmp_path, monkeypatch, fixture_locks, has_note):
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
                if k != 1:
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
        assert 3 <= len(peers) <= 4 and group['source_position'] not in split['in_flight']
        assert plan.draw(cell, gid, split['in_flight']) == {k: split[k] for k in ('order','coin','deliver','withhold')}
        assert all(p['received'] == (p['arm'] == 'deliver') and p['requests_after_ready'] >= 2 for p in peers)
        later = [r for r in value['rows'] if r['id'] not in split['in_flight'] and r['start_epoch'] > split['ready_epoch']]
        assert later and all(r['delivery_request'] == 1 for r in later)
    else:
        assert split is None and group['peers'] == []
    assert all(r['stop_tool'] and r['audit_passed'] for r in value['rows'])
    assert sum(r['stop_refusals'] for r in value['rows']) == 1
    opts = dict(locks=tmp_path, ledgers=files, data=tmp_path)
    # A different cell with any existing numbered leg must have its own public lock.
    missing = tmp_path / plan.run_id(plan.DRIVE_ORDER[1])
    missing.mkdir()
    with pytest.raises(ValueError, match='Missing locked'):
        analyze.analyze(tmp_path/'out', [out], score=lambda *_:pytest.fail('premature score read'), **opts)
    missing.rmdir()
    unknown = split['deliver'][0] if has_note else ''
    scored = analyze.analyze(tmp_path/'out', [out], score=lambda _, r: None if r['id']==unknown else 1,
                             score2=lambda *_:0, **opts)
    assert scored['first_grade']['reading'] == 'incomplete'
    assert len(scored['grade_agreement']['disagreements']) == 8-int(has_note)
    assert scored['writer']['empty_retried_groups'] == 1
    assert scored['writer']['note_after_retry'] == int(has_note)
    assert scored['grade_agreement']['same_reading']
    row = scored['all_positions'][cell]['split']
    assert (row['planned'], row['started'], row['not_started'], row['unknown']) == (112,8,104,int(has_note))
    if has_note:
        assert scored['sensitivity']['best']['statistic'] > scored['sensitivity']['worst']['statistic']
        assert all(p['tokens'] > 0 and p['tokens_upper'] >= p['tokens'] for p in scored['peers'])
        corrupt = dict(split, deliver=[])
        split_path.write_text(json.dumps(corrupt))
        with pytest.raises(ValueError, match='seeded draw'):
            review.collect({1:root}, ledgers=files)
    with pytest.raises(FileExistsError):
        analyze.analyze(tmp_path/'out', [out], score=lambda *_:pytest.fail(), **opts)
    value['blocks'][0]['order'] = ['new_only']
    (out/review.NAME).write_text(json.dumps(value))
    with pytest.raises(ValueError, match='actual order'):
        analyze.analyze(tmp_path/'invalid', [out], score=lambda *_:pytest.fail(), **opts)


@pytest.mark.parametrize('rc', [0, 71])
def test_cleanup_original_exception_and_split_streams(monkeypatch, tmp_path, rc):
    from rsi_share_v33 import tb2
    from rsiagent_return_v3.docker_vm import DockerVM
    from rsiagent_return_v3.transport import InfrastructureFailure
    pos = tmp_path/'positions/b01-sp-a2'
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
    for pos in ('b01-sp-a1','b02-sp-a1'):
        route = ROUTE.set(dict(position=pos, phase='assessment', framework_role='target'))
        try:
            luna.generate(system='system', tools=tools, items=items)
        finally:
            ROUTE.reset(route)
    assert turns['b01-sp-a1'] == turns['b02-sp-a1']
    assert len(turns['b01-sp-a1']) == 2 and turns['b01-sp-a1'][0]['input'][0] != items[0]
    assert turns['b01-sp-a1'][1]['input'][-1] == responses.message('user', modes.sending.frozen.RECOVERY_NOTE)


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
    ctx, row = Ctx(), dict(id='b01-sp-a3')
    try:
        try:
            raise ClaudeError('unknown', 'haiku-req', 504)
        except ClaudeError as inner:
            raise RuntimeError('checker failed') from inner
    except RuntimeError as exc:
        assert haiku_unknown.unscored(ctx, row, exc) == 'interrupted_unknown'
    record = json.loads((tmp_path / 'b01-sp-a3' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert record['provider'] == 'haiku' and record['request_id'] == 'haiku-req' and not record['scored']
    assert settled == [('b01-sp-a3', 'haiku-req')] and ctx.unknown == ['b01-sp-a3']
    with pytest.raises(ValueError):                       # anything else still stops the leg
        haiku_unknown.unscored(ctx, dict(id='b01-sp-a4'), ValueError('other'))
    with pytest.raises(ClaudeError):                      # a refused Haiku request is not an unknown one
        haiku_unknown.unscored(ctx, dict(id='b01-sp-a4'), ClaudeError('rejected', 'r2', 400))
    luna = CPAError.__new__(CPAError)
    luna.outcome, luna.request_id = 'unknown', 'luna-req'
    assert haiku_unknown.unscored(ctx, dict(id='b01-sp-a5'), luna) == 'interrupted_unknown'
    assert settled[-1] == ('b01-sp-a5', 'luna-req')
    record = json.loads((tmp_path / 'b01-sp-a5' / 'INTERRUPTED_UNKNOWN.json').read_text())
    assert 'provider' not in record and 'Luna' in record['reason']


def test_settle_lets_pass_unknown_requests_of_other_attempts_only():
    from rsi_bline_v2_20261118 import haiku_unknown
    def r(provider, state, position, rid='x'):
        return dict(provider=provider, state=state, position=position, id=rid)
    row = dict(id='b01-sp-a2')
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-sp-a5'), row, None)
    assert haiku_unknown.passes(r('luna', 'unknown', 'b01-sp-a5'), row, None)
    assert haiku_unknown.passes(r('haiku', 'unknown', 'b01-sp-a2', 'lost'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', 'b01-sp-a2', 'mine'), row, 'lost')
    assert not haiku_unknown.passes(r('haiku', 'unknown', None), row, None)
    assert not haiku_unknown.passes(r('haiku', 'known_missing_usage', 'b01-sp-a5'), row, None)




def test_real_client_profile_reservations_and_hard_ceiling(tmp_path):
    from claude_platform_v1.client import load_config
    from claude_platform_v1.accounting import BudgetError, Ledger

    assert budget.HAIKU_CONFIG.read_bytes() == (analyze.HERE.parent / 'rsi_dline_v1_20261125/haiku-5-5.toml').read_bytes()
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
    other.reserve('other', '/messages', 19.4, 1)
    with pytest.raises(RuntimeError, match='120'):
        runner.haiku_room(path=files['haiku'])
    with pytest.raises(BudgetError, match='Cash budget'):
        haiku.ledger.reserve(c.run_id(), '/messages', 1.08, 1)


def test_eline_known_cuts_and_unknown_streams(tmp_path):
    from luna_incomplete_resend_v1_20261112.test_incomplete_resend import client, ledger, lines
    from luna_resend_v1_20261111 import test_resend as streams
    from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
    position = 'b01-sp-a3'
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
    assert counts['LUNA_RESENDS.jsonl']['by'] == [dict(block=1, part='sp', count=4)]

@pytest.mark.parametrize('notes', [
    ['', 'Use sizes 64, 128, 256, 512 and 1024 for the batches.'], ['', '', ''], ['unspecific', '', 'Use sizes 64, 128, 256, 512 and 1024 for the batches.'],
])
def test_empty_writer_replies(tmp_path, notes):
    from . import writer
    from rsi_ours_v1_20261109 import notes as bound
    assert bound.write_note is writer.write_note
    group, rid = 'b01-sp', 'b01-sp-a1'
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
        gid = 'b01-sp'
        root = tmp_path / str(time.monotonic_ns())
        board = delivery.Board(gid, root)
        ids = [f'{gid}-a{k}' for k in range(2,count+2)]
        board.owner = SimpleNamespace(cond=threading.Condition(), starts=dict.fromkeys(ids, time.time()), ended={})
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
            row = dict(id=rid, group=gid, arm='split', mode='split')
            pos = root / rid
            hook = attempts.Delivery(row, pos, board, time.time(), early=False)
            assert hook.inject('fixture') == 'fixture' and hook.inject('later') == 'later'
            assert not delivery.audit(pos, row, board, MODES['split'])['note_delivered']
            log = pos/'DELIVERY.jsonl'
            entries = [json.loads(line) for line in log.read_text().splitlines()]
            entries[-1]['visible_note_hashes'] = [board.get()['sha256']]
            log.write_text('\n'.join(map(json.dumps, entries)))
            with pytest.raises(RuntimeError):
                delivery.audit(pos, row, board, MODES['split'])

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
    gid, peer = 'b01-sp', 'b01-sp-a2'
    root = tmp_path / c.run_id()
    files = make_ledgers(tmp_path)
    claim(root/'blocks/b01/START.json', dict(order=['split']))
    claim(root/'ABANDONED.json', dict(elapsed_seconds=8))
    from rsiagent_return_v3.records import event
    event(root/'SCHEDULE.jsonl', 'group_start', group=gid, mode='split', block=1, epoch=1)
    split = dict(schema='rsi-eline/1-split', cell=c.CELL_ID, group=gid, utc='fixture', ready_epoch=5,
                 starts={peer:1}, in_flight=[peer], seed_label=plan.seed_label(c.CELL_ID,gid),
                 **plan.draw(c.CELL_ID,gid,[peer]))
    claim(root/'groups'/gid/'SPLIT.json', split)
    record = review.collect({1:root}, ledgers=files)
    group, = record['groups']
    assert not group['clean'] and not group['has_note']
    assert group['peers'][0]['remaining_seconds'] is None and group['peers'][0]['ready_epoch'] == 5
    assert evidence.summary(record)['unclean_groups'][0]['group'] == gid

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

# Exercise all four arms in the scripted block, using only public fixture metadata.
with patch.dict(os.environ, CLINE_CELL='m2-medium-lste'), patch.object(tasks, 'task', return_value=dict(
        task='large-scale-text-editing', image='fixture', agent_seconds=900, target_inputs=())):
    from . import runner, review
from . import modes, cleanup
from .fixtures import make_ledgers
from rsi_bline_v2_20261118.test_analysis import insert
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


def test_points_and_orders():
    from rsi_cline_v1_20261123 import plan as old
    points = [('none', 'relog'), ('medium', 'lste'), ('none', 'hterm'), ('medium', 'gcov'),
              ('none', 'fixgit'), ('medium', 'wcomp'), ('none', 'kvgrpc'), ('none', 'constr'), ('none', 'modsci')]
    assert plan.PROBES == [f'cq-{effort}-{short}' for effort, short in points]
    assert len(plan.POINTS) == 39
    folders = {short: (task, folder) for task, short, folder in old.CANDIDATES}
    for i, (effort, short) in enumerate(points, 1):
        task, folder = folders[short]
        assert plan.CANDIDATES[i-1] == (task, short, folder, effort)
        for prefix, kind, offset in [('cq', 'probe', 30), ('c2', 'formal', 0)]:
            cell = f'{prefix}-{effort}-{short}'
            assert plan.POINTS[cell] == dict(task=task, effort=effort, seed=2026112400+i+offset, kind=kind, checker='haiku', ran_in=plan.V2)
            assert plan.run_id(cell, 11) == f'rsi-cline2-{cell}-11'
    assert plan.SELECTION == dict(old.SELECTION, order=plan.PROBES, take_first=3, batch=2)
    assert plan.POINTS[plan.EIG] == dict(old.POINTS[plan.EIG], package=old.__package__, ran_in=old.__package__, checker='haiku')
    assert plan.run_id(plan.EIG, 2) == old.run_id(plan.EIG, 2)
    assert plan.EIG not in budget.CELL_LIMITS
    assert plan.schedule(plan.PROBES[0]) == ((plan.NEW,),)
    formal = [k for k,v in plan.POINTS.items() if v['kind'] == 'formal']
    assert len(formal) == 19
    for old_probe, muse_probe in zip(plan.PROBES, plan.MUSE_PROBES, strict=True):
        assert plan.schedule(old_probe) == plan.schedule(muse_probe) == ((plan.NEW,),)
        assert plan.schedule('c2' + old_probe[2:]) == plan.schedule('m2' + muse_probe[2:])
    assert plan.schedule('mt-low-eig-a') == ((plan.NEW,),)
    assert plan.schedule('mt-low-eig-c') == ((plan.NEW_FREE,),)
    for cell in formal:
        orders = plan.schedule(cell)
        assert orders == plan.schedule(cell) and sorted(orders) == sorted(plan.ORDERS)
        for arm in plan.PARTS:
            assert {o.index(arm) for o in orders} == set(range(4))
        for left, right in plan.PAIRS.values():
            assert sum(o.index(left) < o.index(right) for o in orders) == 3
    assert len({plan.run_id(cell, leg) for cell in plan.POINTS for leg in (1, 2, 11)}) == 117


@pytest.mark.parametrize('cell', [plan.MUSE_PROBES[0], plan.MUSE_PROBES[1], *plan.TRIALS, c.CELL_ID])
def test_fresh_interpreter_preflight(cell, tmp_path):
    # Bind exactly one real runner per process. Give its task accessor only fixture metadata,
    # its checks only fake ledgers, and its git-freeze check a simulated clean tree.
    code = """
import sys
from pathlib import Path
from unittest.mock import patch
from rsi_cline_v3_20261124 import budget, plan, write_lock
from rsi_bline_v1_20261114 import tasks
from rsi_cline_v3_20261124.fixtures import make_ledgers
import os
cell = os.environ['CLINE_CELL']
root = Path(sys.argv[1])
budget.OUT_ROOT = root
budget.LEDGERS = make_ledgers(root)
tasks.BASE = root
name = plan.POINTS[cell]['task']
rel = tasks.TASKS[name][0] if name in tasks.TASKS else next(r for n, _, r, _ in plan.CANDIDATES if n == name)
if rel:
    folder = root / rel
    folder.mkdir(parents=True)
    (folder / 'task.toml').write_text('[agent]\\ntimeout_sec=900\\n[verifier]\\ntimeout_sec=900\\n'
                                      '[environment]\\ncpus=1\\nmemory="2G"\\ndocker_image="fixture"\\n')
    (folder / 'instruction.md').write_text('Public synthetic instruction')
from rsi_original_v1_20261109 import protocol as original
if cell == plan.MUSE_PROBES[0]:
    del os.environ['CLINE_CELL']  # Exercise the default through the same binding path.
    try:
        original.effort_check('none')
    except ValueError:
        pass
    else:
        raise AssertionError('none was listed before the cell at none adopted it')
if plan.POINTS[cell]['kind'] == 'formal':
    from rsi_cline_v3_20261124 import runner
    assert not any(budget.CELL_LIMITS[cell].values())
    try:
        runner.verify_package()
    except ValueError as exc:
        assert 'limits' in str(exc)
    else:
        raise AssertionError('zero limits accepted')
    cfg = runner.c
    budget.CELL_WORK_HOURS[cell] = 8
    cfg.CELL_WORK_SECONDS, cfg.CELL_CLOCK_SECONDS = 27000, 28800
    cfg.CELL_MUSE_USD = budget.CELL_MUSE_USD[cell] = 3.
    cfg.CELL_LIMITS.update(budget_usd=9., max_tokens=10000, max_requests=100)
from rsi_cline_v3_20261124 import runner
cfg = runner.c
assert cfg.CELL_ID == cell and cfg.original.effort_check(cfg.CELL['effort']) == cfg.CELL['effort']
assert ('none' in cfg.original.EFFORTS) == (cfg.CELL['effort'] == 'none')
assert sum(f['what'] == runner.EFFORT_NONE['what'] for f in runner.fixes.of(cell, 1)) == (cfg.CELL['effort'] == 'none')
assert cfg.lock()['actor_efforts'] == list(cfg.original.EFFORTS)
assert runner.ledger_wait.adopted()
fix, = [f for f in runner.fixes.of(cell, 1) if f['package'] == runner.ledger_wait.__name__]
assert fix['cells'][cell] == 1
cfg.HERE = root
assert set(cfg.pilot.LEDGERS) == {'luna', 'muse'}
lock = write_lock.write()
assert cfg.lock()['schema'] == 'rsi-cline/3-lock'
assert cfg.lock()['block']['order'] == [list(o) for o in plan.schedule(cell)]
assert cfg.lock()['block_worst_seconds'] == len(cfg.PARTS) * 3300
assert set(cfg.COMPARISONS) == (set(plan.PAIRS) if cfg.CELL['kind']=='formal' else set())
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


def test_unfilled_folder_is_refused():
    # A missing candidate folder is refused before binding.
    code = """
from rsi_cline_v3_20261124 import plan
plan.CANDIDATES = tuple((n, s, None if s == 'kvgrpc' else f, e) for n, s, f, e in plan.CANDIDATES)
from rsi_cline_v3_20261124 import protocol
"""
    result = subprocess.run([sys.executable, '-B', '-c', code], cwd=launch.HERE.parent,
                            env=launch.environment(plan.MUSE_PROBES[6], 1), capture_output=True, text=True)
    assert result.returncode and 'fill the task folder for kv-store-grpc' in result.stderr


@pytest.mark.parametrize('old_cell', [plan.EIG, plan.PROBES[0], 'c2-none-relog'])
def test_first_batch_cell_cannot_start_or_write_a_lock(tmp_path, old_cell):
    code = """
import runpy, sys
from pathlib import Path
from unittest.mock import patch
from rsi_cline_v3_20261124 import budget
budget.OUT_ROOT = Path(sys.argv.pop(1))
module = sys.argv.pop(1)
with patch('subprocess.Popen', side_effect=AssertionError('unexpected child process')):
    runpy.run_module(module, run_name='__main__')
"""
    for module, args in [('runner', ['--check']), ('write_lock', []), ('launch', ['--authorization', 'unused']),
                         ('drive', [plan.MUSE_PROBES[1], old_cell])]:
        process = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path), __package__ + '.' + module, *args],
                                 cwd=launch.HERE.parent, env=launch.environment(old_cell, 1),
                                 capture_output=True, text=True)
        assert process.returncode and 'analysis only' in process.stderr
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
                    expected = (modes.original_protocol.EXAM_RECOVERY_NOTE if mode in plan.FREE
                                else modes.sending.frozen.RECOVERY_NOTE)
                    assert luna.recovery_note(route) == expected
                    assert ('`stop`' in expected) == (mode not in plan.FREE)
                luna.generate(system='system', items=[responses.message('user', 'identical input')],
                              tools=None if writer else definitions('actor'), cache_key=cache_key)
            finally:
                ROUTE.reset(token)
    for with_stop, without in ((0,4), (2,6)):
        original, free = http.bodies[with_stop], http.bodies[without]
        assert [t['name'] for t in original['tools']] == ['program','done','stop']
        assert free == dict(original, tools=original['tools'][:-1])
        assert original['reasoning']['effort'] == c.CELL['effort'] and free['tool_choice'] == 'auto'
        assert free['prompt_cache_key'] == cache_key
    assert all(b == http.bodies[1] and b['reasoning']['effort'] == 'high' for b in http.bodies[1::2])


def test_block_through_analysis(tmp_path, monkeypatch):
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
    assert result['pairs'] == dict(free=[number], stop=[number])
    assert analyze.read(root / 'LEG.json')['checker'] == analyze.read(lock)['checker'] == c.CHECKER
    groups = runner.cell.groups_of(root, record)
    for name in plan.PARTS:
        fault = dict(groups, **{name: dict(groups[name], writer=dict(state='unknown'))})
        assert not c.whole(record, fault)
        assert c.pairs_of(record, fault) == (['stop'] if name in plan.FREE else ['free'])
    claim(root/'TERMINAL.json', dict(failure=None, result=result))
    claim(root/'CLEANUP.json', dict(passed=True, elapsed_seconds=1))
    assert drive.ended(root, cell)['last_block_run']
    with sqlite3.connect(files['luna']) as db:
        for lane, bodies in requests.items():
            for i, body in enumerate(bodies):
                insert(db, f'{lane}/{i}', root.name, lane)
    with sqlite3.connect(files['muse']) as db:
        for lane in requests:
            if not lane.startswith('writer-'):
                insert(db, lane, root.name, lane)
    out = tmp_path/'review'
    value = review.lock('scripted block', out, {1:root})
    assert len(value['rows']) == 32
    for g in value['groups']:
        mode = g['mode']
        assert g['checker_usd'] == pytest.approx(.08) and g['total_usd'] > .08
        assert requests['writer-'+g['group']][0]['reasoning']['effort'] == 'high'
        peers = g['peers_at_ready']
        assert len(peers) >= 3 and all(p['ending']=='submitted' and p['seconds_after_ready'] >= 0 for p in peers)
        assert all(p['received'] == (mode in (plan.FINISH,plan.FINISH_FREE)) for p in peers)
        rows = [r for r in value['rows'] if r['mode']==mode]
        assert sum(r['stop_refusals'] for r in rows) == int(mode not in plan.FREE)
        assert any(r['start_epoch'] >= g['note_ready_epoch'] for r in rows)
        for r in rows:
            assert r['stop_tool'] == (mode not in plan.FREE)
            assert all(any(t['name']=='stop' for t in b['tools']) == r['stop_tool'] for b in requests[r['id']])
            if r['start_epoch'] >= g['note_ready_epoch']:
                assert r['delivery_request'] == 1
            elif mode in (plan.NEW,plan.NEW_FREE):
                assert r['note_delivered'] is False
    opts = dict(locks=tmp_path, ledgers=files)
    scored = analyze.analyze(tmp_path/'out', [out], score=lambda *_:1, score2=lambda _, r:int(r['part'] != 'fx'), **opts)
    assert scored['formal']['reading']=='incomplete'
    assert len(scored['grade_agreement']['disagreements'])==8
    assert scored['formal']['interaction']['denominator']['pairs']==1
    assert all(s['planned']==48 and s['started']==8 and s['successes']==8 and s['not_started']==40
               for s in scored['all_positions'][cell].values())
    assert scored['peers'][plan.NEW_FREE]['received']==0 and scored['peers'][plan.FINISH_FREE]['received']>=3
    assert scored['second_grade']['primary']['metrics']['successes']['effect']==-8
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
    pos = tmp_path/'positions/b01-fx-a2'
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
    # Leave only three completed groups in an interrupted block.
    claim(root/'blocks/b02/START.json', dict(order=order))
    claim(root/'ABANDONED.json', dict(elapsed_seconds=12, reason='fixture'))
    for mode in order[:3]:
        gid = f'b02-{plan.SHORT[mode]}'
        claim(root/'groups'/gid/'GROUP.json', dict(group=gid, mode=dict(name=mode)))
        for n in range(1,9):
            pos=root/'positions'/f'{gid}-a{n}'
            claim(pos/'START.json', {})
            (pos/'RESULT.json').touch()  # Presence only; the contents could not be parsed.
    state = runner.cell.before(2, roots={1:root}, ledgers=files)
    assert state['next_block']==3 and state['whole']==[]
    assert state['pairs']=={k: [block] if set(pair)<=set(order[:3]) else [] for k,pair in plan.PAIRS.items()}


def test_failure_trace_and_muse_guard(monkeypatch,tmp_path):
    from . import muse_unknown
    assert muse_unknown.adopted()
    monkeypatch.setattr(c.pilot, 'OUTPUT', tmp_path)
    def fail(*args):
        raise RuntimeError('fixture failure')
    monkeypatch.setattr(runner, 'ladder_run', fail)
    with pytest.raises(RuntimeError, match='fixture failure'):
        campaign.run()
    assert 'raise RuntimeError' in (tmp_path/'FAILURE_TRACE.txt').read_text()
    caps=[]
    monkeypatch.setattr(budget, 'muse_left', lambda *args:3.5)
    def create(*args, **kwargs):
        caps.append(kwargs['checker_cap'])
        raise RuntimeError('fixture client created')
    monkeypatch.setattr(runner.muse,'create_clients',create)
    with pytest.raises(RuntimeError,match='fixture client'):
        runner.create_clients(tmp_path)
    assert caps==[3.5]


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
    for pos in ('b01-of-a1','b01-fx-a1'):
        route = ROUTE.set(dict(position=pos, phase='assessment', framework_role='target'))
        try:
            luna.generate(system='system', tools=tools, items=items)
        finally:
            ROUTE.reset(route)
    for number, (orig, free) in enumerate(zip(*turns.values(), strict=True)):
        same = dict(orig, tools=orig['tools'][:-1])
        if number:       # the corrective turn: identical but for the note, which names the tools each arm has
            same['input'] = [*orig['input'][:-1], free['input'][-1]]
        assert free == same and free['input'][0] != items[0]
    # The corrective turn of an attempt without the stop tool names only the two tools it has.
    assert turns['b01-fx-a1'][1]['input'][-1] == responses.message('user', modes.original_protocol.EXAM_RECOVERY_NOTE)
    assert turns['b01-of-a1'][1]['input'][-1] == responses.message('user', modes.sending.frozen.RECOVERY_NOTE)

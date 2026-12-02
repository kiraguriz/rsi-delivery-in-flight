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
from . import budget, drive, launch, plan, write_lock, compare

# Exercise the Haiku group in the scripted block, using only public fixture metadata.
with patch.dict(os.environ, CLINE_CELL='k1-h'), patch.object(tasks, 'task', return_value=dict(
        task='largest-eigenval', image='fixture', agent_seconds=900, target_inputs=())):
    from . import runner, review
from . import modes, cleanup
from .fixtures import fixture_locks
from rsi_bline_v2_20261118.test_analysis import make_ledgers, insert
from rsi_ladder_v1_20261109 import campaign
from rsi_ours_v1_20261109 import attempts
from rsi_ours_v1_20261109.test_ours import luna_client, Clock, Bodies, material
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


@pytest.mark.parametrize('entry', ['write_lock', 'runner', 'drive', 'review', 'launch'])
def test_old_cells_refused_by_entry_points(entry, tmp_path):
    code = """
import os, runpy, sys
from pathlib import Path
from unittest.mock import patch
from rsi_cline_v2_20261124 import plan as v2
from rsi_cline_v3_20261124 import plan as v3
from rsi_checker_compare_v1_20261125 import budget, plan
from rsi_bline_v1_20261114 import tasks

root, entry = sys.argv[1:]
budget.OUT_ROOT = Path(root)
args = {'write_lock': [], 'runner': ['--check'], 'review': ['--lock', '--out', root, '--comment', 'fixture'],
        'launch': ['--authorization', 'unused']}
module = 'rsi_checker_compare_v1_20261125.' + entry
with patch.object(tasks, 'task', side_effect=AssertionError('unexpected task access')), \
     patch('subprocess.Popen', side_effect=AssertionError('unexpected child process')):
    for name in sorted(set(v2.POINTS) | set(v3.POINTS) | {'cr-medium-lste', 'c4-medium-lste'}):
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
                             env=launch.environment('c1-low-eig', 1), capture_output=True, text=True)
    assert process.returncode == 0, process.stderr
    assert not list(tmp_path.iterdir())


def test_block_through_analysis(tmp_path, monkeypatch, fixture_locks):
    cell, number = c.CELL_ID, c.BLOCKS
    root = tmp_path / c.run_id()
    files = make_ledgers(tmp_path)
    monkeypatch.setattr(budget, 'LEDGERS', files)
    monkeypatch.setattr(c, 'HERE', tmp_path)
    lock = write_lock.write()
    claim(root / 'WORK_START.json', dict(lock_sha256=compare.digest(lock)))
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
                claim(folder/'actor/iter_1/checks.json', {})
                (folder/'actor/iter_1/verify2.json').write_text('{\n  "verdict": "pass",\n  "private": "unused"\n}')
                events = folder/'transport/luna/EVENTS.jsonl'
                events.parent.mkdir(parents=True, exist_ok=True)
                events.write_text(json.dumps(dict(kind='framework_action', role='target', function='done')) + '\n')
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
    assert result['pairs'] == {}
    groups = runner.cell.groups_of(root, record)
    for name in plan.PARTS:
        fault = dict(groups, **{name: dict(groups[name], writer=dict(state='unknown'))})
        assert not c.whole(record, fault)
        assert c.pairs_of(record, fault) == []
    claim(root/'TERMINAL.json', dict(failure=None, result=result))
    claim(root/'CLEANUP.json', dict(passed=True, elapsed_seconds=1))
    with pytest.raises(RuntimeError, match='started every block'):
        runner.cell.check(runner.cell.before(2, roots={1: root}, ledgers=files))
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
    for g in value['groups']:
        mode = g['mode']
        assert g['checker_usd'] == pytest.approx(.08) and g['total_usd'] > .08
        assert requests['writer-'+g['group']][0]['reasoning']['effort'] == 'high'
        peers = g['peers_at_ready']
        assert len(peers) >= 3 and all(p['ending']=='submitted' and p['seconds_after_ready'] >= 0 for p in peers)
        assert all(p['received'] is False for p in peers)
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
    opts = dict(locks=tmp_path, ledgers=files, data=tmp_path)
    public = compare.compare([out], **opts)
    assert public['cells'][cell]['approved'] == 8 and public['cells'][cell]['submitted'] == 8
    result = compare.compare([out], out=tmp_path/'out', score=lambda _, r, grade: int(grade == 'grading'), **opts)
    assert result['first']['cells'][cell]['correct'] == 8
    assert result['second']['cells'][cell]['correct'] == 0
    assert len(result['grade_agreement']['disagreements']) == 8
    with pytest.raises(FileExistsError):
        compare.compare([out], out=tmp_path/'out', score=lambda *_: pytest.fail(), **opts)
    value['blocks'][0]['order'] = []
    (out/review.NAME).write_text(json.dumps(value))
    with pytest.raises(ValueError, match='actual order'):
        compare.compare([out], out=tmp_path/'invalid', score=lambda *_: pytest.fail(), **opts)


@pytest.mark.parametrize('rc', [0, 71])
def test_cleanup_original_exception_and_split_streams(monkeypatch, tmp_path, rc):
    from rsi_share_v33 import tb2
    from rsiagent_return_v3.docker_vm import DockerVM
    from rsiagent_return_v3.transport import InfrastructureFailure
    pos = tmp_path/'positions/b01-nx-a2'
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


def test_failure_trace_and_haiku_guard(monkeypatch,tmp_path):
    from rsi_bline_v2_20261118 import haiku_unknown
    assert haiku_unknown.adopted()
    assert not any(__package__ + '.' + m in sys.modules for m in ('muse', 'muse_unknown', 'muse_error_resend'))
    assert set(c.pilot.LEDGERS) == {'luna', 'haiku'}
    monkeypatch.setattr(c.pilot, 'OUTPUT', tmp_path)
    def fail(*args):
        raise RuntimeError('fixture failure')
    monkeypatch.setattr(runner, 'ladder_run', fail)
    with pytest.raises(RuntimeError, match='fixture failure'):
        campaign.run()
    assert 'raise RuntimeError' in (tmp_path/'FAILURE_TRACE.txt').read_text()
    caps=[]
    monkeypatch.setattr(budget, 'checker_left', lambda *args:2.)
    monkeypatch.setattr(runner.hybrid,'ClaudeClient',lambda **kw:caps.append(kw['budget_usd']))
    def create(*args, **kwargs):
        runner.hybrid.ClaudeClient(budget_usd=9)
        raise RuntimeError('fixture client created')
    monkeypatch.setattr(runner.ladder,'create_clients',create)
    with pytest.raises(RuntimeError,match='fixture client'):
        runner.create_clients(tmp_path)
    assert caps==[2.]




@pytest.mark.parametrize('cell', ['k1-ml', 'k1-mh', 'k1-mx'])
def test_muse_in_separate_interpreter(cell, tmp_path):
    suite = [sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
             '--basetemp', str(tmp_path/'pytest'), str(launch.HERE/'muse_cases.py')]
    process = subprocess.run(suite, cwd=launch.HERE.parent, env=launch.environment(cell, 1),
                             capture_output=True, text=True)
    assert process.returncode == 0, process.stdout + process.stderr


@pytest.mark.parametrize('ending', ['recovered', 'unknown'])
def test_haiku_transport_and_isolation(tmp_path, monkeypatch, ending):
    from claude_platform_v1 import client as native
    from claude_platform_v1.tests.test_claude import Opener, Response, count, stream
    from claude_platform_v1.accounting import BudgetError
    from rsi_bline_v2_20261118 import haiku_unknown
    paths = {p: tmp_path/(p+'.sqlite') for p in ('haiku', 'muse', 'luna')}
    paths['muse'].write_bytes(b'unused ledger sentinel')
    monkeypatch.setattr(native, '_key', lambda cfg: 'offline')
    monkeypatch.setenv('ANTHROPIC_WORKSPACE_ID', '')
    replies = ([Response(b'{}', 503), count(), stream(stop='max_tokens'), count(), stream()]
               if ending == 'recovered' else [count(), Response(b'{}', 504)])
    opener = Opener(replies)
    _, checker, combined = runner.runtime.create_clients(tmp_path/'transport', effort='low', limit_seconds=900,
        run_id=c.run_id(), limits=c.CELL_LIMITS, deadline=time.time()+5000, ledger_paths=paths,
        luna_http=Bodies([]), haiku_opener=opener, sleep=lambda _: None)
    checker.sleep = lambda _: None
    kwargs = dict(messages=[dict(role='user', content='fixture')], system='fixture', max_output_tokens=32000)
    if ending == 'recovered':
        assert checker.generate(**kwargs).text == 'OK'
        assert len(opener.calls) == 5
        gen = json.loads(opener.calls[-1].data)
        assert gen['output_config']['effort'] == c.CHECKER['effort'] and gen['cache_control']['type'] == 'ephemeral'
        assert (tmp_path/'transport/HAIKU_ERROR_RESENDS.jsonl').is_file()
        assert (tmp_path/'transport/CAP_TRUNCATIONS.jsonl').is_file()
    else:
        with pytest.raises(native.ClaudeError, match='unknown'):
            checker.generate(**kwargs)
        assert len(opener.calls) == 2 and haiku_unknown.adopted()
    if ending == 'recovered':
        with sqlite3.connect(paths['haiku']) as db:
            risk, = db.execute("SELECT reserved_usd FROM calls WHERE operation='/messages' LIMIT 1").fetchone()
        assert risk == pytest.approx(1.08)
        # Four attempts can each hold one checker request at once; the guard admits all four.
        for _ in range(4):
            checker.ledger.reserve(c.run_id(), '/messages', risk, 1032000)
        with pytest.raises(BudgetError, match='in-flight'):
            checker.ledger.reserve(c.run_id(), '/messages', 2 * risk, 1032000)
    with pytest.raises(BudgetError):
        checker.ledger.reserve(c.run_id(), '/messages', budget.CHECKER_GUARD['haiku'] + .01, 1)
    assert set(combined.paths) == {'luna','haiku'} and paths['muse'].read_bytes() == b'unused ledger sentinel'
    assert __package__ + '.muse' not in sys.modules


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
    pos = 'b01-nx-a1'
    route = ROUTE.set(dict(position=pos, phase='assessment', framework_role='target'))
    try:
        luna.generate(system='system', tools=tools, items=items)
    finally:
        ROUTE.reset(route)
    first, retry = turns[pos]
    assert first['input'][0] != items[0]
    assert [tool['name'] for tool in first['tools']] == ['program', 'done']
    assert retry['input'][-1] == responses.message('user', modes.original_protocol.EXAM_RECOVERY_NOTE)

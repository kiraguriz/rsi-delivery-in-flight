import json
import random
import sqlite3
import subprocess
import sys

import pytest

from . import budget, drive, launch, plan
from .fixtures import make_ledgers
from rsi_bline_v2_20261118.test_analysis import insert


def test_assignment():
    rows = [('h', 'ml', 'mh', 'mx'), ('ml', 'mx', 'h', 'mh'), ('mh', 'h', 'mx', 'ml'), ('mx', 'mh', 'ml', 'h')]
    random.Random(2026112500).shuffle(rows)
    assert list(plan.ORDERS) == rows
    assert plan.DRIVE_ORDER == tuple('k1-h k1-ml k1-mh k1-mx k2-ml k2-mx k2-h k2-mh '
                                     'k3-mx k3-mh k3-ml k3-h k4-mh k4-h k4-mx k4-ml'.split())
    assert set(plan.DRIVE_ORDER) == set(plan.POINTS)
    assert all(set(row) == set(plan.ARMS) for row in [*rows, *zip(*rows)])
    for cell in plan.DRIVE_ORDER:
        point = plan.POINTS[cell]
        block, arm = cell[1:].split('-')
        provider, effort = {'h': ('haiku', 'high'), 'ml': ('muse', 'low'),
                            'mh': ('muse', 'high'), 'mx': ('muse', 'max')}[arm]
        assert point == dict(block=int(block), arm=arm, kind='compare', task='largest-eigenval', effort='low',
                             checker=provider, checker_effort=effort, ran_in=__package__,
                             seed=2026112500+10*int(block)+['h','ml','mh','mx'].index(arm))
        assert plan.schedule(cell) == ((plan.NEW_FREE,),)
        assert budget.CELL_LIMITS[cell] == dict(budget_usd=10., max_requests=4000, max_tokens=60_000_000)
        assert budget.CELL_WORK_HOURS[cell] == 2.5 and budget.CHECKER_GUARD == dict(haiku=5.5, muse=2.)


def test_drive(monkeypatch, tmp_path):
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    (tmp_path/plan.run_id('k1-h', 2)).mkdir()
    (tmp_path/(plan.run_id('k1-ml')+'-admission')).mkdir()
    assert drive.parse([]) == [(c, 1) for c in plan.DRIVE_ORDER[1:]]
    assert drive.parse(['k1-mh:2']) == [('k1-mh', 2)]
    called = []
    def leg(cell, number):
        called.append(cell)
        return len(called) < 2
    monkeypatch.setattr(drive, 'leg', leg)
    assert drive.main(drive.parse([])) == 1 and called == list(plan.DRIVE_ORDER[1:3])
    root = tmp_path/plan.run_id('k1-h', 2)
    (root/'TERMINAL.json').write_text(json.dumps(dict(result=dict(next_block=2, whole_blocks=[]))))
    (root/'CLEANUP.json').write_text('{"passed":true}')
    ending = drive.ended(root, 'k1-h')
    assert ending['clean'] and not ending['whole'] and ending['last_block_run']
    (root/'TERMINAL.json').write_text(json.dumps(dict(failure='fixture', result=dict(next_block=2, whole_blocks=[1]))))
    assert not drive.ended(root, 'k1-h')['clean']


def test_budget(tmp_path):
    paths = make_ledgers(tmp_path)
    for provider, path in paths.items():
        with sqlite3.connect(path) as db:
            for run in [plan.run_id('k1-h' if provider == 'haiku' else 'k1-ml'), 'rsi-cline4-old-1']:
                insert(db, run, run, 'test', state='pending', reserved=120)
    root = tmp_path/plan.run_id('k1-h')
    root.mkdir()
    (root/'WORK_START.json').write_text('{"epoch": 100}')
    used = budget.round_use(paths, tmp_path, now=1900)
    assert used == dict(hours=.5, max_requests=3, max_tokens=360, budget_usd=.75, haiku_usd=.25, muse_usd=.25)
    assert budget.checker_left('k1-h', 2, paths['haiku']) == 5.25
    assert budget.checker_left('k1-ml', 2, paths['muse']) == 1.75
    assert budget.ROUND_CAPS == dict(hours=16, max_requests=40000, max_tokens=500000000, budget_usd=20,
                                     haiku_usd=8, muse_usd=6)
    for provider in ('haiku', 'muse'):
        limits = budget.CELL_LIMITS['k1-h']
        assert not budget.room(used, limits, 2.5, provider, 2.)
        for key in used:
            over = dict(used, **{key: budget.ROUND_CAPS[key] + .01})
            assert budget.room(over, limits, 2.5, provider, 2.) == [key]


@pytest.mark.parametrize('cell', ['k2-h', 'k3-ml', 'k1-mx'])
def test_frozen_preflight(cell, tmp_path):
    code = """
from pathlib import Path
import os, sys, json
from types import SimpleNamespace
from unittest.mock import patch
from rsi_bline_v1_20261114 import tasks
from rsi_checker_compare_v1_20261125 import budget, plan, write_lock
from rsi_checker_compare_v1_20261125.fixtures import make_ledgers, fixture_lock_open
root = Path(sys.argv[1])
budget.OUT_ROOT = root
budget.LEDGERS = make_ledgers(root)
Path.open = fixture_lock_open(root)
tasks.task = lambda name: dict(task=name, agent_seconds=900, image='fixture', target_inputs=())
from rsi_checker_compare_v1_20261125 import runner
cfg = runner.c
cfg.HERE = root
lock = write_lock.write()
value = json.loads(lock.read_text())
assert value['schema'] == 'rsi-ckcmp/1-lock' and value['checker'] == budget.checker(cfg.CELL_ID)
with patch.object(runner.subprocess, 'check_output', side_effect=['', 'fixture']):
    result = runner.check()
assert result['leg_limits'] == cfg.CELL_LIMITS and result['leg_work_seconds'] == 7200
assert set(result['ledger']) == {'luna', cfg.CHECKER['provider']}
ctx = SimpleNamespace(runtime=SimpleNamespace(root=root), spec={})
with patch.object(runner.campaign, 'prepare'):
    runner.run(ctx, [], before=dict(next_block=2, whole=[], pairs={}))
leg = json.loads((root/'LEG.json').read_text())
assert leg['checker'] == value['checker'] and leg['writer_check'] == value['writer_check']
assert value['fixes'][0] in leg['fixes'] and runner.ledger_wait.adopted()
assert cfg.writer_concrete.active() and cfg.writer_concrete.__name__ in runner.PACKAGES
import sqlite3
provider = cfg.CHECKER['provider']
cap = 99 if provider == 'haiku' else 140
with sqlite3.connect(budget.LEDGERS[provider]) as db:
    db.execute('INSERT INTO calls(id, state, reserved_usd) VALUES (?, ?, ?)', ('held','pending', cap-budget.CHECKER_GUARD[provider]))
assert runner.checker_room() == cap-budget.CHECKER_GUARD[provider]
with sqlite3.connect(budget.LEDGERS[provider]) as db:
    db.execute("UPDATE calls SET reserved_usd = reserved_usd + .01")
try:
    runner.checker_room()
except RuntimeError:
    pass
else:
    raise AssertionError('passed ledger ceiling')
"""
    result = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)], cwd=launch.HERE.parent,
                            env=launch.environment(cell, 1), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_invalid_effort_before_binding():
    code = """
from rsi_checker_compare_v1_20261125 import plan
plan.POINTS['k1-mh']['checker_effort'] = 'other'
from rsi_checker_compare_v1_20261125 import runner
"""
    result = subprocess.run([sys.executable, '-B', '-c', code], cwd=launch.HERE.parent,
                            env=launch.environment('k1-mh', 1), capture_output=True, text=True)
    assert result.returncode and 'invalid checker or effort' in result.stderr


@pytest.mark.parametrize('preflight', [0, 1])
def test_drive_checks_before_launch(tmp_path, monkeypatch, preflight):
    from types import SimpleNamespace
    calls = []
    cell = 'k2-mx'
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    def check(args, *, env, **kwargs):
        calls.append('check')
        assert args[-2:] == [__package__+'.runner', '--check'] and env['CLINE_CELL'] == cell
        return SimpleNamespace(returncode=preflight, stdout='{"leg_limits":{}}')
    def start(name, leg, approval):
        calls.append('launch')
        assert (name, leg, approval.name) == (cell, 1, 'AUTHORIZATION.k2-mx.json')
        root = tmp_path/plan.run_id(name, leg)
        root.mkdir()
        (root/'CLEANUP.json').write_text('{"passed": true}')
        (root/'TERMINAL.json').write_text('{"result":{"next_block":2,"whole_blocks":[1]}}')
        return SimpleNamespace(pid=1, wait=lambda: 0)
    monkeypatch.setattr(drive.subprocess, 'run', check)
    monkeypatch.setattr(launch, 'start', start)
    assert drive.leg(cell, 1) == (preflight == 0)
    assert calls == (['check'] if preflight else ['check', 'launch'])

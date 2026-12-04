"""Offline checks of all four pilot locks, admission and the public-before-grades boundary."""
import json
import os
import sqlite3
import subprocess
import sys

import pytest
from rsi_bline_v2_20261118.test_analysis import dump, insert
from . import accounting, budget, plan, records, trial
from .conftest import make_ledgers
from .test_analysis import synthetic_cell


@pytest.mark.parametrize('cell', list(plan.TRIALS))
def test_fresh_trial_lock_and_check(tmp_path, cell):
    # Fresh binding is necessary because the frozen owner binds one cell per interpreter.
    env = dict(os.environ, CLINE_CELL=cell, LADDER_LEG='1')
    code = """
import os, sys
from pathlib import Path
from pytest import MonkeyPatch
from rsi_hline_v2_20261202.conftest import block_live_io, make_ledgers
mp=MonkeyPatch()
block_live_io(mp)
from rsi_hline_v2_20261202 import budget, plan, records
cell=os.environ['CLINE_CELL']
root=Path(sys.argv[1])
budget.OUT_ROOT=root
budget.LEDGERS=make_ledgers(root)
from rsi_hline_v2_20261202 import runner
from unittest.mock import Mock
c=runner.c
c.HERE=plan.HERE=root
plan.SELECTION=root/'synthetic-selection'
records.once(runner.lock_path(), c.lock())
lock=records.read(runner.lock_path())
assert lock['cell']['seed']==2026120205
assert lock['block']['order']==[['split_free']] and lock['block']['group_attempts']==8
assert lock['ours']['slots_by_mode']=={'split_free':4} and lock['block']['barrier']['wait_seconds']==60
assert lock['trial_caps']==budget.TRIAL_CAPS and lock['predictions']==[]
assert lock['actor_provider']==lock['writer_provider']=='muse' and lock['checker_provider']=='haiku'
auth=dict(approved_by_user=True, user_approval_text='fixture', cell_id=cell, run_family='rsi-ladder',
          cell_limits=dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS))
records.once(root/f'AUTHORIZATION.{cell}.json', auth)
assert auth['approved_by_user'] and auth['user_approval_text']
mp.setattr(records,'committed',records.read)
mp.setattr(runner.subprocess,'check_output',lambda cmd,**kw:'' if 'status' in cmd else 'fixture')
mp.setattr(runner,'host_disk_room',lambda:1)
mp.setattr(runner.base,'luna_used',Mock(side_effect=AssertionError('Luna gate called')))
report=runner.check()
assert set(report['ledger'])=={'muse','haiku'}
assert report['leg_limits']==dict(budget_usd=8,max_tokens=100000000,max_requests=6250)
assert report['leg_work_seconds']==9000
runner.validate_approval(auth,report['ledger'])
draft=dict(auth, approved_by_user=False, user_approval_text='')
mp.setattr(records, 'committed', lambda _: draft)
try: runner.validate_approval(draft,report['ledger'])
except RuntimeError as exc: assert 'approval' in str(exc)
else: raise AssertionError('Unsigned draft admitted')
"""
    result = subprocess.run([sys.executable,'-B','-c',code,str(tmp_path)], cwd=plan.HERE.parent,
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_combined_trial_admission_and_accounting(tmp_path):
    files = make_ledgers(tmp_path)
    first, = plan.TRIALS
    run = plan.run_id(first)
    for provider,path in files.items():
        with sqlite3.connect(path) as db:
            insert(db,'first',run,'b01-sx-a2',state='unknown',reserved=2)
            db.execute('UPDATE calls SET reserved_usd=?', ((.7 if provider=='haiku' else 1.2),))
            insert(db,'other','rsi-hline1-h0-low-sched-1','b01-sx-a1',reserved=100)
    dump(tmp_path/run/'WORK_START.json',dict(epoch=2))
    dump(tmp_path/run/'CLEANUP.json',dict(elapsed_seconds=60))
    used=budget.round_use(files,tmp_path,trial=True)
    assert used==pytest.approx(dict(muse_usd=1.2,haiku_usd=.7,budget_usd=1.9,max_requests=2,max_tokens=4,hours=1/60))
    limits=budget.cell_limits(first)
    fresh=dict.fromkeys(used, 0)
    assert budget.trial_limits(limits,3,fresh,fresh) == limits
    assert budget.provider_left(first,1,'haiku',files['haiku'])==pytest.approx(4.3)
    assert budget.provider_left(first,1,'muse',files['muse'])==pytest.approx(1.8)
    for k,close in dict(hours=.01, muse_usd=.55, haiku_usd=.69, max_requests=1, max_tokens=1).items():
        with pytest.raises(RuntimeError,match=k):
            budget.trial_limits(limits,3,dict(fresh,**{k:close}),fresh)
    assert budget.TRIAL_CAPS==dict(hours=3,muse_usd=3,haiku_usd=5,max_requests=6250,max_tokens=100000000)


def test_all_reviews_before_either_grade(tmp_path, monkeypatch):
    files=make_ledgers(tmp_path)
    monkeypatch.setattr(records,'committed',records.read)
    dump(tmp_path/'LOCK.screen.json',{})
    dump(tmp_path/'results/SELECTION.json',{})
    data=tmp_path/'runtime'
    score_calls=[]
    def score(root,row,grading):
        assert root==data and (tmp_path/'results/TRIAL/SCORES_READ.json').is_file()
        score_calls.append((row['id'],grading))
        return (None if row['n']==8 else int(row['n']!=1)) if grading=='grading' else int(row['n']<=3)
    for cell in plan.TRIALS:
        with pytest.raises(FileNotFoundError):
            trial.run(root=tmp_path,data=data,score=score)
        folder,_=synthetic_cell(tmp_path,cell,files)
        lock_path=tmp_path/f'LOCK.{cell}.json'
        lock = records.read(lock_path)
        lock.update(judgment='开发数据，只作描述', predictions=[], drive_order=[], trial_caps=budget.TRIAL_CAPS,
                    actor_provider='muse', writer_provider='muse', checker_provider='haiku')
        dump(lock_path, lock)
        public=records.read(folder/'PUBLIC_REVIEW.json')
        proc,=public['processes']
        proc.update(lock_sha256=records.digest(lock_path),elapsed_seconds=101,transport={},
                    cost_by_provider={p:dict(accounting.zero(),usd=.25) for p in ('muse','haiku')},
                    muse_usage=dict(requests=34,usd=.21))
        g,=public['groups']
        g.update(seconds=30,writer={'state':'note'},haiku_usd=.09,haiku_usage=dict(unknown=1,resent=2),
                 muse_usage=dict(requests=32,usd=.20,input_tokens=1500,output_tokens=560,
                                 cache_read_input_tokens=40,cache_creation_input_tokens=10,unknown=0,resent=0))
        for row in public['rows']:
            row['active_seconds']=None if row['n']==1 else row['end_epoch']-row['start_epoch']
        dump(tmp_path/'results'/cell/'PUBLIC_REVIEW.json',public)
        (data/proc['process']).mkdir(parents=True)
    assert not score_calls
    review_path=tmp_path/'results'/cell/'PUBLIC_REVIEW.json'
    public['processes'][0]['lock_sha256']='changed'
    dump(review_path,public)
    with pytest.raises(ValueError,match='digest'):
        trial.run(root=tmp_path,data=data,score=score)
    assert not score_calls
    public['processes'][0]['lock_sha256']=records.digest(lock_path)
    dump(review_path,public)
    result=records.read(trial.run(root=tmp_path,data=data,score=score))
    assert '开发数据' in result['description'] and len(score_calls)==16
    assert list(result['inputs'])==list(plan.TRIALS)
    assert result['total']['elapsed_seconds']==101 and result['total']['providers']['muse']['usd']==.25
    for g in result['groups']:
        assert g['grades']==dict(first=dict(positions=8,known=7,correct=6), second=dict(positions=8,known=8,correct=3))
        for arm in ('deliver','withhold'):
            assert g['assigned'][arm]==dict.fromkeys(('first','second'),dict(positions=1,known=1,correct=1))
        assert g['group_seconds']==30 and len(g['attempts'])==8 and g['attempts'][0]['seconds']==3
        assert g['muse']['requests']==32 and g['haiku']['resent']==2 and g['writer']['state']=='note'
    with pytest.raises(FileExistsError):
        trial.run(root=tmp_path,data=data,score=score)

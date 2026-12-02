"""Exercise cold binding, runner --check, authorization and transport boundaries using only fixtures."""
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from . import budget, drive, launch, plan, records
from .conftest import SELECTED


@pytest.mark.parametrize('count', [2, 3])
def test_formal_locks_and_approval_drafts_follow_selection(count, tmp_path, monkeypatch):
    from . import write_lock
    monkeypatch.delenv('CLINE_CELL', raising=False)
    rows = [dict(task=n, short=s, effort=e) for (n,s,_), e in
            zip(plan.CANDIDATES[:count], ('medium','none','low'))]
    selection = dict(M=8, K=count, open_formal=True, selected=rows)
    path = tmp_path / 'SELECTION.json'
    records.once(path, selection)
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(plan, 'SELECTION', path)
    monkeypatch.setattr(records.subprocess, 'check_output', lambda *a, **kw: path.read_bytes())
    monkeypatch.setattr(sys, 'argv', ['write_lock'])
    child = Mock()
    monkeypatch.setattr(write_lock, 'child', child)
    try:
        write_lock.main()
        order = [f"g1-{r['effort']}-{r['short']}" for r in rows]
        assert [call.args for call in child.call_args_list] == [
            (cell, flag) for cell in order for flag in ('--cell', '--approval')]
        plan.configure_formal(selection)
        with pytest.raises(ValueError, match='Selection'):
            plan.configure_formal(dict(selection, K=count-1))
        frozen = path.read_bytes()
        monkeypatch.setattr(records.subprocess, 'check_output', lambda *a, **kw: frozen)
        path.write_text(json.dumps(dict(selection, M=9)))
        child.reset_mock()
        with pytest.raises(ValueError, match='differs from HEAD'):
            write_lock.main()
        child.assert_not_called()
    finally:
        plan.configure(SELECTED)


@pytest.mark.parametrize('effort',['none','low','medium'])
def test_fresh_screen_runner_check(tmp_path,effort):
    cell=f'gs-{effort}-cmhc-1'
    env=launch.environment(cell,1)
    code="""
import json, os, sys
from pathlib import Path
from pytest import MonkeyPatch
from unittest.mock import Mock
from rsi_gline_v1_20261129.conftest import block_live_io
mp=MonkeyPatch()
block_live_io(mp)
from rsi_gline_v1_20261129 import budget, plan, records, screen
from rsi_bline_v1_20261114 import tasks
from rsi_bline_v2_20261118.test_analysis import make_ledgers
root=Path(sys.argv[1])
budget.OUT_ROOT=root
budget.LEDGERS=make_ledgers(root)
cell=os.environ['CLINE_CELL']
tasks.task=lambda n:dict(task=n,agent_seconds=1800,image='fixture',target_inputs=(),instruction='fixture')
from rsi_gline_v1_20261129 import runner
c=runner.c
c.HERE=root
mp.setattr(c.pilot,'task',lambda name=None:c.SPEC)
c.pilot.LEDGERS=budget.LEDGERS
stage=root/'STAGE0.json'
stage.write_text('{}')
plan.STAGE0=stage
current=c.lock()
assert current['block']['order']==[['screen_hold']] and current['cell']['seed'] is None
assert current['haiku_guard_usd']==5 and current['screen_caps']['haiku_usd']==14
assert current['split_seeds']==(2026112951,2026112952,2026112953)
assert c.pilot.EFFORT_GATE[0][2]==c.CELL['effort']
# Route the lock lookup to an ordinary fixture filename.
path=root/'screen.fixture'
path.write_text(json.dumps(current))
runner.lock_path=lambda:path
auth=dict(approved_by_user=True,cell_id='screen',run_family='rsi-ladder',user_approval_text='fixture',
          screen_caps=budget.SCREEN_CAPS)
records.committed=lambda p: dict(schema='rsi-gline/1-stage0') if p==stage else auth
screen.replay=lambda *a, **k: screen.Step(cell,1,1,[],0)
screen.late_environment=lambda: frozenset()
runner.subprocess.check_output=lambda *a,**kw: '' if 'status' in a[0] else 'fixture'
runner.host_disk_room=lambda *a,**k: 0   # the host volume is tested in test_screen
report=runner.ladder.check()
assert report['leg_work_seconds']==budget.work_seconds(cell)
assert report['leg_limits']==c.CELL_LIMITS and report['commit']=='fixture'
runner.validate_approval(auth,{})
try: runner.validate_approval(dict(auth,cell_id='wrong'),{})
except ValueError: pass
else: raise AssertionError('wrong authorization')
from rsi_gline_v1_20261129 import modes
assert modes.free('b01-sh-a3') and not modes.free('writer-b01-sh')
"""
    out=subprocess.run([sys.executable,'-B','-c',code,str(tmp_path)],cwd=plan.HERE.parent,env=env,
                       capture_output=True,text=True)
    assert out.returncode==0,out.stderr


def test_preflight_restart_boundaries(tmp_path,monkeypatch):
    monkeypatch.setattr(budget,'OUT_ROOT',tmp_path)
    cell='gs-low-cmhc-1'
    for n in (1,2,3):
        root=tmp_path/plan.run_id(cell,n)
        records.once(root/'CLEANUP.json',dict(passed=True))
        records.once(root/'TERMINAL.json',dict(failure=dict(detail='test')))
        records.once(root/'PREFLIGHT_FAULT.json',dict(kind='retryable'))
        if n<3:
            drive.check_leg(cell,n+1)
    with pytest.raises(RuntimeError,match='Two preflight'):
        drive.check_leg(cell,4)
    (tmp_path/plan.run_id(cell)/'PREFLIGHT_FAULT.json').write_text('{"kind":"false_positive"}')
    with pytest.raises(RuntimeError,match='false_positive'):
        drive.check_leg(cell,2)


def test_formal_drive_resumes_only_the_next_secured_leg(tmp_path, monkeypatch):
    cell = plan.DRIVE_ORDER[0]
    root = tmp_path / plan.run_id(cell)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(records, 'committed', lambda _: dict(open_formal=True, M=2, K=2, selected=SELECTED))
    checked = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(drive.subprocess, 'run', checked)
    launched = []
    def start(which, number, auth):
        assert which == cell and auth.name == f'AUTHORIZATION.{cell}.json'
        launched.append(number)
        leg = tmp_path / plan.run_id(cell, number)
        records.once(leg/'CLEANUP.json', dict(passed=True))
        records.once(leg/'TERMINAL.json', dict(result=dict(next_block=len(plan.schedule(cell))+1)))
        return SimpleNamespace(wait=lambda: 0)
    monkeypatch.setattr(launch, 'start', start)
    def drive_args(*args):
        monkeypatch.setattr(sys, 'argv', ['drive', *args])
        return drive.main()
    records.once(root/'blocks/b01/START.json', dict(block=1))
    with pytest.raises(RuntimeError, match='next unused leg'):
        drive_args(cell+':3')
    records.once(root/'CLEANUP.json', dict(passed=False))
    with pytest.raises(RuntimeError, match='not secured'):
        drive_args(cell+':2')
    records.once(root/'TERMINAL.json', dict(failure=dict(detail='driver exception')))
    with pytest.raises(RuntimeError, match='not secured'):
        drive_args(cell+':2')
    (root/'CLEANUP.json').write_text('{"passed":true}')
    with pytest.raises(RuntimeError, match='stopped at leg 1'):
        drive_args()
    for invalid in ('gs-low-cmhc-1:2', 'f1-low-eig:2', 'g1-none-ars:2', cell+':x', cell+':0'):
        with pytest.raises(SystemExit):
            drive_args(invalid)
    checked.assert_not_called()
    drive_args(cell+':2')
    assert launched == [2] and checked.call_args.kwargs['env']['LADDER_LEG'] == '2'
    with pytest.raises(RuntimeError, match='next unused leg'):
        drive_args(cell+':2')
    with pytest.raises(RuntimeError, match='already closed'):
        drive_args(cell+':3')
    assert launched == [2]


@pytest.mark.parametrize('kind,expected', [('false_positive',[2]), ('retryable',[2,3,4])])
def test_formal_preflight_budget_after_an_ordinary_failure(tmp_path, monkeypatch, kind, expected):
    cell = plan.DRIVE_ORDER[0]
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    monkeypatch.setattr(drive.subprocess, 'run', Mock(return_value=SimpleNamespace(returncode=0)))
    first = tmp_path / plan.run_id(cell)
    records.once(first/'TERMINAL.json', dict(failure=dict(detail='driver exception')))
    records.once(first/'CLEANUP.json', dict(passed=True))
    records.once(first/'blocks/b01/START.json', dict(block=1))
    launched = []
    def start(which, number, auth):
        launched.append(number)
        leg = tmp_path / plan.run_id(which, number)
        records.once(leg/'TERMINAL.json', dict(failure=dict(detail='preflight')))
        records.once(leg/'CLEANUP.json', dict(passed=True))
        records.once(leg/'PREFLIGHT_FAULT.json', dict(kind=kind))
        return SimpleNamespace(wait=lambda: 1)
    monkeypatch.setattr(launch, 'start', start)
    drive.run_cell(cell, start_leg=2)
    with pytest.raises(RuntimeError, match='false_positive|Two preflight restarts'):
        drive.run_cell(cell, start_leg=expected[-1]+1)
    assert launched == expected


def test_retry_expires_at_http_boundary(tmp_path):
    """Input and a local ledger reservation can precede expiration; the inner wire stays untouched."""
    from .test_runtime import runner, Clock, Bodies, ReplyStream, call, PROGRAM, c
    from rsi_share_v33.client import ROUTE, CPAError
    from . import writer
    clock=Clock()
    http=Bodies([ReplyStream([call('program',PROGRAM)])])
    paths={p:tmp_path/(p+'.sqlite') for p in ('luna','haiku')}
    luna,_,_=runner.create_clients(tmp_path,run_id=c.run_id(),effort='low',limit_seconds=900,
             limits=c.CELL_LIMITS,deadline=clock()+600,clock=clock,ledger_paths=paths,luna_http=http)
    at_wire=Mock(return_value=True)
    ctx=writer.wire_check.set(at_wire)
    route=ROUTE.set(dict(position='writer-b01-sh',lane='writer-b01-sh',phase='source_distillation',
                         framework_role='writer'))
    try:
        with pytest.raises(CPAError) as exc:
            luna.generate(system='fixture',operation='source_distillation',items=[])
        assert exc.value.outcome=='not_sent' and not http.bodies
        assert at_wire.called
        assert not (tmp_path/'LUNA_UNSENT_RETRIES.jsonl').exists()
        assert not (tmp_path/'CPA_REFUSALS.jsonl').exists()
    finally:
        ROUTE.reset(route)
        writer.wire_check.reset(ctx)


def test_late_while_serializing_skips_the_prepared_request(monkeypatch):
    from model_providers_v2 import http as transport
    from . import writer
    import time
    now=[0.]
    opened=Mock(side_effect=AssertionError('late request sent'))
    # Standard-library request construction has finished when this clock is sampled.
    def prepared():
        now[0]=60.
        return time.monotonic()
    inner=transport.Client('http://offline.invalid','fixture',opener=SimpleNamespace(open=opened),clock=prepared)
    wrapper=SimpleNamespace(inner=inner,patience=dict(guard=lambda:None))
    writer.install_wire_check(SimpleNamespace(http=wrapper))
    token=writer.wire_check.set(lambda:now[0]>=60)
    try:
        with pytest.raises(transport.NotSent,match='expired'):
            wrapper.inner.call('POST','/responses',dict(text='fixture'),timeout=1)
        assert now[0]==60 and not opened.called
    finally:
        writer.wire_check.reset(token)


def test_provider_caps_and_screen_elapsed_across_legs(tmp_path):
    import sqlite3
    from rsi_bline_v2_20261118.test_analysis import make_ledgers,insert
    paths=make_ledgers(tmp_path)
    one,two=(plan.run_id(s) for s in ('gs-low-cmhc-1','gs-low-ppc-1'))
    for provider,path in paths.items():
        with sqlite3.connect(path) as db:
            for id,run in enumerate((one,two,'rsi-fline1-other',plan.run_id(plan.DRIVE_ORDER[0]))):
                insert(db,str(id),run,'b01-sh-a1')
    for run,epoch in ((one,20),(two,36110)):
        records.once(tmp_path/run/'WORK_START.json',dict(epoch=epoch))
        records.once(tmp_path/run/'CLEANUP.json',dict(elapsed_seconds=90))
    usage=budget.round_use(paths,tmp_path,now=36200,screening=True)
    assert usage['hours']==180/3600 and usage['max_requests']==4
    assert budget.round_use(paths,tmp_path,now=36200)['max_requests']==6
    assert budget.provider_left('gs-none-ppc-1',1,'luna',paths['luna'])==25-usage['luna_usd']
    assert budget.haiku_left('gs-none-ppc-1',1,paths['haiku']) == 5
    assert budget.haiku_left('gs-low-cmhc-1',2,paths['haiku']) == 4.99
    with sqlite3.connect(paths['haiku']) as db:
        insert(db, 'reserved', one, 'b01-sh-a2', state='pending')
        assert budget.CELL_HAIKU_USD[plan.DRIVE_ORDER[0]] == budget.SCREEN_CAPS['haiku_usd'] == 14
        db.execute('UPDATE calls SET estimated_usd=10 WHERE run_id=?', (two,))
    assert budget.haiku_left('gs-low-cmhc-1',2,paths['haiku']) == 3.74
    assert budget.haiku_left('gs-none-ppc-1',1,paths['haiku']) == 3.74


def test_preflight_faults_require_a_positive_cause(tmp_path,monkeypatch):
    from .test_runtime import runner
    rt=SimpleNamespace(root=tmp_path,factory=lambda:SimpleNamespace(create=Mock(side_effect=OSError('start'))))
    def check(fn):
        path=tmp_path/'PREFLIGHT_FAULT.json'
        monkeypatch.setattr(runner.preflight,'run',fn)
        with pytest.raises(Exception):
            runner.preflight_run(rt)
        kind=records.read(path)['kind']
        path.unlink()
        return kind
    assert check(lambda runtime:runtime.factory().create())=='retryable'
    assert check(Mock(side_effect=ValueError('image fence')))=='unknown'
    for grade,expected in (([0,'failed: RuntimeError'],'retryable'),([1,'failed: Error'],'false_positive')):
        (tmp_path/'REVERSE_CHECK.json').write_text(json.dumps(dict(rows=[dict(rewards=grade)])))
        assert check(Mock(side_effect=RuntimeError('reverse'))) == expected


def test_writer_with_lazy_refusal_aware_connection(monkeypatch):
    from model_providers_v2.http import NotSent
    from opus_hard_screen_v7_20261104 import cpa_refusal
    from . import writer

    reply = SimpleNamespace(status=200)
    opened = Mock(return_value=reply)
    class FakeHTTPClient:
        def __init__(self, base_url, key):
            assert (base_url, key) == ('http://offline.invalid', 'fixture')
            self.opener = SimpleNamespace(open=opened)

        def call(self, method, path, **kwargs):
            return self.opener.open(method, path)

    # install_wire_check imports these two dependencies from cpa_refusal at call time.
    monkeypatch.setattr(cpa_refusal, 'HTTPClient', FakeHTTPClient)
    monkeypatch.setattr(cpa_refusal, 'load_key', lambda profile: 'fixture')
    http = cpa_refusal.RefusalAwareHTTP(SimpleNamespace(base_url='http://offline.invalid'), inner=None)
    http.patience = dict(guard=lambda: None)
    writer.install_wire_check(SimpleNamespace(http=http))
    token = writer.wire_check.set(lambda: True)
    try:
        with pytest.raises(NotSent, match='expired before send'):
            http.call('POST', '/responses')
        opened.assert_not_called()
    finally:
        writer.wire_check.reset(token)
    token = writer.wire_check.set(lambda: False)
    try:
        assert http.call('POST', '/responses') is reply
        opened.assert_called_once_with('POST', '/responses')
    finally:
        writer.wire_check.reset(token)

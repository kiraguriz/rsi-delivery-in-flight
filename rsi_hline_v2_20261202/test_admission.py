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
            zip(plan.CANDIDATES[:count], ('medium','low','low'))]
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
        order = [f"h1-{r['effort']}-{r['short']}" for r in rows]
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


@pytest.mark.parametrize('effort',['low','medium'])
def test_fresh_screen_runner_check(tmp_path,effort):
    cell=f'hs-{effort}-cmhc-1'
    env=launch.environment(cell,1)
    code="""
import json, os, sys
from pathlib import Path
from pytest import MonkeyPatch
from unittest.mock import Mock
from rsi_hline_v2_20261202.conftest import block_live_io
mp=MonkeyPatch()
block_live_io(mp)
from rsi_hline_v2_20261202 import budget, plan, records, screen
from rsi_bline_v1_20261114 import tasks
from rsi_hline_v2_20261202.conftest import make_ledgers
root=Path(sys.argv[1])
budget.OUT_ROOT=root
budget.LEDGERS=make_ledgers(root)
cell=os.environ['CLINE_CELL']
task_folder=root/'task'
task_folder.mkdir()
tasks.task=lambda n:dict(task=n,dir=task_folder,agent_seconds=1800,image='fixture',target_inputs=(),instruction='fixture')
from rsi_hline_v2_20261202 import runner
c=runner.c
c.HERE=root
mp.setattr(c.pilot,'task',lambda name=None:c.SPEC)
c.pilot.LEDGERS=budget.LEDGERS
stage=root/'STAGE0.json'
stage.write_text('{}')
plan.STAGE0=stage
plan.HERE=root
folder=root/'results/environment/cmhc'
records.once(folder/'IMAGE.json',dict(id='fixture'))
records.once(folder/'ENVIRONMENT.json',dict(status='pass', task=c.CELL['task'], lock_sha256=records.digest(stage),
                                         image_sha256=records.digest(folder/'IMAGE.json')))
current=c.lock()
assert current['block']['order']==[['screen_hold']] and current['cell']['seed'] is None
assert current['haiku_guard_usd']==5 and current['screen_caps']['haiku_usd']==22
assert current['split_seeds']==(2026120251,2026120252,2026120253)
assert c.pilot.EFFORT_GATE[0][2]==c.CELL['effort']
# Route the lock lookup to an ordinary fixture filename.
path=root/'screen.fixture'
path.write_text(json.dumps(current))
runner.lock_path=lambda:path
auth=dict(approved_by_user=True,cell_id='screen',run_family='rsi-ladder',user_approval_text='fixture',
          screen_caps=budget.SCREEN_CAPS, round_caps=budget.ROUND_CAPS, lock_sha256=records.digest(stage), source_sha256='fixture')
records.committed=lambda p: dict(schema='rsi-hline/2-screen-lock', tasks=[dict(task=c.CELL['task'], files={})]) if p==stage else auth
screen.stage0.snapshot=lambda s:s
screen.replay=lambda *a, **k: screen.Step(cell,1,1,[],0)
screen.RESULTS=root/'results'
plan.SELECTION=root/'selection'
records.source_sha256=lambda:'fixture'
runner.subprocess.check_output=lambda *a,**kw: '' if 'status' in a[0] else 'fixture'
runner.host_disk_room=lambda *a,**k: 0   # the host volume is tested in test_screen
report=runner.ladder.check()
assert report['leg_work_seconds']==budget.work_seconds(cell)
assert report['leg_limits']==c.CELL_LIMITS and report['commit']=='fixture'
runner.validate_approval(auth,{})
try: runner.validate_approval(dict(auth,cell_id='wrong'),{})
except ValueError: pass
else: raise AssertionError('wrong authorization')
from rsi_hline_v2_20261202 import modes
assert modes.free('b01-sh-a3') and not modes.free('writer-b01-sh')
"""
    out=subprocess.run([sys.executable,'-B','-c',code,str(tmp_path)],cwd=plan.HERE.parent,env=env,
                       capture_output=True,text=True)
    assert out.returncode==0,out.stderr


def test_preflight_restart_boundaries(tmp_path,monkeypatch):
    monkeypatch.setattr(budget,'OUT_ROOT',tmp_path)
    cell='hs-low-cmhc-1'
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
    for invalid in ('hs-low-cmhc-1:2', 'f1-low-eig:2', 'h1-none-ars:2', cell+':x', cell+':0'):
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


def test_provider_caps_and_screen_elapsed_across_legs(tmp_path):
    import sqlite3
    from .conftest import make_ledgers
    from rsi_bline_v2_20261118.test_analysis import insert
    paths=make_ledgers(tmp_path)
    one,two=(plan.run_id(s) for s in ('hs-low-cmhc-1','hs-low-hterm-1'))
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
    assert budget.provider_left('hs-medium-hterm-1',1,'muse',paths['muse'])==8
    assert budget.haiku_left('hs-medium-hterm-1',1,paths['haiku']) == 5
    assert budget.haiku_left('hs-low-cmhc-1',2,paths['haiku']) == 4.99
    with sqlite3.connect(paths['haiku']) as db:
        insert(db, 'reserved', one, 'b01-sh-a2', state='pending')
        assert budget.haiku_cap(plan.DRIVE_ORDER[0]) == 16 and budget.SCREEN_CAPS['haiku_usd'] == 22
        db.execute('UPDATE calls SET estimated_usd=18 WHERE run_id=?', (two,))
    assert budget.haiku_left('hs-low-cmhc-1',2,paths['haiku']) == pytest.approx(3.74)
    assert budget.haiku_left('hs-medium-hterm-1',1,paths['haiku']) == pytest.approx(3.74)


def test_preflight_faults_require_a_positive_cause(tmp_path,monkeypatch):
    from .test_runtime import runner
    from . import images
    monkeypatch.setattr(images,'disk',lambda:1)
    monkeypatch.setattr(images,'directory',lambda _: tmp_path)
    records.once(tmp_path/'IMAGE.json', dict(ref='fixture', id='fixture'))
    monkeypatch.setattr(images,'pin',lambda _: {})
    rt=SimpleNamespace(root=tmp_path,factory=lambda:SimpleNamespace(create=Mock(side_effect=OSError('start'))))
    def check(fn):
        path=tmp_path/'PREFLIGHT_FAULT.json'
        monkeypatch.setattr(runner.preflight,'run',fn)
        with pytest.raises(Exception):
            runner.preflight_run(rt)
        kind=records.read(path)['kind']
        path.unlink()
        return kind
    assert check(lambda runtime:runtime.factory().create())=='unknown'
    assert check(Mock(side_effect=ValueError('image fence')))=='unknown'
    for grade,expected in (([0,'failed: RuntimeError'],'retryable'),([1,'failed: Error'],'false_positive')):
        (tmp_path/'REVERSE_CHECK.json').write_text(json.dumps(dict(rows=[dict(rewards=grade)])))
        assert check(Mock(side_effect=RuntimeError('reverse'))) == expected


def test_resume_admission_uses_remaining_work(monkeypatch):
    from .test_runtime import runner
    cell = 'hs-low-hterm-1'
    work = budget.work_seconds(cell)-600
    monkeypatch.setattr(runner.c, 'CELL_ID', cell)
    monkeypatch.setattr(runner.c, 'LEG', 2)
    monkeypatch.setattr(runner.c, 'BLOCKS_MAX', 1)
    monkeypatch.setattr(runner.c, 'BLOCK_WORST_SECONDS', budget.block_seconds(plan.POINTS[cell]['seconds']))
    monkeypatch.setattr(runner.ladder, 'state', lambda: dict(next_block=1, work_seconds=work, limits=budget.cell_limits(cell)))
    usage = dict.fromkeys(budget.ROUND_CAPS, 0)
    usage['hours'] = budget.SCREEN_CAPS['hours']-(work+runner.base.p.CLEANUP_SECONDS+100)/3600
    monkeypatch.setattr(budget, 'round_use', lambda **_: usage)
    for name in ('host_disk_room', 'haiku_room', 'muse_room'):
        monkeypatch.setattr(runner, name, lambda: 1)
    runner.check_room()
    assert runner.base.p.WORK_SECONDS <= work


@pytest.mark.parametrize('level', ['group', 'screen', 'round'])
@pytest.mark.parametrize('refused_by', ['combined', 'muse', 'runtime', 'next_block'])
def test_screen_clock_refusal_uses_admitted_clock(tmp_path, monkeypatch, level, refused_by):
    from claude_platform_v1.accounting import BudgetError
    from . import screen
    from .test_runtime import runner
    cell = 'hs-low-hterm-1'
    run = plan.run_id(cell)
    work = budget.work_seconds(cell)
    limits = budget.cell_limits(cell)
    clock = Mock(return_value=1000.)
    monkeypatch.setattr(runner.time, 'time', clock)
    monkeypatch.setattr(runner.c, 'CELL_ID', cell)
    monkeypatch.setattr(runner.c, 'LEG', 1)
    monkeypatch.setattr(runner.c, 'BLOCK_WORST_SECONDS', budget.block_seconds(plan.POINTS[cell]['seconds']))
    monkeypatch.setattr(runner.ladder, 'state', lambda: dict(next_block=1, pairs={}, work_seconds=work, limits=limits))
    for name in ('host_disk_room', 'haiku_room', 'muse_room'):
        monkeypatch.setattr(runner, name, lambda: None)
    def usage(screening=False):
        caps = budget.SCREEN_CAPS if screening else budget.ROUND_CAPS
        used = dict.fromkeys(caps, 0)
        if level == ('screen' if screening else 'round'):
            used['hours'] = caps['hours'] - (work + runner.base.p.CLEANUP_SECONDS + 60) / 3600
        return used
    monkeypatch.setattr(budget, 'round_use', usage)
    runner.check_room()
    # Host admission takes two minutes. Only the outer clock with one minute of slack cuts into work.
    monkeypatch.setattr(runner, 'owner_admit_host', lambda _: clock.configure_mock(return_value=1120.))
    runner.admit_host(tmp_path)
    deadline = clock() + runner.base.p.WORK_SECONDS
    assert deadline == pytest.approx(clock() + work - (0 if level == 'group' else 60), abs=1)
    runtime = runner.muse_actor.Runtime(tmp_path, run, limits=limits, deadline=deadline, clients=(None, None))
    actor, _, combined = runner.create_clients(tmp_path/'transport', effort='low', limit_seconds=900, run_id=run,
                                               limits=limits, deadline=deadline, clock=clock)
    frozen = records.read(tmp_path/'transport/COMBINED_LIMITS.json')
    assert (frozen['deadline'], frozen['deadline_level']) == (runtime.deadline, level)
    monkeypatch.setattr(budget, 'round_use', lambda **_: pytest.fail('looked up hours after admission'))
    if refused_by == 'next_block':
        monkeypatch.setattr(runner, 'ladder_run', lambda ctx: dict(not_started=[1]))
        runner.run(SimpleNamespace(runtime=runtime, unknown=[]))
    elif refused_by == 'runtime':
        clock.return_value = runtime.deadline
        with pytest.raises(RuntimeError):
            runtime.guard()
    else:
        if refused_by == 'muse':
            # The ledger clock reaches the boundary between the combined check and its own transaction.
            actor.ledger.inner.clock = lambda: actor.deadline
        else:
            clock.return_value = combined.deadline
        with pytest.raises(BudgetError):
            actor.ledger.reserve(run, '/messages', .01, 1)
    refusal = records.read(tmp_path/'transport/ADMISSION_REFUSAL.json')
    assert (refusal['level'], refusal['item']) == (level, 'clock')
    category, _ = screen.classify(dict(cell_id=cell, processes=[dict(admission_refusal=refusal)], groups=[]))
    assert category == ('task' if level == 'group' else 'limit')


def test_inherited_round_deadline_keeps_its_owner(monkeypatch):
    from . import screen_clock
    from .test_runtime import runner
    monkeypatch.setattr(screen_clock.time, 'time', lambda: 1000.)
    run = plan.run_id('hs-low-hterm-1')
    monkeypatch.setattr(runner.base.p, 'HLINE_CLOCK_LEVEL', 'group', raising=False)
    with screen_clock.deadline_scope(6000., 'round'):
        # The child calculates a later screen cutoff. Host startup crosses the parent's work cutoff.
        assert screen_clock.bind_deadline(7000., 'screen') == 6000.
        cutoff = 6000. - runner.base.p.CLEANUP_SECONDS
        assert screen_clock.work_deadline(run, cutoff + .25) == (cutoff, 'round')
        assert screen_clock.work_deadline(run, cutoff) == (cutoff, 'group')
    assert screen_clock.DEADLINE_ENV not in os.environ and screen_clock.LEVEL_ENV not in os.environ


def test_formal_clock_refusal_stops_unit(tmp_path):
    from claude_platform_v1.accounting import BudgetError
    from .test_runtime import runner
    cell = plan.DRIVE_ORDER[0]
    run = plan.run_id(cell)
    clock = Mock(return_value=1000.)
    actor, _, _ = runner.create_clients(tmp_path, effort='low', limit_seconds=900, run_id=run,
                                        limits=budget.cell_limits(cell), deadline=2000., clock=clock)
    clock.return_value = 2000.
    with pytest.raises(BudgetError, match='Original combined deadline reached'):
        actor.ledger.reserve(run, '/messages', .01, 1)
    refusal = records.read(tmp_path/'ADMISSION_REFUSAL.json')
    assert (refusal['level'], refusal['item']) == ('process', 'clock')
    assert drive.cell_limit_stop({}, refusal) == 'Original combined deadline reached'


@pytest.mark.parametrize('cell', ['screen', 'h1-low-cmhc'])
def test_approval_binds_tracked_bytes_lock_and_limits(tmp_path, monkeypatch, cell):
    lock = tmp_path/'lock.fixture'
    records.once(lock, {'seed': 1})
    for name, body in [('a.py','a'),('b.toml','b'),('untracked.py','ignore')]:
        (tmp_path/name).write_text(body)
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(records.subprocess, 'check_output', lambda *a, **kw: b'b.toml\x00a.py\x00')
    limits = dict(max_requests=6250)
    auth = dict(approved_by_user=True, user_approval_text='fixture', cell_id=cell,
                **records.approval_fields(cell, lock, limits))
    def check(value):
        records.check_binding(value, cell, lock, limits)
    check(auth)
    (tmp_path/'untracked.py').write_text('irrelevant')
    check(auth)
    for key in records.approval_fields(cell, lock, limits):
        with pytest.raises(ValueError):
            check(dict(auth, **{key: None}))
    (tmp_path/'a.py').write_text('changed')
    with pytest.raises(ValueError):
        check(auth)


def test_screen_deadline_covers_admission_and_cleanup(tmp_path, monkeypatch):
    from . import screen_clock
    from .test_runtime import runner
    from . import images, screen
    from unittest.mock import Mock
    clock = Mock(return_value=100.)
    monkeypatch.setattr(screen_clock.time, 'time', clock)
    monkeypatch.setattr(runner.c, 'CELL_ID', 'hs-low-hterm-1')
    monkeypatch.setattr(runner.c, 'BLOCK_WORST_SECONDS', 100)
    monkeypatch.setattr(runner.base.p, 'WORK_SECONDS', 10000)
    monkeypatch.setattr(runner, 'owner_admit_host', lambda _: clock.configure_mock(return_value=400.))
    with screen_clock.deadline_scope(8000):
        runner.admit_host(tmp_path)
        assert runner.base.p.WORK_SECONDS + 400 + runner.base.p.CLEANUP_SECONDS <= 8000
        clock.return_value = 7999.75
        command = Mock(return_value=SimpleNamespace(returncode=0))
        monkeypatch.setattr(images.subprocess, 'run', command)
        images.call('fixture', 'cleanup', timeout=60)
        assert command.call_args.kwargs['timeout'] == .25
        monkeypatch.setattr(plan, 'HERE', tmp_path)
        monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
        records.once(images.directory('x')/'IMAGE.json', {})
        clean = Mock()
        monkeypatch.setattr(images, 'cleanup', clean)
        clock.return_value = 8000.
        with pytest.raises(screen_clock.Expired):
            screen.cleanup_excluded(dict(tasks=[dict(short='x',status='fail')]), {})
        clean.assert_not_called()


def test_formal_guard_advances_to_next_block(tmp_path, monkeypatch):
    cell = plan.DRIVE_ORDER[0]
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    run = tmp_path/plan.run_id(cell)
    records.once(run/'blocks/b01/START.json', {})
    records.once(run/'CLEANUP.json', dict(passed=True))
    records.once(run/'TERMINAL.json', dict(failure=dict(type='BudgetError', detail='group')))
    records.once(run/'transport/ADMISSION_REFUSAL.json', dict(level='group', ledger='muse', item='usd'))
    def start(which, n, auth):
        assert which == cell and n == 2
        leg = tmp_path/plan.run_id(which, n)
        records.once(leg/'CLEANUP.json', dict(passed=True))
        records.once(leg/'TERMINAL.json', dict(result=dict(next_block=len(plan.schedule(which))+1)))
        return SimpleNamespace(wait=lambda: 0)
    monkeypatch.setattr(launch,'start', start)
    monkeypatch.setattr(drive.subprocess,'run', lambda *a, **kw: SimpleNamespace(returncode=0))
    drive.run_cell(cell)
    assert (tmp_path/plan.run_id(cell,2)/'TERMINAL.json').is_file()


def test_formal_shared_lanes_preserve_leg_for_continuation(tmp_path, monkeypatch):
    cell = plan.DRIVE_ORDER[0]
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    leg = tmp_path/plan.run_id(cell)
    records.once(leg/'blocks/b01/START.json', {})
    records.once(leg/'CLEANUP.json', dict(passed=True))
    records.once(leg/'TERMINAL.json', dict(failure=dict(type='BudgetError', detail='Shared request lanes are occupied')))
    records.once(leg/'transport/ADMISSION_REFUSAL.json', dict(level='shared_lanes', ledger='combined', item='lanes'))
    assert drive.ended(leg, cell)['stop'] is None
    with pytest.raises(RuntimeError, match='preserve scene'):
        drive.run_cell(cell)
    assert drive.check_leg(cell, 2) == 0
    assert not (tmp_path/plan.run_id(cell, 2)).exists()


@pytest.mark.parametrize('corroborated', [False, True])
def test_pin_disk_failure_requires_evidence(tmp_path, monkeypatch, corroborated):
    from . import images
    from .test_runtime import runner
    monkeypatch.setattr(runner.c, 'CELL_ID', 'hs-low-hterm-1')
    error = (images.InfrastructureError('no space left on device; vm_free_bytes=0')
             if corroborated else RuntimeError('docker pull failed: no space left on device'))
    monkeypatch.setattr(images, 'disk', Mock(side_effect=error))
    with pytest.raises(type(error)):
        runner.preflight_run(SimpleNamespace(root=tmp_path))
    fault = records.read(tmp_path/'PREFLIGHT_FAULT.json')
    assert fault['kind'] == ('image_infrastructure' if corroborated else 'unknown')

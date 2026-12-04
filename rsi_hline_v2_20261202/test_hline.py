"""Offline checks joining the H-specific boundaries to their callers."""
import json
from pathlib import Path
import sqlite3
import pytest
from unittest.mock import Mock

from . import budget, images, plan, pool_audit, records, releases, screen, screen_clock
from .conftest import make_ledgers
from rsi_bline_v2_20261118.test_analysis import insert


def test_pool_ignores_old_disposition_and_filters_actual_tag():
    public = records.read(pool_audit.SOURCE)
    barred = records.read(pool_audit.EXCLUSIONS)
    excluded = set(barred['security']['tasks'] + barred['bio']['tasks'])
    rows = [dict(r, out=None, evidence=[]) for r in public['tasks']]
    audit = pool_audit.generate(rows, excluded)
    assert audit['counts'] == [72,69,44,43,40,39]
    assert json.loads(json.dumps(audit)) == records.read(plan.POOL)
    next(r for r in rows if r['task']=='query-optimize')['tags'] = ['no-verified-solution']
    rebuilt = pool_audit.generate(rows, excluded)
    assert 'query-optimize' not in rebuilt['order'] and rebuilt['counts'][-1]==38


@pytest.mark.parametrize('count', [2,3])
def test_all_limits_and_seeds(count):
    from .conftest import SELECTED
    try:
        selected = [dict(task=n,short=s,effort='medium') for n,s,_ in plan.CANDIDATES[:count]]
        plan.configure(selected)
        for i,cell in enumerate(plan.DRIVE_ORDER):
            n=24 if count==2 else 20
            assert plan.POINTS[cell]['blocks']==n and plan.POINTS[cell]['seed']==2026120251+i
            assert budget.muse_cap(cell)==20 and budget.haiku_cap(cell)==(16 if count==2 else 14)
            assert budget.cell_limits(cell)['budget_usd']==budget.haiku_cap(cell)+budget.muse_cap(cell)
            assert budget.work_seconds(cell)==n*budget.block_seconds(plan.POINTS[cell]['seconds'])
        assert budget.ROUND_CAPS==dict(hours=146, muse_usd=115., haiku_usd=66.,max_requests=1000000,max_tokens=7000000000)
        assert budget.SCREEN_CAPS['hours'] == 54 and budget.SCREEN_CAPS['muse_usd'] == 50
        assert (budget.GROUP_TOKENS,budget.GROUP_USD,budget.GROUP_REQUESTS)==(100000000,dict(muse=8.,haiku=5.),6250)
        assert (budget.MUSE_CEILING_USD,budget.HAIKU_CEILING_USD)==(140,185)
    finally:
        plan.configure(SELECTED)


def test_releases_only_completed_groups_unknown_and_repairs_missing_receipt(tmp_path):
    path=make_ledgers(tmp_path)['muse']
    group='b01-sh'
    root=tmp_path/plan.run_id('hs-low-qopt-1')
    with sqlite3.connect(path) as db:
        for rid,run,lane,state in [('one',root.name,group+'-a1','unknown'),('two',root.name,'writer-'+group,'unknown'),
                                  ('later',root.name,'b02-sh-a1','unknown'),('other','other',group+'-a1','unknown'),
                                  ('pending',root.name,group+'-a2','pending')]:
            insert(db,rid,run,lane,state=state)
        total=lambda: db.execute('SELECT COUNT(*),sum(coalesce(estimated_usd,reserved_usd)),'
                                 'sum(coalesce(actual_tokens,reserved_tokens)) FROM calls').fetchone()
        original=total()
    with pytest.raises(FileNotFoundError):
        releases.after_group(path,root.name,group,root)
    records.once(root/'groups'/group/'GROUP.json',dict(group=group))
    releases.after_group(path,root.name,group,root)
    saved=root/'capacity_releases/one.json'
    assert '交给你来办' in records.read(saved)['authorization']
    saved.unlink()
    releases.after_group(path,root.name,group,root)
    assert saved.exists() and len(list(saved.parent.iterdir()))==2
    with db:
        assert total()==original
        assert dict(db.execute('SELECT id,state FROM calls'))==dict(one='unknown_released',two='unknown_released',
                    later='unknown', other='unknown', pending='pending')
        assert db.execute('SELECT COUNT(*) FROM capacity_releases').fetchone()[0]==2


def test_cleanup_deferred_for_second_pass_and_selected(tmp_path,monkeypatch):
    monkeypatch.setattr(plan,'HERE',tmp_path)
    monkeypatch.setattr(budget,'OUT_ROOT',tmp_path)
    rows=[dict(task=n,short=s,status='pass') for n,s,_ in plan.CANDIDATES[:4]]
    rows[0]['status']='fail'
    for row in rows:
        records.once(images.directory(row['short'])/'IMAGE.json',dict(ref=row['short'],id=row['short']))
    clean=Mock()
    monkeypatch.setattr(images,'cleanup',clean)
    known={'hs-low-nginx-1':dict(status='rejected',second_pass='medium'),
           'hs-low-hterm-2':dict(status='selected',second_pass='stop'),
           'hs-low-mipsint-1':dict(status='rejected',second_pass='stop')}
    screen.cleanup_excluded(dict(tasks=rows),known)
    assert [call.args[0] for call in clean.call_args_list]==['qopt','mipsint']
    clean.reset_mock()
    known['hs-medium-nginx-1']=dict(status='rejected',second_pass='stop')
    screen.cleanup_excluded(dict(tasks=rows),known,dict(selected=[rows[2]]))
    assert [call.args[0] for call in clean.call_args_list]==['qopt','nginx','mipsint']
    assert screen_clock.seconds(tmp_path,0)>0


def test_driver_clock_counts_active_intervals_once(tmp_path):
    for name, start, duration in [('driver',100,90),('nested',110,20),('retry',250,15)]:
        folder = tmp_path/'screen-clock'/name
        records.once(folder/'START.json', dict(epoch=start))
        records.once(folder/'END.json', dict(seconds=duration))
    assert screen_clock.seconds(tmp_path, 500, [(120,160),(180,200)]) == 55


def test_secured_interruption_reconciles_a_broken_group(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from . import interruption
    cell = 'hs-low-qopt-1'
    root = tmp_path/plan.run_id(cell)
    path = make_ledgers(tmp_path)['muse']
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    monkeypatch.setattr(images,'LOCK',tmp_path/'vm.lock')
    monkeypatch.setattr(Path,'home',lambda: tmp_path)
    images.LOCK.touch()
    request_lock = tmp_path/'.config/research-nrp/request.lock'
    request_lock.parent.mkdir(parents=True)
    request_lock.touch()
    records.once(root/'WORK_START.json', dict(pid=123,epoch=2))
    monkeypatch.setattr(interruption.os,'kill',Mock(side_effect=ProcessLookupError))
    monkeypatch.setattr(images,'call',Mock(return_value=SimpleNamespace(returncode=1,stdout='',stderr='not running')))
    with sqlite3.connect(path) as db:
        insert(db,'u',root.name,'b01-sh-a2',state='unknown')
        insert(db,'p',root.name,'b01-sh-a3',state='pending')
    with pytest.raises(ValueError, match='secured'):
        releases.after_leg(path,cell,1,root)
    receipt = records.read(interruption.record(cell,1))
    assert receipt['vm_stopped_at_recovery'] and receipt['files']['WORK_START.json']==records.digest(root/'WORK_START.json')
    releases.after_leg(path,cell,1,root)
    assert records.read(root/'capacity_releases/u.json')['kind']=='muse_leg_end'
    assert not (root/'capacity_releases/p.json').exists()


def test_ruling_cannot_follow_score_marker(tmp_path,monkeypatch):
    cell='hs-low-qopt-1'
    monkeypatch.setattr(screen,'RESULTS',tmp_path)
    scene=tmp_path/cell/'FAULT_SCENE.json'
    records.once(scene,dict(epoch=1,files={'file':'hash'}))
    file=tmp_path/'SCREEN_RULINGS.json'
    monkeypatch.setattr(screen,'SCREEN_RULINGS',file)
    records.once(file,dict(rulings=[dict(cell=cell,category='infra',epoch=2,reason='fixture',
                                         scene_sha256=records.digest(scene))]))
    records.once(scene.with_name('SCORES_READ.json'),dict(epoch=3))
    monkeypatch.setattr(records,'committed',records.read)
    monkeypatch.setattr(screen, 'ruling_time', lambda *a: 4)
    with pytest.raises(ValueError,match='Ruling'):
        screen.ruling(cell)


def test_incomplete_environment_was_reached_but_not_counted_as_checked():
    rows = [dict(task=n, short=s, status='unchecked', environment_started=(i == 0))
            for i,(n,s,_) in enumerate(plan.CANDIDATES)]
    result = screen.replay(dict(tasks=rows), {}, cap=True)
    assert (result['C'], result['U'], result['environment_incomplete']) == (0,38,['qopt'])


def test_descriptive_muse_failures_keep_assignment_and_measured_dispatch():
    from . import analyze
    rows = [dict(id='b01-sx-a2', started=True, marks=['INTERRUPTED_UNKNOWN'], muse_unknown=True,
                 muse_longest_no_tool=5, muse_no_tool=6, muse_output_full=1, muse_dispatch_epochs=[3,4,8]),
            dict(id='b01-sx-a3', started=True, marks=[], muse_dispatch_epochs=[4])]
    peers = [dict(cell='fixture', group='b01-sx', id=r['id'], ready_epoch=5, arm=arm,
                  requests_after_ready=1, received=(arm=='deliver'), received_after_seconds=3)
             for r, arm in zip(rows, ('deliver','withhold'))]
    result = analyze.muse_positions({'fixture':dict(rows={r['id']:r for r in rows})}, peers)
    deliver = result['arms']['deliver']
    assert deliver['post_ready_request']==deliver['received']==1 and deliver['receipt_delays']==[3]
    assert deliver['ended_unknown']['output_full']==deliver['ended_unknown']['muse_unknown']==1
    assert deliver['all']['longest_no_tool']==5 and deliver['all']['repeated_no_tool']==1
    assert result['arms']['withhold']['post_ready_request']==0


def test_image_infrastructure_stops_then_resumes_without_using_a_group(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from . import drive
    cell = 'hs-low-qopt-1'
    monkeypatch.setattr(plan,'HERE',tmp_path)
    monkeypatch.setattr(budget,'OUT_ROOT',tmp_path)
    monkeypatch.setattr(drive.subprocess,'run',lambda *a,**k: SimpleNamespace(returncode=0))
    def start(cell, number, auth):
        root = tmp_path/plan.run_id(cell,number)
        records.once(root/'CLEANUP.json', dict(passed=True,elapsed_seconds=1))
        failure = dict(type='InfrastructureError',detail='disk shortage') if number==1 else None
        records.once(root/'TERMINAL.json',dict(failure=failure,result=dict(next_block=2)))
        if failure:
            records.once(root/'PREFLIGHT_FAULT.json',dict(kind='image_infrastructure'))
        return SimpleNamespace(wait=lambda: int(bool(failure)))
    monkeypatch.setattr(drive.launch,'start',start)
    with pytest.raises(RuntimeError, match='restore pinned image'):
        drive.run_cell(cell,screening=True)
    assert plan.runs(cell,tmp_path)=={plan.run_id(cell)}
    assert drive.check_leg(cell,2)==0
    drive.run_cell(cell,screening=True)
    assert plan.runs(cell,tmp_path)=={plan.run_id(cell), plan.run_id(cell,2)}


def test_formal_group_guard_leaves_cell_open():
    from . import drive
    terminal = dict(failure=dict(type='BudgetError', detail='Group request/token/cost guard reached'))
    assert drive.cell_limit_stop(terminal) is None

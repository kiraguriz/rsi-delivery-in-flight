"""Screening state and sealed-score boundary, with no benchmark data."""
from pathlib import Path
from unittest.mock import Mock
import pytest
from . import budget, drive, evidence, images, plan, records, screen
from .conftest import SELECTED


def stage(passing=9):
    return dict(tasks=[dict(task=n,short=s,status='pass' if i<passing else 'fail')
                       for i,(n,s,_) in enumerate(plan.CANDIDATES)])


def public(step, peers=2, usd=.4, seconds=None):
    cell = step.cell
    ids = [f'b01-sh-a{k}' for k in range(1,9)]
    process = plan.run_id(cell)
    return dict(cell_id=cell, scores_read=False, reviewer_comment='locked', processes=[dict(
        terminal=True, abandoned=False, process=process, cost_by_provider=dict(haiku=dict(usd=usd)))],
        groups=[dict(reasons=[], process=process, has_note=True,
        hold=dict(in_flight=ids[1:1+peers], source_epoch=2), peers=[dict(id=p,start_epoch=1,started_after_source=False,
        ended_before_ready=False,end_epoch=3) for p in ids[1:1+peers]], source_position=ids[0], haiku_usd=usd,
        seconds=seconds if seconds is not None else plan.POINTS[cell]['seconds']*2+600)],
        rows=[dict(id=id, started=True, process=process) for id in ids])


def graded(step, first='10001111', second=None, **opts):
    data = public(step, **opts)
    def score(_, r, grading):
        digits = first if grading=='grading' or second is None else second
        v = digits[int(r['id'][-1])-1]
        return None if v=='?' else int(v)
    return screen.verdict(step, data, score, 'synthetic')


@pytest.mark.parametrize('opts,first,second,expected', [
    ({},'10001111',None,[1,1,1,1,1]), ({'peers':1},'10001111',None,[1,0,1,1,1]),
    ({},'00001111',None,[1,1,0,1,1]), ({},'11111110','11111111',[1,1,1,0,1]),
    ({'usd':.551},'10001111',None,[1,1,1,1,0]), ({'seconds':4201},'10001111',None,[1,1,1,1,0]),
    ({},'1111111?',None,[0,1,1,1,1])])
def test_gates(opts, first, second, expected):
    step = screen.replay(stage(), {})
    v = graded(step,first,second,**opts)
    assert v['gates']==expected
    assert v['status'] == ('pending' if all(expected) else 'rejected')
    assert '-a' not in screen.line(v)
    nxt = screen.replay(stage(), {step.cell:v})
    assert nxt.cell == ('hs-low-qopt-2' if all(expected) else 'hs-low-nginx-1')


@pytest.mark.parametrize('groups,expected', [([7],'stop'),([7,7],'stop'),([7,6],'stop'),([0],'medium'),
                                              ([0,0],'medium'),([],'stop')])
def test_shift(groups,expected):
    rows = [dict(first_correct=s,gates=[True,False,False,True,False]) for s in groups]
    assert screen.next_effort(rows)==expected
    if rows:
        rows[0]['gates'][3]=False
        assert screen.next_effort(rows)=='stop'


def walk(s0, choose):
    history = {}
    while isinstance(step:=screen.replay(s0, history), screen.Step):
        assert step.cell not in history
        history[step.cell] = choose(step)
    return step, history


def test_order_both_passes_and_pool():
    selected, history = walk(stage(), graded)
    assert len(history)==6 and selected['K']==selected['M']==3
    assert [r['short'] for r in selected['selected']]==['qopt','nginx','hterm']
    def choose(s):
        if s.pass_number==1:
            return graded(s,'00000000',peers=1)
        return graded(s)
    selected, history = walk(stage(),choose)
    assert list(history)[9]=='hs-medium-qopt-1'
    assert selected['K']==3 and selected['M']==12 and all(r['effort']=='medium' for r in selected['selected'])
    assert len(selected['unscreened'])==6 and len(set(r['task'] for r in selected['selected']))==3


def test_all_gates_but_only_one_wrong_and_cross_pass_replacement():
    def choose(s):
        if s.pass_number==1 and not s.previous:
            return dict(cell=s.cell,category='infra')
        if s.pass_number==2:
            return dict(cell=s.cell,category='infra')  # Earlier replacement used.
        return graded(s,'00000000')
    selection, history = walk(stage(1),choose)
    assert list(history)==['hs-low-qopt-1','hs-low-qopt-2','hs-medium-qopt-1']
    assert selection['points'][-1]['reason']=='顶替次数已用完' and not selection['selected']


@pytest.mark.parametrize('kind,n', [('infra',2),('task',1)])
def test_bad_groups(kind,n):
    selection,history=walk(stage(1),lambda s:dict(cell=s.cell,category=kind))
    assert len(history)==n and selection['M']==1 and not selection['open_formal']


def test_limit_and_partial():
    step=screen.replay(stage(4), {})
    sel=screen.replay(stage(4),{step.cell:graded(step)},cap=True)
    assert (sel['M'],sel['K'],sel['P'],sel['Q'],sel['R'])==(1,0,1,1,3)
    assert sel['points'][0]['status']=='partial' and sel['X']==35
    usage=dict.fromkeys(budget.SCREEN_CAPS,0)
    # The whole leg clock (block, margins) plus cleanup must fit.
    hours=(budget.work_seconds(step.cell)+1800)/3600
    usage['hours']=54-hours
    assert not screen.shortfalls(step.cell,usage)
    usage['hours']+=.0001
    assert screen.shortfalls(step.cell,usage)==['hours']
    for k in ('max_requests','max_tokens','muse_usd','haiku_usd'):
        assert k in screen.shortfalls(step.cell,dict(usage,**{k:budget.SCREEN_CAPS[k]}))


@pytest.mark.parametrize('failure,expected', [('VM reboot','infra'),('proxy unavailable for entire leg','infra'),
    ('cannot connect to the Docker daemon','infra'),('database is locked','infra'),('driver exception','infra'),
    ('task container OOM','task'),('external download failed','task')])
def test_public_fault_causes(failure,expected):
    data=public(screen.replay(stage(),{}))
    data['groups'][0]['reasons']=['missing GROUP.json']
    data['processes'][0]['failure']=failure
    assert screen.classify(data)[0]==expected


@pytest.mark.parametrize('unknown', [True, False])
def test_complete_group_with_time_limits_and_container_events(unknown, tmp_path):
    from .test_runtime import review
    from rsiagent_return_v3.records import event
    step = screen.replay(stage(), {})
    data = public(step)
    group, = data['groups']
    group.update(group='b01-sh', finished=True, split=group['hold'])
    rows = data['rows']
    guests = []
    for i, row in enumerate(rows[1:3], 1):
        name = f'container-{i}'
        event(tmp_path/'positions'/row['id']/'CONTAINERS.jsonl', 'lease', role='target', name=name)
        guests.append(dict(name=name, **{'memory.events': dict(max=1, oom_kill=i-1)}))
    event(tmp_path/'PRESSURE_EVENTS.jsonl', 'pressure', frame=dict(guest=dict(containers=guests)))
    faults, _ = review.memory_evidence(tmp_path, rows)
    group['task_faults'] = sorted(faults['b01-sh'])
    assert set(group['task_faults']) == {'task container reached memory limit', 'task container OOM'}
    for i, row in enumerate(rows):
        # H seals delivery evidence even for an attempt that ended on an unknown request.
        row.update(ended=True, end_epoch=4, audit_passed=True,
                   actor_status='safety_ceiling' if 1 <= i <= 3 else 'done',
                   marks=['INTERRUPTED_UNKNOWN'] if unknown and i == 7 else [])
    group['reasons'] = evidence.reasons(group, rows)
    assert group['reasons'] == [] and screen.classify(data) == ('clean', [])
    docker = [dict(r) for r in rows]
    docker[7].update(audit_passed=False, marks=['INTERRUPTED_DOCKER'])
    assert evidence.reasons(group, docker) == ['missing or failed delivery audit']
    def score(_, row, grading):
        return None if row['marks'] else 1
    verdict = screen.verdict(step, data, score, 'synthetic')
    assert verdict['gates'][0] is True
    if unknown:
        assert verdict['missing_first'] == verdict['missing_second'] == ['b01-sh-a8']
        assert verdict['second_pass'] == 'stop'
    group.update(has_note=False, split=None, writer=dict(state='unknown'))
    assert evidence.reasons(group, rows) == []


@pytest.mark.parametrize('process,expected', [
    (dict(failure='VM reboot'),'infra'),
    (dict(abandoned=True, abandoned_reason='VM reboot'),'infra'),
    (dict(abandoned=True, abandoned_reason='task container killed'),'task'),
    (dict(failure='external download failed', infrastructure_faults=['docker_daemon']),'task'),
    (dict(preflight_fault=dict(kind='retryable'), infrastructure_faults=['docker_daemon']),'infra'),
    (dict(preflight_fault=dict(kind='retryable')),'task'),
    (dict(preflight_fault=dict(kind='false_positive'), infrastructure_faults=['docker_daemon']),'task'),
])
def test_stopping_cause_precedes_attempt_memory(process, expected):
    data = public(screen.replay(stage(), {}))
    data['groups'][0].update(reasons=['missing GROUP.json'], task_faults=['task container reached memory limit'])
    data['processes'][0].update(process)
    if process.get('preflight_fault', {}).get('kind') == 'retryable':
        data['processes'][:0] = [dict(preflight_fault=dict(kind='retryable')) for _ in range(2)]
    assert screen.classify(data)[0] == expected


def test_attempt_evidence_alone_cannot_explain_broken_structure():
    data = public(screen.replay(stage(), {}))
    data['groups'][0].update(reasons=['missing or failed delivery audit'],
                             task_faults=['task container reached memory limit'], writer=dict(state='unknown'))
    data['rows'][0]['marks'] = ['INTERRUPTED_UNKNOWN']
    assert screen.classify(data)[0] == 'task'
    data['groups'][0]['task_faults'] = []
    data['processes'][0]['failure'] = 'unclassified interruption'
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(data)


def test_unknown_fault_before_score():
    s=screen.replay(stage(),{})
    data=public(s)
    data['groups'][0]['reasons']=['missing or failed delivery audit']
    data['processes'][0]['failure'] = 'unrecognized driver error'
    score=Mock(side_effect=AssertionError('score read'))
    with pytest.raises(RuntimeError,match='Unknown public fault'):
        screen.verdict(s,data,score)
    score.assert_not_called()


def test_retryable_preflight_still_has_a_restart_before_scores():
    step = screen.replay(stage(), {})
    value = public(step)
    value['processes'][0].update(preflight_fault=dict(kind='retryable'), infrastructure_faults=['docker_daemon'])
    score = Mock()
    with pytest.raises(RuntimeError, match='restart pending'):
        screen.verdict(step, value, score)
    score.assert_not_called()


def driver_fixtures(monkeypatch, root):
    monkeypatch.setattr(budget, 'OUT_ROOT', root)
    monkeypatch.setattr(plan, 'HERE', root)
    monkeypatch.setattr(records, 'verify_sources', lambda: None)
    monkeypatch.setattr(screen.stage0, 'lock', lambda frozen: records.read(plan.STAGE0))
    monkeypatch.setattr(screen.stage0, 'snapshot', lambda s: s)
    monkeypatch.setattr(records, 'source_sha256', lambda: 'test-code')
    records.once(root/'AUTHORIZATION.screen.json', dict(approved_by_user=True,user_approval_text='fixture',
                 cell_id='screen', **records.approval_fields('screen', plan.STAGE0)))
    for r in records.read(plan.STAGE0)['tasks']:
        records.once(images.directory(r['short'])/'ENVIRONMENT.json', r)


def test_driver_commit_barrier_and_single_publication(tmp_path,monkeypatch):
    selection=tmp_path/'results'/'SELECTION.json'
    monkeypatch.setattr(screen,'RESULTS',selection.parent)
    monkeypatch.setattr(plan,'SELECTION',selection)
    monkeypatch.setattr(records,'committed',Mock(side_effect=ValueError('not committed')))
    with pytest.raises(ValueError, match='not committed'):
        screen.main()
    assert not selection.exists()
    monkeypatch.setattr(plan,'STAGE0',tmp_path/'STAGE0.json')
    records.once(plan.STAGE0,stage(0))
    monkeypatch.setattr(records,'committed',records.read)
    cleanup=Mock()
    monkeypatch.setattr(images,'cleanup',cleanup)
    driver_fixtures(monkeypatch, tmp_path)
    screen.main()
    contents=selection.read_bytes()
    screen.main()
    assert selection.read_bytes()==contents
    with pytest.raises(FileExistsError):
        records.once(selection,{})


def test_candidates_limits_and_seed_labels(tmp_path,monkeypatch):
    from rsi_bline_v1_20261114 import tasks
    import random
    catalog = list(plan.CANDIDATES)
    shuffled=sorted(row[0] for row in catalog)
    random.Random(20261202).shuffle(shuffled)
    assert shuffled==[r[0] for r in catalog]
    assert len(catalog) == len({r[1] for r in catalog}) == 39
    assert shuffled[:3] == ['query-optimize', 'nginx-request-logging', 'headless-terminal']
    monkeypatch.setattr(tasks,'BASE',tmp_path)
    root=tmp_path/'hline-v2-tasks'/catalog[0][0]
    root.mkdir(parents=True)
    (root/'task.toml').write_text('[agent]\ntimeout_sec=1200\n[verifier]\ntimeout_sec=1200\n'
                                  '[environment]\ncpus=1\nmemory="2G"\ndocker_image="fake"')
    (root/'instruction.md').write_text('fixture')
    with pytest.raises(ValueError,match='time limit'):
        plan.task_spec(catalog[0][0])
    for bad in ('f1-low-eig','hs-low-cmhc-0','hs-low-cmhc-4','hs-max-cmhc-1','hs-low-cmhc-01','h1-high-ppc'):
        with pytest.raises(ValueError):
            plan.run_id(bad)
    try:
        for count in (2,3):
            selected=[dict(task=n,short=s,effort=e) for (n,s,t),e in zip(catalog[:count],('low','low','medium'))]
            plan.configure(selected)
            for i,cell in enumerate(plan.DRIVE_ORDER):
                point=plan.POINTS[cell]
                assert point['seed']==2026120251+i and point['blocks']==(24 if count==2 else 20)
                assert budget.work_seconds(cell)==point['blocks']*(2*(point['seconds']+600)+300)
        roster=[f'b01-sx-a{i}' for i in range(1,5)]
        d=plan.draw(plan.DRIVE_ORDER[0],'b01-sx',roster)
        rng = random.Random('2026120251/split/b01-sx')
        expected = roster.copy()
        rng.shuffle(expected)
        assert d['order'] == expected and d['coin'] == (rng.random() < .5)
        assert d['deliver'] == sorted(expected[:2])

    finally:
        plan.configure(SELECTED)


def test_source_end_and_publication_boundaries():
    step=screen.replay(stage(),{})
    data=public(step)
    data['groups'][0]['peers'][0]['start_epoch']=2  # Exactly the source end.
    data['groups'][0]['peers'][1]['ended_before_ready']=True
    grades={r['id']:int(r['id'].endswith('1')) for r in data['rows']}
    row=screen.gates(data,grades,grades,1800,'clean')
    assert row['registered_in_flight']==2 and row['in_flight']==row['wrong_in_flight']==0
    assert not row['gates'][1]


def test_screen_lock_precedes_grade_and_unchanged_rerun(tmp_path,monkeypatch):
    from . import write_lock
    import json
    step=screen.replay(stage(),{})
    sample=public(step)
    exposed={k:v for k,v in sample.items() if k not in ('reviewer_comment','scores_read')}
    monkeypatch.setattr(screen,'RESULTS',tmp_path)
    monkeypatch.setattr(plan,'HERE',tmp_path)
    generated=Mock()
    monkeypatch.setattr(write_lock,'child',generated)
    monkeypatch.setattr(drive,'run_cell',Mock())
    monkeypatch.setattr(screen.subprocess,'check_output',lambda *a,**k:json.dumps(exposed))
    sealed=tmp_path/step.cell/'PUBLIC_REVIEW.json'
    def lock(*args,**kw):
        records.once(sealed,sample)
    monkeypatch.setattr(screen.subprocess,'run',lock)
    grade=screen.verdict
    def scored(step,value,**kwargs):
        assert records.read(sealed)==value
        return grade(step,value,lambda _,r,grading:int(r['id'].endswith('1')),'synthetic',**kwargs)
    monkeypatch.setattr(screen,'verdict',scored)
    screen.one(step)
    assert generated.called
    verdict=records.read(sealed.with_name('SCREEN_VERDICT.json'))
    assert verdict['public_sha256']==records.digest(sealed) and verdict['passed']
    exposed['cell_id']='wrong'
    with pytest.raises(ValueError,match='differs'):
        screen.one(step)


@pytest.mark.parametrize('failure', ['unclassified stop', 'unknown request', 'unknown attempt request',
                                     'unknown writer request'])
def test_ambiguous_or_unexplained_stop_preserves_scene(failure):
    value = public(screen.replay(stage(), {}))
    value['groups'][0]['task_faults'] = ['task container reached memory limit']
    value['processes'][0]['failure'] = failure
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(value)


def test_clean_group_with_daemon_warning():
    value = public(screen.replay(stage(), {}))
    value['processes'][0]['infrastructure_faults'] = ['docker_daemon']
    assert screen.classify(value) == ('clean', [])


@pytest.mark.parametrize('fault', ['external download failed', 'task container OOM'])
def test_only_broken_positions_explain_a_running_groups_fault(fault):
    value = public(screen.replay(stage(), {}))
    for r in value['rows']:
        r.update(ended=True, end_epoch=4)
    value['rows'][0].update(ended=False, end_epoch=None, position_faults=['task container reached memory limit'])
    value['rows'][1]['position_faults'] = [fault]
    value['groups'][0]['reasons'] = ['missing public attempt locks or end times']
    assert screen.classify(value)[0] == 'task'
    value['rows'][0]['position_faults'] = [fault]
    assert screen.classify(value)[0] == 'task'
    value['processes'][0]['infrastructure_faults'] = ['docker_daemon']
    assert screen.classify(value)[0] == 'task'


def test_process_cost_and_boolean_grades():
    step = screen.replay(stage(), {})
    value = public(step, usd=.54)
    value['processes'][0]['cost_by_provider']['haiku']['usd'] += .02
    scores = {r['id']: 1 for r in value['rows']}
    row = screen.gates(value, scores, scores, 1800, 'clean')
    assert row['haiku_usd'] == .54 and row['process_haiku_usd'] == pytest.approx(.56)
    assert not row['gates'][4]
    for invalid in (True, False):
        scores['b01-sh-a2'] = invalid
        row = screen.gates(value, scores, scores, 1800, 'clean')
        assert not row['gates'][0] and not row['stable']


@pytest.mark.parametrize('key,reserve', [('haiku_usd', 4.32), ('muse_usd', 5 * budget.MUSE_RESERVE),
                                          ('max_requests', 6_250), ('max_tokens', 100_000_000)])
def test_reserve_must_fit_in_both_budgets(key, reserve, monkeypatch):
    cell = screen.replay(stage(), {}).cell
    usage = dict.fromkeys(budget.SCREEN_CAPS, 0)
    for caps in (budget.SCREEN_CAPS, budget.ROUND_CAPS):
        remaining = dict(usage, **{key: caps[key] - reserve})
        assert not screen.shortfalls(cell, remaining, caps)
        remaining[key] += .01
        assert screen.shortfalls(cell, remaining, caps) == [key]
    monkeypatch.setattr(budget, 'round_use', lambda screening=False: usage if screening else remaining)
    assert screen.current_shortfalls(cell) == ['round.' + key]


@pytest.mark.parametrize('stop', [dict(stop_reason='Haiku guard'), dict(failure_type='BudgetError'),
                                   dict(not_started=[1])])
def test_group_budget_stop_with_round_room(monkeypatch, stop):
    value = public(screen.replay(stage(), {}))
    value['processes'][0].update(stop, admission_refusal=dict(level='process', ledger='haiku', item='usd'))
    monkeypatch.setattr(budget, 'round_use', lambda **_: dict.fromkeys(budget.SCREEN_CAPS, 0))
    assert screen.classify(value)[0] == 'task'


def test_resume_after_mid_group_budget_stop_publishes_selection(tmp_path, monkeypatch):
    import json
    import sys
    from . import write_lock
    from .test_runtime import review
    from .conftest import make_ledgers
    step = screen.replay(stage(4), {})
    results = tmp_path/'results'
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(plan, 'STAGE0', tmp_path/'STAGE0.json')
    monkeypatch.setattr(plan, 'SELECTION', results/'SELECTION.json')
    monkeypatch.setattr(screen, 'RESULTS', results)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    ledgers = make_ledgers(tmp_path)
    monkeypatch.setattr(records, 'committed', records.read)
    records.once(plan.STAGE0, stage(4))
    root = tmp_path/plan.run_id(step.cell)
    records.once(root/'TERMINAL.json', dict(failure=dict(type='BudgetError', detail='reservation refused')))
    records.once(root/'transport/ADMISSION_REFUSAL.json', dict(level='screen', ledger='haiku', item='usd'))
    records.once(root/'PREFLIGHT_FAULT.json', dict(kind='unknown'))
    records.once(root/'CLEANUP.json', dict(passed=True))
    records.once(root/'blocks/b01/START.json', dict(order=[plan.HOLD]))
    monkeypatch.setattr(review.c, 'CELL_ID', step.cell)
    monkeypatch.setattr(review.c, 'order', lambda _: (plan.HOLD,))
    monkeypatch.setattr(budget, 'round_use', lambda **_: dict(dict.fromkeys(budget.SCREEN_CAPS, 0), haiku_usd=21.20))
    assert screen.shortfalls(step.cell, budget.round_use()) == ['haiku_usd']
    monkeypatch.setattr(images, 'cleanup', Mock())
    monkeypatch.setattr(write_lock, 'child', Mock())  # No protocol file is generated.
    monkeypatch.setattr(screen.subprocess, 'check_output',
                        lambda *a, **kw: json.dumps(review.collect({1: root}, ledgers=ledgers)))
    monkeypatch.setattr(budget, 'LEDGERS', ledgers)
    def lock(cmd, **kwargs):
        assert '--lock' in cmd
        review.lock('synthetic budget interruption', results/step.cell, {1: root})
    monkeypatch.setattr(screen.subprocess, 'run', lock)
    monkeypatch.setattr(sys, 'argv', ['drive', '--screen'])
    driver_fixtures(monkeypatch, tmp_path)
    drive.main()
    selection = records.read(plan.SELECTION)
    assert (selection['M'], selection['P'], selection['Q'], selection['R']) == (1, 1, 1, 3)
    point, = selection['points']
    assert point['status'] == 'partial' and point['groups'][0]['category'] == 'limit'
    assert [u['short'] for u in selection['unscreened']] == ['nginx', 'hterm', 'mipsint']
    drive.main()
    assert records.read(plan.SELECTION) == selection


def test_limit_in_second_pass_retains_selected_point_and_stop_index():
    def choose(s):
        if s.pass_number == 1:
            return graded(s, '00000000', peers=1)
        if s.index == 2:
            return dict(cell=s.cell, category='limit')
        return graded(s)
    selected, _ = walk(stage(4), choose)
    assert (selected['P'], selected['Q'], selected['K'], selected['R']) == (2, 2, 1, 2)
    assert selected['points'][-1]['status'] == 'partial'
    assert all(r['effort'] == 'medium' for r in selected['unscreened'])


def test_host_disk_full_in_a_running_group_is_infrastructure():
    from . import review
    root = Path('/Volumes/Apple/x/rsi-hline2-hs-low-mteb-2-1')
    events = [dict(stderr=f'write {root}/positions/a4/candidate/.tmp-BEFORE_GRADING.tar1: no space left on device\n')]
    assert review.infrastructure_faults(root, {}, events) == []
    events[0]['host_free_bytes'] = 0
    assert review.infrastructure_faults(root, {}, events) == ['host_disk']
    assert review.infrastructure_faults(root, {}, [dict(stderr='other')]) == []
    inside = [dict(stderr='Error response from daemon: write /app/big.bin: no space left on device')]
    assert review.infrastructure_faults(root, {}, inside) == []      # a task filling its own container
    other = [dict(stderr=f'write {root}-2/positions/a4/x.tar: no space left on device')]
    assert review.infrastructure_faults(root, {}, other) == []       # another leg's directory
    value = public(screen.replay(stage(), {}))
    value['groups'][0]['reasons'] = ['missing or failed delivery audit']
    value['rows'][3]['position_faults'] = ['docker interruption: Docker operation failed: commit']
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(value)                                   # no host-disk evidence: still preserved
    value['processes'][0]['infrastructure_faults'] = ['host_disk']
    assert screen.classify(value) == ('infra', ['host_disk', 'missing or failed delivery audit'])
    value['rows'][5]['position_faults'] = ['task container OOM']
    assert screen.classify(value)[0] == 'task'  # mixed causes never earn a replacement
    value['rows'][5]['position_faults'] = []
    value['processes'][0]['failure'] = 'OSError: no space left on device'
    assert screen.classify(value)[0] == 'infra'                  # a leg stopped by it too


def test_host_disk_room(monkeypatch, tmp_path):
    from . import runner
    usage = Mock(return_value=Mock(free=99 * 2**30))
    monkeypatch.setattr(runner.shutil, 'disk_usage', usage)
    with pytest.raises(RuntimeError, match='Host disk below 100 GiB'):
        runner.host_disk_room(tmp_path / 'not' / 'yet')
    assert usage.call_args.args[0] == tmp_path
    usage.return_value = Mock(free=101 * 2**30)
    assert runner.host_disk_room(tmp_path) == 101 * 2**30


def test_late_file_cannot_change_second_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    records.once(tmp_path/'LATE_ENVIRONMENT.json', dict(tasks=[dict(short='mipsint')]))
    selection, history = walk(stage(), lambda step: graded(step, '00000000'))
    assert 'hs-medium-mipsint-1' in history
    assert 'late_environment_failed' not in selection


def test_claude_ruling_only_for_an_undetermined_stop(tmp_path, monkeypatch):
    step = screen.replay(stage(), {})
    value = public(step)
    value['groups'][0]['reasons'] = ['missing GROUP.json']
    value['processes'][0].update(failure='Pressure hard stop: guest_full_PSI_above_10',
                                 pressure='guest_full_PSI_above_10', pressure_groups=None)
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(value)
    path = tmp_path / 'SCREEN_RULINGS.json'
    path.write_text('{}')
    monkeypatch.setattr(screen, 'SCREEN_RULINGS', path)
    monkeypatch.setattr(screen, 'RESULTS', tmp_path)
    scene = tmp_path/step.cell/'FAULT_SCENE.json'
    records.once(scene, dict(epoch=5, files={'public':'fixture'}))
    monkeypatch.setattr(screen, 'ruling_time', lambda *a: 7)
    rulings = [dict(cell=step.cell, category='task', reason='fixture', epoch=6, scene_sha256=records.digest(scene))]
    monkeypatch.setattr(screen.records, 'committed', lambda p: dict(rulings=rulings))
    category, why = screen.classify(value)
    assert category == 'task' and why[0].startswith('Claude ruling')
    # An automatic cause still decides; the ruling never overrides it.
    value['processes'][0]['failure'] = 'VM reboot'
    assert screen.classify(value)[0] == 'infra'
    value['processes'][0]['failure'] = 'Pressure hard stop: guest_full_PSI_above_10'
    rulings[0]['category'] = 'clean'
    with pytest.raises(ValueError, match='invalid screen ruling'):
        screen.classify(value)
    rulings[:] = [dict(cell='hs-low-mteb-1', category='infra')]
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(value)


def test_shared_lanes_require_a_pre_score_scene_ruling(tmp_path, monkeypatch):
    import json
    step = screen.replay(stage(), {})
    value = public(step)
    refusal = dict(level='shared_lanes', ledger='combined', item='lanes')
    value['processes'][0]['admission_refusal'] = refusal
    folder = screen.RESULTS/step.cell
    raw = budget.OUT_ROOT/plan.run_id(step.cell)/'transport/ADMISSION_REFUSAL.json'
    records.once(raw, refusal)
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(drive, 'run_cell', lambda *a, **kw: None)
    records.once(tmp_path/f'LOCK.{step.cell}.json', {})
    monkeypatch.setattr(screen.subprocess, 'check_output', lambda *a, **kw: json.dumps(value))
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.one(step)
    scene = folder/'FAULT_SCENE.json'
    assert records.read(scene)['files'][str(raw.relative_to(budget.OUT_ROOT))] == records.digest(raw)
    assert not (folder/'SCORES_READ.json').exists()
    stamp = records.read(scene)['epoch']
    row = dict(cell=step.cell, category='infra', epoch=stamp, reason='old reservation', scene_sha256=records.digest(scene))
    records.once(screen.SCREEN_RULINGS, dict(rulings=[row]))
    monkeypatch.setattr(records, 'committed', records.read)
    monkeypatch.setattr(screen, 'ruling_time', lambda *a: int(stamp))
    category, reasons = screen.classify(value)
    assert category == 'infra' and reasons[0].startswith('Claude ruling')
    records.once(folder/'SCORES_READ.json', dict(epoch=stamp-1))
    with pytest.raises(ValueError, match='Ruling lacks matching evidence'):
        screen.classify(value)


@pytest.mark.parametrize('missing,marks,second_only,gate1,shift', [
    (0, [], False, True, 'medium'), (1,['INTERRUPTED_UNKNOWN'],False,True,'medium'),
    (2,['INTERRUPTED_UNKNOWN'],False,False,'stop'), (1,['GRADE_FAILED'],False,False,'stop'),
    (1,['INTERRUPTED_UNKNOWN'],True,False,'stop')])
def test_unknown_positions_and_zero_correct(missing,marks,second_only,gate1,shift):
    step=screen.replay(stage(),{})
    data=public(step, usd=.55)
    ids={r['id'] for r in data['rows'][1:1+missing]}
    for row in data['rows']:
        if row['id'] in ids:
            row['marks']=marks
    def score(_,row,grading):
        return None if row['id'] in ids and (not second_only or grading=='grading2') else 0
    verdict=screen.verdict(step,data,score,'synthetic')
    assert verdict['category']=='clean' and verdict['gates'][0] is gate1
    assert verdict['gates'][3] is (not second_only) and verdict['gates'][4]
    assert verdict['wrong_in_flight']==(2 if second_only else 2-missing)
    assert verdict['second_pass']==shift


def test_unchecked_count_at_limit():
    s=stage(2)
    for r in s['tasks'][3:]:
        r['status']='unchecked'
    selection, _=walk(dict(tasks=[dict(r,status='fail') for r in s['tasks']]), graded)
    assert selection['C']==39 and selection['X']==39 and selection['U']==0
    capped=screen.replay(s,{},cap=True)
    assert (capped['C'],capped['X'],capped['U'],capped['R'])==(3,1,36,38)


def test_refusal_uses_only_admission_evidence(monkeypatch):
    value = public(screen.replay(stage(), {}))
    process = value['processes'][0]
    process['failure_type'] = 'BudgetError'
    monkeypatch.setattr(screen, 'current_shortfalls', lambda *a: pytest.fail('read later balance'))
    for level in ('group', 'process', 'screen', 'round', 'ledger_hard_cap', 'deadline'):
        process['admission_refusal'] = dict(level=level, ledger='muse', item='clock' if level=='deadline' else 'usd')
        assert screen.classify(value)[0] == ('task' if level in ('group','process') else 'limit')
    for refusal in (None, dict(level='unrecognized', ledger='muse', item='usd')):
        process['admission_refusal'] = refusal
        with pytest.raises(RuntimeError):
            screen.classify(value)


def test_replay_rejects_edited_verdict(tmp_path, monkeypatch):
    step = screen.replay(stage(), {})
    value = public(step)
    monkeypatch.setattr(screen, 'RESULTS', tmp_path)
    monkeypatch.setattr(records, 'committed', records.read)
    path = tmp_path/step.cell/'PUBLIC_REVIEW.json'
    records.once(path, value)
    digest = records.digest(path)
    records.once(path.with_name('SCORES_READ.json'), dict(epoch=1, category='clean', reasons=[],
                                                          public_sha256=digest, ruling_sha256=None))
    v = screen.verdict(step, value)
    records.once(path.with_name('SCREEN_VERDICT.json'), dict(v, passed=not v['passed'], public_sha256=digest))
    with pytest.raises(ValueError, match='verdict'):
        screen.history()


def test_only_missing_files_do_not_need_ruling(monkeypatch):
    value = public(screen.replay(stage(), {}))
    value['groups'][0]['reasons'] = ['missing GROUP.json']
    monkeypatch.setattr(screen, 'ruling', lambda *_: pytest.fail('referred missing files'))
    assert screen.classify(value)[0] == 'task'


def test_disk_failure_text_needs_observation():
    value = public(screen.replay(stage(), {}))
    value['processes'][0]['failure'] = 'no space left on device'
    with pytest.raises(RuntimeError, match='Unknown public fault'):
        screen.classify(value)


def test_ruling_time_belongs_to_one_row(tmp_path, monkeypatch):
    import json
    step = screen.replay(stage(), {})
    scene = tmp_path/step.cell/'FAULT_SCENE.json'
    records.once(scene, dict(epoch=1, files={'public':'hash'}))
    records.once(scene.with_name('SCORES_READ.json'), dict(epoch=5))
    row = dict(cell=step.cell, epoch=2, category='task', reason='fixture', scene_sha256=records.digest(scene))
    file = tmp_path/'SCREEN_RULINGS.json'
    records.once(file, dict(rulings=[row, dict(cell='later')]))
    monkeypatch.setattr(screen, 'RESULTS', tmp_path)
    monkeypatch.setattr(screen, 'SCREEN_RULINGS', file)
    monkeypatch.setattr(records, 'committed', records.read)
    def git(args, **kw):
        if 'show' in args:
            return json.dumps(dict(rulings=[row] if 'old:' in args[-1] else [row, dict(cell='later')]))
        return '9' if '-1' in args else 'new 9\nold 3\n'
    monkeypatch.setattr(screen.subprocess, 'check_output', git)
    assert screen.ruling(step.cell) == row


def test_late_self_check_and_incomplete_environment_are_separate():
    from . import judgment
    roster = stage(39)
    step = screen.replay(roster, {})
    value = public(step)
    value['processes'][0]['preflight_fault'] = dict(kind='false_positive')
    bad = screen.verdict(step, value, lambda *a, **kw: 0)
    roster['tasks'][1].update(status='unchecked', environment_started=True)
    roster['tasks'][2]['status'] = 'unchecked'
    selection = screen.replay(roster, {step.cell: bad}, cap=True)
    assert selection['late_self_check_failed'] == 1 and selection['X'] == 0
    assert selection['C'] + len(selection['environment_incomplete']) + selection['U'] == 39
    assert '开始了但没做完 1 道' in judgment.no_formal(selection)

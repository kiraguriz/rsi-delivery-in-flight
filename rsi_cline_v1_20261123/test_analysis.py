"""Known-answer C-line statistics, probe selection and ledger classifications."""
import json
import math
import sqlite3

import pytest

from rsi_bline_v2_20261118.test_analysis import make_ledgers, insert, dump
from . import accounting, analyze as a, budget, drive, judgment as j, plan, selection

FORMAL = [plan.EIG, 'c1-low-relog', 'c1-low-kvgrpc', 'c1-low-qopt']


def sample(sizes, free=(.5, 1), stop=(1., 0), tokens=(.5,.5)):
    groups = []
    for cell, n in zip(FORMAL, sizes):
        for number, order in enumerate(plan.schedule(cell)[:n], 1):
            for mode in order:
                time, success = {plan.FINISH_FREE:free, plan.FINISH:stop}.get(mode, (1., 0))
                low, high = tokens if mode == plan.FINISH_FREE else (1, 1)
                groups.append(dict(cell=cell, block=number, mode=mode, actual_order=order, seconds=20*time,
                                   successes=4+success, tokens=100*low, tokens_upper=400*high,
                                   exclusions=[], sensitivity_eligible=False, unknown=0))
    return groups


@pytest.mark.parametrize(('free','stop','reading','main_p','interaction_p'), [
    ((.5,1),(1.,0),'conditional',1/400,1/4096),
    ((2.,-1),(1.,0),'neither',1.,1.),
    ((.95,1),(.95,1),'free_only',1/400,1.),
    ((.5,1),(.5,1),'outside',1/400,1.),
])
def test_two_full_tasks(free, stop, reading, main_p, interaction_p):
    result = a.comparisons(sample([6,6], free, stop))
    p, i = result['primary'], result['interaction']
    assert p['sufficient'] and i['sufficient'] and result['reading']==reading and '在这两道题上' in result['text']
    assert p['denominator']['pairs']==12 and i['denominator']['pairs']==12
    for k in j.ENDPOINTS:
        assert p['p_raw'][k]==main_p and i['p_raw'][k]==interaction_p
        assert i['metrics'][k]['test']['assignments']==2**12
        assert p['metrics'][k]['test']['assignments']==20**2
        assert result['stop']['metrics'][k]['test'] is None
    assert p['metrics']['seconds']['effect']==pytest.approx(free[0])
    expect = math.log(stop[0]/free[0])
    assert i['metrics']['seconds']['effect']==pytest.approx(expect)
    assert i['metrics']['seconds']['ci95']==pytest.approx([expect,expect])
    assert i['metrics']['successes']['effect']==free[1]-stop[1]
    assert 'symmetry' in i['assumption']


def test_both_token_accounts_and_holm():
    res = a.comparisons(sample([6,6], tokens=(.5, 2)))['primary']
    assert res['metrics']['tokens']['test']['p']==1/400
    assert res['p_raw']['tokens']==1 and not res['passed']['tokens']
    assert res['p_holm']==dict(seconds=3/400, successes=3/400, tokens=1)
    result = a.comparisons(sample([6]*4))
    assert result['primary']['metrics']['tokens']['test']['assignments']==20**4
    assert result['interaction']['metrics']['seconds']['test']['p']==1/2**24


@pytest.mark.parametrize(('sizes','enough'), [([],False), ([6],False), ([5,4],False), ([5,5],True), ([6,5,1],True)])
def test_minimum_and_task_weight(sizes, enough):
    result = a.comparisons(sample(sizes))
    assert result['primary']['sufficient']==enough and result['interaction']['sufficient']==enough
    assert result['primary']['denominator']['pairs']==sum(sizes)
    if not enough:
        assert result['reading']=='incomplete' and not any(result['primary']['passed'].values())
    if 1 in sizes:
        assert result['primary']['metrics']['seconds']['ci95'] is None


def test_broken_pair_and_distinct_interaction_minimum():
    groups = sample([5,5])
    for g in groups:
        if g['cell']==FORMAL[0] and g['block']==2 and g['mode']==plan.NEW:
            g['exclusions']=['unknown_request']
    result=a.comparisons(groups)
    assert result['primary']['sufficient'] and result['primary']['denominator']['pairs']==10
    assert not result['interaction']['sufficient'] and result['interaction']['denominator']['pairs']==9
    assert result['reading']=='incomplete'


def test_stratified_signs_and_ranges():
    # First task contributes half the total weight even though it has two blocks.
    assert j.signed_test([[1,3],[-2]],0)==dict(at_least_observed=5,assignments=8,p=5/8)
    m = lambda ci:j.range_check({'ci95':ci},(.85,1.15))
    assert [m(v) for v in ([.85,1.15],[1.13,1.2],[1.16,1.3],None)]==['within','overlap','outside','unavailable']
    groups=sample([6,2])
    for g in groups:
        if g['cell']==FORMAL[1] and g['mode']==plan.FINISH_FREE:
            g.update(seconds=20, successes=4)
    result=a.comparisons(groups)
    assert result['primary']['metrics']['seconds']['effect']==pytest.approx(math.sqrt(.5))
    assert result['interaction']['metrics']['successes']['effect']==.5


def test_unknown_sensitivity_keeps_broken_groups_out():
    groups = sample([1])
    for g in groups:
        g.update(unknown=1, exclusions=['unknown_request'], sensitivity_eligible=g['mode'] in plan.FREE)
    result = a.sensitivity(groups)
    for label, diff in [('worst_for_inflight', 0), ('best_for_inflight', 2)]:
        alt = result[label]
        assert alt['primary']['metrics']['successes']['effect']==diff
        assert alt['primary']['denominator']['pairs']==1 and alt['interaction']['denominator']['pairs']==0


def probe(root, cell, files, defect=None):
    run = plan.run_id(cell)
    order = [plan.NEW]
    lock = root / f'LOCK.{cell}.json'
    dump(lock, dict(cell_id=cell, cell=plan.POINTS[cell], selection=plan.SELECTION,
                    judgment=j.RULE, block=dict(order=[order], group_attempts=8)))
    rs, grades = [], {}
    writes_note = defect != 'note'
    source = 'b01-nw-a1'
    for n in range(1,9):
        rid = f'b01-nw-a{n}'
        stopped = n in ((2,) if defect=='stops' else (2,3))
        start = n if n <= 4 else 15+n
        rs.append(dict(id=rid, process=run, block=1, n=n, part='nw', kind='attempt', started=True, graded=True,
                       start_epoch=start, actor_status='stopped' if stopped else 'done',
                       ending='gave_up' if stopped else 'submitted', running_at_note_ready=False,
                       requests_after_note_ready=int(start>10), marks=[], note_delivered=writes_note and start>10))
        grades[run,rid] = None if defect=='missing' and n==8 else int(not (defect=='source' and n==1))
    states = {r['id']:'completed' for r in rs}
    if defect=='dirty':
        rs[-1]['marks']=['GRADE_FAILED']
        states[rs[-1]['id']]='grade_failed'
    count = 26 if defect=='cost' else 25
    with sqlite3.connect(files['haiku']) as db:
        for k in range(count):
            insert(db, run+str(k), run, rs[k%8]['id'])
    # Use the ledger's exact sum, including its floating point representation of $0.25.
    total = sum(.01 for _ in range(count))
    group = dict(group='b01-nw', mode=plan.NEW, finished=True, process=run, block=1, source_position=source,
                 first_start_epoch=1, note_ready_epoch=10 if writes_note else None, note_ready_seconds=9 if writes_note else None,
                 practice_seconds=30, writer=dict(state='note' if writes_note else 'no_note'),
                 total_usd=total, haiku_usd=total, peers_at_ready=[])
    block = dict(block=1, process=run, leg=1, finished=True, order=order, groups_started_order=order,
                 clean={plan.NEW:defect!='dirty'}, attempt_states={plan.NEW:states})
    review=dict(cell_id=cell, scores_read=False, reviewer_comment='locked probe', groups=[group], blocks=[block],
                rows=rs, processes=[dict(process=run, leg=1, terminal=True, abandoned=None, lock_sha256=a.digest(lock))])
    folder=root/cell
    dump(folder/a.PUBLIC,review)
    return folder, grades


def test_selection_public_gates_first_three_and_rejects(tmp_path):
    files=make_ledgers(tmp_path)
    defects=['dirty','missing','note','stops','source','cost',None,None,None,None]
    fixtures=[probe(tmp_path,c,files,d) for c,d in zip(plan.PROBES,defects)]
    reviews=[p for p,_ in reversed(fixtures)]
    values={k:v for _,grades in fixtures for k,v in grades.items()}
    opts=dict(locks=tmp_path, ledgers=files)
    pub=selection.select(reviews,public=True, score=lambda *_:pytest.fail('public read'), **opts)
    assert not pub['scores_read'] and 'taken' not in pub
    assert all(v.get('gates',{}).get('correct_source') is None for v in pub['candidates'].values())
    callback=lambda _,r:values[r['process'],r['id']]
    result=selection.select(reviews,score=callback,out=tmp_path/'out', **opts)
    assert a.read(tmp_path/'out/SELECTION.json')==result and result['taken']==[plan.EIG,*[
        c.replace('cp-','c1-') for c in plan.PROBES[6:9]]]
    assert result['open_formal'] and result['used_before']==[plan.EIG]
    for i,key in enumerate(['clean_and_scored','clean_and_scored','accepted_note','two_stops','correct_source','checker_cost']):
        candidate=result['candidates'][plan.PROBES[i]]
        assert [k for k,v in candidate['gates'].items() if not v]==[key]
    assert result['candidates'][plan.PROBES[10]]['status']=='没探查'
    with pytest.raises(FileExistsError):
        selection.select(reviews,score=lambda *_:pytest.fail('repeat read'),out=tmp_path/'out', **opts)
    none=selection.select([p for p,_ in fixtures[:6]],score=callback, **opts)
    assert none['taken']==[plan.EIG] and none['text']=='不开正式轮'
    with pytest.raises(ValueError, match='formal'):
        a.prepare(reviews, **opts)


def test_round_caps_and_haiku_left(tmp_path, monkeypatch):
    files=make_ledgers(tmp_path)
    run=plan.run_id(plan.TRIAL)
    with sqlite3.connect(files['haiku']) as db:
        insert(db,'1',run,'b01-nx-a2',state='unknown',reserved=77)
        insert(db,'2','rsi-bline2-low-eig1','b01-of-a1')
    dump(tmp_path/run/'WORK_START.json',dict(epoch=0))
    dump(tmp_path/run/'ABANDONED.json',dict(elapsed_seconds=1800))
    use=budget.round_use(files,tmp_path)
    assert use==dict(hours=.5, budget_usd=.25, haiku_usd=.25, max_requests=1,max_tokens=77)
    assert budget.haiku_left(plan.TRIAL,2,files['haiku'])==7.75
    caps=budget.ROUND_CAPS
    assert caps==dict(hours=60,budget_usd=45.,haiku_usd=16.,max_requests=70000,max_tokens=1500000000)
    assert budget.HAIKU_CEILING_USD==99.
    assert set(budget.room(use,caps,60,16.))==set(caps)
    assert budget.room(use,budget.CELL_LIMITS[plan.TRIAL],2.5,8)==[]
    calls=[]
    def fake(cell,leg):
        calls.append((cell,leg))
        return len(calls)<2
    monkeypatch.setattr(drive,'leg',fake)
    assert drive.main(drive.parse([plan.TRIAL+':2',*FORMAL]))==1
    assert calls==[(plan.TRIAL,2),(FORMAL[0],1)]


def test_real_ledger_shapes_resends_504_unknowns_and_note_cutoff(tmp_path):
    ledgers = make_ledgers(tmp_path)
    run, name = plan.run_id(FORMAL[0]), 'b01-fx'
    lane = name + '-a2'
    with sqlite3.connect(ledgers['luna']) as db:
        insert(db, 'gateway', run, lane, state='unknown_released', http_status=504, input_bound=32,
               audit=dict(kind='broke', resent=True))
        insert(db, 'cut', run, lane, state='unknown_released', http_status=200, input_bound=12,
               audit=dict(kind='broke', resent=True))
        insert(db, 'reply', run, 'writer-' + name + '-r2', created=5, tokens=9)
        insert(db, 'loose', run, None, state='pending', created=6)
        insert(db, 'ignore', 'screen', lane)
    with sqlite3.connect(ledgers['haiku']) as db:
        insert(db, 'error', run, lane, op='/messages', state='unknown_released', http_status=503,
               reserved=1_032_000, audit=dict(kind='haiku_error_status', status=503, resent=True))
        insert(db, 'counter', run, lane, op='/messages/count_tokens', state='unknown_released', http_status=529,
               reserved=0, audit=dict(kind='haiku_error_status', status=529, resent=True))
        insert(db, 'last', run, lane, op='/messages', state='unknown_released', http_status=500, reserved=12345,
               created=6, audit=dict(kind='haiku_error_status', status=500, resent=False))
        insert(db, 'haiku_504', run, lane, op='/messages', state='unknown_released', http_status=504, created=7)
    key = run, name
    ac = accounting.ledger([run], {key: dict(note_ready_epoch=5, first_start_epoch=0, practice_seconds=10)}, ledgers)
    assert {e['request_id']: e['kind'] for e in ac.events} == dict(
        gateway='gateway_504_no_stream', cut='broke', error='haiku_error_503', counter='haiku_error_529',
        last='haiku_error_500', loose='unknown', haiku_504='unknown')
    early = ac.before_note[key]
    assert early['tokens'] == 1_000_044 and early['tokens_upper'] == 1_000_044 + 32_000 + 2 * 128_000
    assert early['requests'] == early['resent'] == 4 and early['count_requests'] == 1 and early['unknown'] == 0
    assert ac.groups[key]['tokens'] == early['tokens'] + 9 + 12345 + 100
    assert ac.groups[key]['requests'] == 7 and ac.groups[key]['unknown'] == 2
    assert ac.groups[key]['usd'] == pytest.approx(.25*6+.01) and ac.uncertain_groups == {key}
    assert len(ac.unassigned) == 1 and ac.unassigned[0]['request_id'] == 'loose'


def test_resent_haiku_error_is_booked_at_the_counted_input(tmp_path):
    ledgers = make_ledgers(tmp_path)
    run, name = plan.run_id(FORMAL[0]), 'b01-nx'
    lane = name + '-a3'
    with sqlite3.connect(ledgers['haiku']) as db:
        insert(db, 'count', run, lane, op='/messages/count_tokens', created=1, tokens=0, reserved=0,
               counted_input_tokens=5000)
        insert(db, 'other-lane', run, name + '-a4', op='/messages/count_tokens', created=2, tokens=0, reserved=0,
               counted_input_tokens=9)
        insert(db, 'error', run, lane, op='/messages', state='unknown_released', http_status=503, created=3,
               reserved=1_032_000, audit=dict(kind='haiku_error_status', status=503, resent=True))
        insert(db, 'again', run, lane, op='/messages', created=4, tokens=5100, reserved=1_032_000)
    ac = accounting.ledger([run], {}, ledgers)
    cost = ac.groups[run, name]
    assert cost['tokens'] == 5000 + 5100 and cost['tokens_upper'] == 5000 + 32_000 + 5100
    assert cost['resent'] == 1 and cost['unknown'] == 0 and cost['count_requests'] == 2   # both lanes are b01-nw


def test_interaction_must_pass_same_endpoint():
    result=a.comparisons(sample([6,6],free=(.95,0),stop=(.95,-1)))
    assert result['primary']['passed']['seconds'] and not result['primary']['passed']['successes']
    assert result['interaction']['passed']==dict(seconds=False,successes=True)
    assert result['reading']=='free_only'


def test_overlap_is_a_caveat_not_a_reading():
    # Claude's review, 2026-11-23: only an interval wholly outside the band gives the reading 'outside'.
    primary = dict(sufficient=True, passed=dict(seconds=True, successes=False, tokens=False),
                   denominator=dict(tasks=dict(a=1, b=2, c=3)))
    condition = dict(sufficient=True, passed=dict(seconds=True, successes=False))
    for ranges, key, imprecise in ((dict(seconds='within', successes='within'), 'conditional', False),
                                   (dict(seconds='overlap', successes='within'), 'conditional', True),
                                   (dict(seconds='within', successes='unavailable'), 'conditional', False),
                                   (dict(seconds='outside', successes='overlap'), 'outside', False)):
        out = j.interpret(primary, condition, dict(ranges=ranges))
        assert out['reading'] == key and out['stop_imprecise'] is imprecise
        assert (j.OVERLAP in out['text']) is imprecise

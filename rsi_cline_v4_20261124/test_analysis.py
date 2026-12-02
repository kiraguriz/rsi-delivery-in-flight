"""Known-answer C-line statistics, probe selection and ledger classifications."""
import json
import math
from pathlib import Path
import sqlite3

import pytest

from rsi_bline_v2_20261118.test_analysis import make_ledgers, insert, dump
from . import accounting, analyze as a, budget, drive, judgment as j, plan, selection

FORMAL = [plan.EIG, 'c4-medium-lste']
THIRD = 'synthetic-third-task'


def fixture_lock_open(root):
    # Exercise the same exclusive write, byte digest and read on a fixture filename.
    original = Path.open

    def open_file(path, *args, **kwargs):
        if path.parent == root and path.match('LOCK.*.json'):
            path = path.with_suffix('.fixture')
        return original(path, *args, **kwargs)

    return open_file


@pytest.fixture
def fixture_locks(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'open', fixture_lock_open(tmp_path))


@pytest.fixture
def third_task(monkeypatch):
    # The general statistical rules still cover three tasks. Only these unit tests add one.
    monkeypatch.setitem(plan.POINTS, THIRD, dict(plan.POINTS[FORMAL[1]], task=THIRD))



def sample(sizes, free=(.5, 1), stop=(1., 0), tokens=(.5,.5)):
    groups = []
    for cell, n in zip([*FORMAL, THIRD], sizes):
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


def test_both_token_accounts_and_holm(third_task):
    res = a.comparisons(sample([6,6], tokens=(.5, 2)))['primary']
    assert res['metrics']['tokens']['test']['p']==1/400
    assert res['p_raw']['tokens']==1 and not res['passed']['tokens']
    assert res['p_holm']==dict(seconds=3/400, successes=3/400, tokens=1)
    result = a.comparisons(sample([6]*3))
    assert result['primary']['metrics']['tokens']['test']['assignments']==20**3
    assert result['interaction']['metrics']['seconds']['test']['p']==1/2**18


@pytest.mark.parametrize(('sizes','enough'), [([],False), ([6],False), ([5,4],False), ([5,5],True), ([6,5,1],True)])
def test_minimum_and_task_weight(sizes, enough, third_task):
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


@pytest.mark.parametrize(('defect', 'failed_gate'), [
    ('dirty', 'clean_and_scored'), ('missing', 'clean_and_scored'), ('note', 'accepted_note'),
    ('stops', 'two_stops'), ('source', 'correct_source'), ('cost', 'checker_cost'), (None, None),
])
def test_selection_public_gates_and_result(tmp_path, fixture_locks, defect, failed_gate):
    files = make_ledgers(tmp_path)
    cell, = plan.PROBES
    review, grades = probe(tmp_path, cell, files, defect)
    opts = dict(locks=tmp_path, ledgers=files)
    public = selection.select([review], public=True, score=lambda *_: pytest.fail('public read'), **opts)
    assert not public['scores_read'] and 'taken' not in public
    assert public['candidates'][cell]['gates']['correct_source'] is None
    result = selection.select([review], score=lambda _, r: grades[r['process'], r['id']], out=tmp_path/'out', **opts)
    assert a.read(tmp_path/'out/SELECTION.json') == result
    assert result['schema'] == 'rsi-cline/4-selection' and result['used_before'] == [plan.EIG]
    assert list(result['candidates']) == [cell]
    candidate = result['candidates'][cell]
    assert [k for k, v in candidate['gates'].items() if not v] == ([failed_gate] if defect else [])
    assert candidate['passed'] == result['open_formal'] == (defect is None)
    assert result['taken'] == ([plan.EIG] if defect else FORMAL)
    with pytest.raises(FileExistsError):
        selection.select([review], score=lambda *_: pytest.fail('repeat read'), out=tmp_path/'out', **opts)
    with pytest.raises(ValueError, match='formal'):
        a.prepare([review], **opts)


def test_selection_rejects_previous_probe(tmp_path):
    dump(tmp_path/a.PUBLIC, dict(cell_id='cq-medium-lste'))
    with pytest.raises(ValueError, match='Unknown'):
        selection.select([tmp_path], score=lambda *_: pytest.fail('old probe scored'))


def test_round_caps_and_haiku_left(tmp_path, monkeypatch):
    files=make_ledgers(tmp_path)
    probe_cell = plan.PROBES[0]
    run, old = plan.run_id(probe_cell), plan.run_id(plan.EIG, 2)
    with sqlite3.connect(files['haiku']) as db:
        insert(db,'1',run,'b01-nx-a2',state='unknown',reserved=77)
        insert(db,'2','rsi-bline2-low-eig1','b01-of-a1')
        insert(db,'3',old,'b01-nx-a2',tokens=23)
    with sqlite3.connect(files['luna']) as db:
        insert(db,'4',old,'b01-nx-a2',tokens=31)
    v2, v3 = 'rsi-cline2-cq-medium-lste-1', 'rsi-cline3-mq-medium-lste-1'
    with sqlite3.connect(files['luna']) as db:
        insert(db, 'v2', v2, 'b01-nw-a1', tokens=17)
        insert(db, 'v3', v3, 'b01-nw-a1', tokens=42)
    muse = tmp_path/'muse.sqlite'
    with sqlite3.connect(files['haiku']) as source, sqlite3.connect(muse) as db:
        source.backup(db)
        db.execute('DELETE FROM calls')
        insert(db, 'muse', v3, 'b01-nw-a1', state='unknown', reserved=105)
        insert(db, 'unrelated', 'screen', 'b01-nw-a1')
    monkeypatch.setattr(budget, 'LEDGERS', files)
    monkeypatch.setattr(budget, 'MUSE_LEDGER', muse)
    dump(tmp_path/v2/'WORK_START.json', dict(epoch=30))
    dump(tmp_path/v3/'WORK_START.json', dict(epoch=0))
    dump(tmp_path/v3/'CLEANUP.json', dict(elapsed_seconds=120))
    dump(tmp_path/old/'WORK_START.json',dict(epoch=0))
    dump(tmp_path/old/'CLEANUP.json',dict(elapsed_seconds=900))
    dump(tmp_path/'other-run'/'WORK_START.json',dict(epoch=1))
    dump(tmp_path/run/'WORK_START.json',dict(epoch=0))
    dump(tmp_path/run/'ABANDONED.json',dict(elapsed_seconds=1800))
    use=budget.round_use(out_root=tmp_path, now=810)
    assert use==pytest.approx(dict(hours=1, budget_usd=.54, haiku_usd=.26, max_requests=6,max_tokens=295))
    assert budget.haiku_left(probe_cell,2,files['haiku'])==7.75
    caps=budget.ROUND_CAPS
    assert caps==dict(hours=60,budget_usd=45.,haiku_usd=16.,max_requests=70000,max_tokens=1500000000)
    assert budget.HAIKU_CEILING_USD==99.
    assert set(budget.room(use,caps,60,16.))==set(caps)
    assert budget.room(use,budget.CELL_LIMITS[probe_cell],2.5,8)==[]
    calls=[]
    def fake(cell,leg):
        calls.append((cell,leg))
        return len(calls)<2
    monkeypatch.setattr(drive,'leg',fake)
    assert drive.main(drive.parse([probe_cell+':2',*FORMAL[1:]]))==1
    assert calls==[(probe_cell,2),(FORMAL[1],1)]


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


def formal_review(root, cell, files):
    """Six synthetic blocks. Use the historical lock for EIG and a fixture lock for new cells."""
    schedule = list(map(list, plan.schedule(cell)))
    if cell == plan.EIG:
        lock = a.v1.HERE / f'LOCK.{cell}.json'
    else:
        lock = root / f'LOCK.{cell}.json'
        dump(lock, dict(cell_id=cell, cell=plan.POINTS[cell], selection=plan.SELECTION,
                        judgment=j.RULE, block=dict(order=schedule, group_attempts=8)))
    run = plan.run_id(cell)
    blocks, groups, rows = [], [], []
    with sqlite3.connect(files['luna']) as db:
        for number, order in enumerate(schedule, 1):
            blocks.append(dict(block=number, leg=1, process=run, finished=True, order=order,
                               groups_started_order=order, clean=dict.fromkeys(order, True)))
            for mode in order:
                short = plan.SHORT[mode]
                gid = f'b{number:02d}-{short}'
                groups.append(dict(block=number, mode=mode, group=gid, process=run, finished=True,
                                   total_usd=.01, haiku_usd=0., practice_seconds=30))
                insert(db, run+gid, run, gid+'-a1')
                for n in range(1, 9):
                    rows.append(dict(id=f'{gid}-a{n}', block=number, part=short, n=n, process=run, kind='attempt',
                                     started=True, graded=True, marks=[], running_at_note_ready=False))
    folder = root / cell
    dump(folder/a.PUBLIC, dict(cell_id=cell, scores_read=False, reviewer_comment='synthetic formal review',
                               processes=[dict(process=run, leg=1, terminal=True, lock_sha256=a.digest(lock))],
                               rows=rows, groups=groups, blocks=blocks))
    return folder


def test_combined_analysis_through_public_locks(tmp_path, fixture_locks):
    files = make_ledgers(tmp_path)
    cells = FORMAL
    reviews = [formal_review(tmp_path, cell, files) for cell in cells]
    selected = tmp_path/'SELECTION.json'
    dump(selected, dict(taken=cells))

    def score(_, row):
        # A and B tie on EIG. B has three more successes than A on the new task.
        return int(row['n'] <= (7 if row['part'] == 'of' and row['process'] != plan.run_id(plan.EIG) else 4))

    opts = dict(locks=tmp_path, ledgers=files, selection=selected, score=score, score2=score)
    out = a.analyze(tmp_path/'out', reviews, **opts)
    assert out == a.read(tmp_path/'out/ANALYSIS.json')
    assert out['formal']['primary']['denominator']['pairs'] == 6 * len(cells)
    assert out['new_only']['interaction']['denominator']['pairs'] == 6
    stop, final = out['stop_successes_new'], out['final']
    assert stop['denominator']['pairs'] == 6
    assert stop['effect'] == 3 and stop['ci95'] == [3, 3] and stop['p'] == 1 / 20
    assert not stop['sufficient'] and not stop['passed']
    assert not out['new_only']['sufficient'] and stop['text'] == out['new_only']['text'] == j.TEXT['incomplete']
    assert final['source'] == 'formal'
    assert final['text'] == out['formal']['text'] + '其中 largest-eigenval 那一格的分是定第二批之前读过的。'


def test_disagreement_and_unsuccessful_replication(third_task):
    groups = sample([6, 6, 6])
    for group in groups:
        if group['cell'] == plan.EIG and group['mode'] == plan.FINISH:
            group['successes'] += 4
    result = a.batch_readings(groups)
    assert result['formal']['reading'] == 'outside'
    assert result['new_only']['reading'] == 'conditional'
    assert result['final']['reading'] == 'conditional' and result['final']['agrees_with_formal'] is False
    stop = result['stop_successes_new']
    assert stop['sufficient'] and not stop['passed'] and stop['p'] == 1
    assert stop['text'] == 'largest-eigenval 上看到的多做对 2.4 次，在新题上没有测出来。'


def test_new_task_pair_minima_are_comparison_specific(third_task):
    groups = sample([5, 5, 5], stop=(1., 2))
    for group in groups:
        if group['cell'] == THIRD and group['block'] == 1 and group['mode'] == plan.NEW_FREE:
            group['exclusions'] = ['unclean_group']
    result = a.batch_readings(groups)
    assert result['new_only']['text'] == j.TEXT['incomplete'] and result['final']['source'] == 'formal'
    assert result['stop_successes_new']['sufficient'] and result['stop_successes_new']['passed']


def test_historical_public_review_and_lock():
    folder = a.HERE.parent / 'rsi_cline_eig_result_v1_20261124' / plan.EIG
    cells = a.load_reviews([folder], a.HERE)
    assert cells[plan.EIG]['processes'] == [plan.run_id(plan.EIG, n) for n in (1, 2)]

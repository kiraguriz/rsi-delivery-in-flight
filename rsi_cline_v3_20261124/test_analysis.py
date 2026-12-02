"""Known-answer C-line statistics, probe selection and ledger classifications."""
import json
import math
import sqlite3

import pytest

from rsi_bline_v2_20261118.test_analysis import insert, dump
from .fixtures import make_ledgers
from . import accounting, analyze as a, budget, drive, judgment as j, plan, selection

CHECKER = budget.CHECKER
FORMAL = [plan.EIG, 'c2-none-relog', 'm2-medium-lste']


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
    result = a.comparisons(sample([6]*3))
    assert result['primary']['metrics']['tokens']['test']['assignments']==20**3
    assert result['interaction']['metrics']['seconds']['test']['p']==1/2**18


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
    dump(lock, dict(cell_id=cell, schema='rsi-cline/3-lock', checker=CHECKER, cell=plan.POINTS[cell], selection=plan.SELECTION,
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
    with sqlite3.connect(files['muse']) as db:
        for k in range(count):
            insert(db, run+str(k), run, rs[k%8]['id'])
    # Use the ledger's exact sum, including its floating point representation of $0.25.
    total = sum(.01 for _ in range(count))
    group = dict(group='b01-nw', mode=plan.NEW, finished=True, process=run, block=1, source_position=source,
                 first_start_epoch=1, note_ready_epoch=10 if writes_note else None, note_ready_seconds=9 if writes_note else None,
                 practice_seconds=30, writer=dict(state='note' if writes_note else 'no_note'),
                 total_usd=total, checker='muse', checker_usd=total, peers_at_ready=[])
    block = dict(block=1, process=run, leg=1, finished=True, order=order, groups_started_order=order,
                 clean={plan.NEW:defect!='dirty'}, attempt_states={plan.NEW:states})
    review=dict(cell_id=cell, checker=CHECKER, scores_read=False, reviewer_comment='locked probe', groups=[group], blocks=[block],
                rows=rs, processes=[dict(process=run, leg=1, checker=CHECKER, terminal=True, abandoned=None, lock_sha256=a.digest(lock))])
    folder=root/cell
    dump(folder/a.PUBLIC,review)
    return folder, grades


def test_selection_public_gates_and_rejects(tmp_path):
    files = make_ledgers(tmp_path)
    selected = tmp_path / 'SELECTION.json'
    cell = plan.MUSE_PROBES[0]
    dump(selected, dict(taken=[plan.EIG, cell.replace('mq-', 'c2-')]))
    snapshot = selected.read_bytes()
    for defect, gate in [('dirty', 'clean_and_scored'), ('missing', 'clean_and_scored'), ('note', 'accepted_note'),
                         ('stops', 'two_stops'), ('source', 'correct_source'), ('cost', 'checker_cost'), (None, None)]:
        root = tmp_path / str(defect)
        root.mkdir()
        folder, grades = probe(root, cell, make_ledgers(root), defect)
        opts = dict(locks=root, ledgers={p: root / f'{p}.sqlite' for p in files}, selection=selected)
        def forbidden(*_):
            pytest.fail('unexpected score read')
        public = selection.select(folder, public=True, score=forbidden, **opts)
        assert public['passed'] is None and public['gates']['correct_source'] is None
        target = root / f'MUSE_PROBE.{cell}.json'
        result = selection.select(folder, out=root, score=lambda _, r: grades[r['process'],r['id']], **opts)
        assert target.is_file() and a.read(target) == result and result['passed'] == (defect is None)
        assert [k for k,v in result['gates'].items() if not v] == ([gate] if gate else [])
        with pytest.raises(FileExistsError):
            selection.select(folder, out=root, score=forbidden, **opts)
        with pytest.raises(ValueError, match='formal'):
            a.prepare([folder], locks=root, ledgers=opts['ledgers'])
    assert selected.read_bytes() == snapshot
    dump(selected, dict(taken=[plan.EIG, 'c2-medium-lste']))
    with pytest.raises(ValueError, match='absent'):
        selection.select(folder, score=forbidden, **opts)


def test_round_caps_and_muse_left(tmp_path, monkeypatch):
    files=make_ledgers(tmp_path)
    probe_cell = plan.MUSE_PROBES[0]
    run, old = plan.run_id(probe_cell), plan.run_id(plan.EIG, 2)
    with sqlite3.connect(files['muse']) as db:
        insert(db,'1',run,'b01-nx-a2',state='unknown',reserved=77)
        insert(db,'2','rsi-bline2-low-eig1','b01-of-a1')
    with sqlite3.connect(files['haiku']) as db:
        insert(db,'5',plan.run_id(plan.PROBES[0]),'b01-nw-a1',tokens=12)
        insert(db,'3',old,'b01-nx-a2',tokens=23)
    with sqlite3.connect(files['luna']) as db:
        insert(db,'4',old,'b01-nx-a2',tokens=31)
    dump(tmp_path/old/'WORK_START.json',dict(epoch=0))
    dump(tmp_path/old/'CLEANUP.json',dict(elapsed_seconds=900))
    dump(tmp_path/'other-run'/'WORK_START.json',dict(epoch=1))
    dump(tmp_path/run/'WORK_START.json',dict(epoch=0))
    dump(tmp_path/run/'ABANDONED.json',dict(elapsed_seconds=1800))
    use=budget.round_use(files,tmp_path)
    assert use==pytest.approx(dict(hours=.75, budget_usd=.28, haiku_usd=.02, muse_usd=.25, max_requests=4,max_tokens=143))
    assert budget.muse_left(probe_cell,2,files['muse'])==3.75
    caps=budget.ROUND_CAPS
    assert caps==dict(hours=60,budget_usd=45.,haiku_usd=16.,muse_usd=20.,max_requests=70000,max_tokens=1500000000)
    assert budget.MUSE_CEILING_USD==140.
    assert set(budget.room(use,caps,60,20.))==set(caps)-{'haiku_usd'}
    assert budget.room(use,budget.CELL_LIMITS[probe_cell],2.5,4)==[]
    calls=[]
    def fake(cell,leg):
        calls.append((cell,leg))
        return len(calls)<2
    monkeypatch.setattr(drive,'leg',fake)
    assert drive.main(drive.parse([probe_cell+':2',FORMAL[2]]))==1
    assert calls==[(probe_cell,2),(FORMAL[2],1)]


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
    muse = plan.POINTS[cell]['checker'] == 'muse'
    identity = dict(checker=CHECKER) if muse else {}
    if cell == plan.EIG:
        lock = a.v1.HERE / f'LOCK.{cell}.json'
    else:
        lock = root / f'LOCK.{cell}.json'
        dump(lock, dict(cell_id=cell, schema='rsi-cline/3-lock' if muse else 'rsi-cline/2-lock',
                        **identity, cell=plan.POINTS[cell] if muse else a.v2.plan.POINTS[cell], selection=plan.SELECTION,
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
                                   total_usd=.01, practice_seconds=30,
                                   **(dict(checker='muse', checker_usd=0.) if muse else dict(haiku_usd=0.))))
                insert(db, run+gid, run, gid+'-a1')
                for n in range(1, 9):
                    rows.append(dict(id=f'{gid}-a{n}', block=number, part=short, n=n, process=run, kind='attempt',
                                     started=True, graded=True, marks=[], running_at_note_ready=False))
    folder = root / cell
    dump(folder/a.PUBLIC, dict(cell_id=cell, **identity, scores_read=False, reviewer_comment='synthetic formal review',
                               processes=[dict(process=run, leg=1, **identity, terminal=True, lock_sha256=a.digest(lock))],
                               rows=rows, groups=groups, blocks=blocks))
    return folder


@pytest.mark.parametrize('new_count', [1, 2])
def test_combined_analysis_through_public_locks(tmp_path, new_count, monkeypatch):
    monkeypatch.setattr(a.v2, 'HERE', tmp_path)
    files = make_ledgers(tmp_path)
    cells = FORMAL[:1 + new_count]
    reviews = [formal_review(tmp_path, cell, files) for cell in cells]
    selected = tmp_path/'SELECTION.json'
    dump(selected, dict(taken=[c.replace('m2-', 'c2-') for c in cells]))

    def score(_, row):
        # A and B tie on EIG. B has three more successes than A on both new tasks.
        return int(row['n'] <= (7 if row['part'] == 'of' and row['process'] != plan.run_id(plan.EIG) else 4))

    opts = dict(locks=tmp_path, ledgers=files, selection=selected, score=score, score2=score)
    out = a.analyze(tmp_path/'out', reviews, **opts)
    assert out == a.read(tmp_path/'out/ANALYSIS.json')
    assert out['checkers'] == {plan.POINTS[c]['task']: plan.POINTS[c]['checker'] for c in cells}
    assert all(out['per_cell'][c]['checker'] == plan.POINTS[c]['checker'] for c in cells)
    with pytest.raises(ValueError, match='same point'):
        a.selected_cells(selected, [FORMAL[1], FORMAL[1].replace('c2-', 'm2-')])
    assert out['formal']['primary']['denominator']['pairs'] == 6 * len(cells)
    assert out['new_only']['interaction']['denominator']['pairs'] == 6 * new_count
    stop, final = out['stop_successes_new'], out['final']
    assert stop['denominator']['pairs'] == 6 * new_count
    assert stop['effect'] == 3 and stop['ci95'] == [3, 3] and stop['p'] == 20 ** -new_count
    if new_count == 2:
        assert stop['sufficient'] and stop['passed'] and stop['text'] == '带停止工具时，在途送达让组内做对更多，在新题上重现了。'
        assert out['new_only']['sufficient'] and final['source'] == 'new_only'
        assert final['agrees_with_formal'] and final['text'].startswith(out['new_only']['text'])
    else:
        assert not stop['sufficient'] and not stop['passed']
        assert not out['new_only']['sufficient'] and stop['text'] == out['new_only']['text'] == j.TEXT['incomplete']
        assert final['source'] == 'formal'
        assert final['text'] == out['formal']['text'] + '其中 largest-eigenval 那一格的分是定第二批之前读过的。'


def test_disagreement_and_unsuccessful_replication():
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


def test_new_task_pair_minima_are_comparison_specific():
    groups = sample([5, 5, 5], stop=(1., 2))
    for group in groups:
        if group['cell'] == FORMAL[2] and group['block'] == 1 and group['mode'] == plan.NEW_FREE:
            group['exclusions'] = ['unclean_group']
    result = a.batch_readings(groups)
    assert result['new_only']['text'] == j.TEXT['incomplete'] and result['final']['source'] == 'formal'
    assert result['stop_successes_new']['sufficient'] and result['stop_successes_new']['passed']


def test_historical_public_review_and_lock():
    folder = a.HERE.parent / 'rsi_cline_eig_result_v1_20261124' / plan.EIG
    cells = a.load_reviews([folder], a.HERE)
    assert cells[plan.EIG]['processes'] == [plan.run_id(plan.EIG, n) for n in (1, 2)]


@pytest.mark.parametrize('trial', list(plan.TRIALS))
def test_trial_comparison_from_locked_evidence(tmp_path, trial):
    from . import trial_compare
    files = make_ledgers(tmp_path)
    historical = formal_review(tmp_path, plan.EIG, files)
    # Work with a single-block trial. Both sides have the same kinds of public evidence.
    folder = formal_review(tmp_path, trial, files)
    mode = plan.TRIALS[trial]
    short = plan.SHORT[mode]
    for cell, f in ((trial, folder), (plan.EIG, historical)):
        path = f / a.PUBLIC
        value = a.read(path)
        run = plan.run_id(cell)
        checker = plan.POINTS[cell]['checker']
        for g in value['groups']:
            if g['mode'] != mode:
                continue
            g.update(note_ready_epoch=15, note_ready_seconds=10, writer={'state':'note'})
            group = g['group']
            with sqlite3.connect(files[checker]) as db:
                insert(db, run+group+'cut', run, group+'-a1')
                insert(db, run+group+'lost', run, group+'-a2', state='unknown')
            g.update(total_usd=.27)
            g['haiku_usd' if checker == 'haiku' else 'checker_usd'] = .26
            value['processes'][0].setdefault('known_reply_cuts', []).append(
                dict(provider=checker, request_id=run+group+'cut', kind='cap_truncation', attempt=1))
        for row in value['rows']:
            if row['part'] != short:
                continue
            accepted = row['n'] == 1
            row['ending'] = 'submitted' if accepted else 'limit' if mode in plan.FREE else 'gave_up'
            pos = tmp_path/run/'positions'/row['id']
            actions = pos / 'transport/luna/EVENTS.jsonl'
            actions.parent.mkdir(parents=True)
            actions.write_text(json.dumps(dict(kind='framework_action', role='target', function='done'))+'\n')
            it = pos/'actor/iter_01'
            it.mkdir(parents=True)
            (it/'checks.json').touch()
            (it/'verify2.json').write_text(json.dumps(dict(verdict='pass' if accepted else 'wrong',
                                                           findings='fixture'), indent=2))
        dump(path, value)
    opts = dict(locks=tmp_path, ledgers=files, data=tmp_path)
    result = trial_compare.compare(folder, historical, **opts)
    assert result['scores_read'] is False
    row = result['muse']
    assert row['submitted'] == 8 and row['approved'] == 1
    assert row['note'] and row['ready_seconds'] == 10
    assert row['gave_up'] + row['limit'] == 7
    assert row['checker_usd'] == .26 and row['checker_requests'] == 2
    assert row['unknown_requests'] == row['output_cuts'] == 1
    for field in ('submitted', 'approved', 'ready_seconds', 'unknown_requests', 'output_cuts'):
        assert result['haiku_ranges'][field] == dict(n=6, min=row[field], median=row[field], max=row[field])
    seen = []
    def score(_, row):
        seen.append((row['process'], row['id']))
        return 1
    graded = trial_compare.compare(folder, historical, first_score=score, **opts)
    assert graded['muse']['approved_correct'] == 1 and len(seen) == 7
    assert all(rid.endswith('-a1') for _, rid in seen)


def test_selected_coverage_preserves_haiku_order_and_limit(tmp_path):
    path = tmp_path / 'SELECTION.json'
    top = [c.replace('cq-', 'c2-') for c in plan.PROBES[:4]]
    dump(path, dict(taken=[plan.EIG, *top[:3]]))
    coverage = a.selected_cells(path, [top[1].replace('c2-', 'm2-'), plan.EIG])
    assert coverage['selected'] == [plan.EIG, top[0], top[1].replace('c2-', 'm2-'), top[2]]
    assert coverage['missing'] == [top[0], top[2]]
    with pytest.raises(ValueError):
        a.selected_cells(path, [top[3].replace('c2-', 'm2-')])
    dump(path, dict(taken=[plan.EIG, *top]))
    with pytest.raises(ValueError):
        a.selected_cells(path, [])
    dump(path, dict(taken=[plan.EIG]))
    with pytest.raises(ValueError, match='did not open'):
        a.selected_cells(path, [])

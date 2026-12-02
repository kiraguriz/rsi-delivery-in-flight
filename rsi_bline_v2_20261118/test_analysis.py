"""Hand-checkable allocations, temporary ledgers and score callbacks. No runtime or score files."""
from itertools import product
import json
import sqlite3

import pytest

from . import accounting, analyze as a, judgment as j, plan

CELLS = list(plan.POINTS)[:4]


def sample(sizes, *, time=1, right=1, token=1, upper=None):
    out = []
    for cell, size in zip(CELLS, sizes):
        for block, order in enumerate(plan.schedule(plan.POINTS[cell]['seed'])[:size], 1):
            base = dict(seconds=4, successes=4, tokens=4, tokens_upper=16)
            other = dict(seconds=4 * 2**time, successes=4-right, tokens=4 * 2**token,
                         tokens_upper=16 * 2**(token if upper is None else upper))
            out.append(j.Pair(cell, block, order.index(plan.FINISH) < order.index(plan.NEW), base, other))
    return out


@pytest.mark.parametrize(('time', 'right', 'upper', 'reading', 'passes'), [
    (1, 1, 1, 'both', True), (1, -1, -1, 'time_only', False), (-1, 1, -1, 'successes_only', False),
    (-1, -1, 1, 'neither', True)])
def test_primary_readings_two_full_token_tests(time, right, upper, reading, passes):
    result = j.comparison(sample([8]*3, time=time, right=right, upper=upper), primary=True)
    m = result['metrics']
    assert result['sufficient'] and result['reading'] == reading
    assert result['denominator']['pairs'] == 24
    for name, sign in [('seconds', time), ('tokens', 1), ('tokens_upper', upper), ('successes', right)]:
        expected = (1 / 70**3) if sign == 1 else 1.
        assert m[name]['test']['p'] == expected and m[name]['test']['assignments'] == 70**3
        assert m[name]['ci95'] == pytest.approx([m[name]['effect']] * 2)
    assert result['p_raw']['tokens'] == max(m[k]['test']['p'] for k in ('tokens', 'tokens_upper'))
    assert result['passed']['tokens'] is passes
    assert m['seconds']['effect'] == pytest.approx(2.**-time) and m['successes']['effect'] == right


@pytest.mark.parametrize('sizes', [[8, 8], [5]*4, [8, 8, 4, 4], [8, 8, 5], [6, 6, 5, 5], []])
def test_pair_minima(sizes):
    result = j.comparison(sample(sizes), primary=True)
    assert result['reading'] == 'incomplete' and not any(result['passed'].values())
    assert result['denominator']['pairs'] == sum(sizes)


@pytest.mark.parametrize('sizes', [[6, 6, 6], [8, 8, 7], [8, 8, 6, 2]])
def test_three_tasks_with_six_pairs_each_suffice(sizes):
    # Set 2026-11-19: with exactly three tasks a broken block no longer leaves the round without a judgment.
    assert j.MIN_PAIRS == 18
    result = j.comparison(sample(sizes), primary=True)
    assert result['sufficient'] and result['reading'] != 'incomplete'


def test_exact_ties_restricted_missing_counts_and_equal_task_weight():
    # For each task enumerate +/- labels by hand, then multiply the small distributions.
    # Task 1 has one early among 3 with first-slot contrasts 3,1,-2.
    # Task 2 has one early among 2 with first-slot contrasts -1,4.
    vals = [([3, -1, 2], [True, False, False]), ([-1, -4], [True, False])]
    observed = ((3-1+2)/3 + (-1-4)/2)/2
    allowed = list(product([4/3, 0, -2], [-2.5, 2.5]))
    assert j.exact(vals, observed) == dict(at_least_observed=sum((x+y)/2 >= observed for x,y in allowed),
                                           assignments=6, p=4/6)
    # Half favorable, half unfavorable; every allowed relabeling ties the observed zero.
    assert j.exact([([1, 1, -1, -1], [True, True, False, False])], 1e-15)['p'] == 1
    ps = sample([8, 1])
    ps[-1].right['seconds'] = 32
    result = j.metric(ps, 'seconds', test=True)
    assert result['effect'] == pytest.approx(.25)  # geometric mean of 1/2 and 1/8, equal task weights
    assert result['ci95'] is None and result['interval_status'] == 'single_pair_in_task'
    assert result['test']['assignments'] == 70
    assert j.holm(dict(a=.01, b=.03, c=.031)) == dict(a=.03, b=.06, c=.06)


def test_four_full_tasks_count_exactly_without_expanding_the_product():
    metric = j.metric(sample([8]*4), 'tokens', test=True)
    assert metric['test'] == dict(at_least_observed=1, assignments=70**4, p=1/70**4)


def test_percentile_bootstrap_reproducible_and_interpolated():
    assert j.percentile([0, 10], .025) == pytest.approx(.25)
    ps = sample([2])
    ps[1].right['successes'] = 5
    m = j.metric(ps, 'successes', test=False)
    assert m == j.metric(ps[::-1], 'successes', test=False)
    assert m['effect'] == 0 and m['ci95'] == [-1., 1.]


def test_native_outcome_uses_first_grade_and_requires_a_binary_reward(tmp_path, monkeypatch):
    path = tmp_path / 'leg/positions/b01-of-a1/grading/SCORE.json'
    row = dict(process='leg', id='b01-of-a1')
    replies = iter([{'rewards': {'reward': 0}}, {'rewards': {'reward': 1.0}}, {'rewards': {'reward': True}},
                    None, {}, {'rewards': {'reward': .5}}])
    def fixture(p):
        assert p == path
        return next(replies)
    monkeypatch.setattr(a, 'read', fixture)
    assert [a.native_score(tmp_path, row) for _ in range(6)] == [0, 1, None, None, None, None]


def make_ledgers(root):
    files = {p: root / (p + '.sqlite') for p in ('luna', 'haiku')}
    for file in files.values():
        with sqlite3.connect(file) as db:
            db.execute('CREATE TABLE calls(id TEXT PRIMARY KEY,run_id,operation,state,reserved_usd,reserved_tokens,'
                       'estimated_usd,actual_tokens,receipt,created)')
            db.execute('CREATE TABLE capacity_releases(request_id TEXT PRIMARY KEY,audit_json)')
    return files


def insert(db, rid, run, lane, *, created=1., state='known', tokens=10, reserved=100., op='generation',
           audit=None, **receipt):
    settled = state in ('known', 'rejected')
    db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)',
               (rid, run, op, state, .25, reserved, .01 if settled else None, tokens if settled else None,
                json.dumps(dict(receipt, lane=lane)), created))
    if audit:
        db.execute('INSERT INTO capacity_releases VALUES (?,?)', (rid, json.dumps(audit)))


def test_real_ledger_shapes_resends_504_unknowns_and_note_cutoff(tmp_path):
    ledgers = make_ledgers(tmp_path)
    run, name = plan.run_id(CELLS[0]), 'b01-of'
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


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def fixture_cell(root, cell, files, *, broken=False, stop_at=None):
    schedule = list(map(list, plan.schedule(plan.POINTS[cell]['seed'])))
    lock_path = root / f'LOCK.{cell}.json'
    dump(lock_path, dict(cell_id=cell, cell=plan.POINTS[cell], judgment=j.RULE,
                         block=dict(order=schedule, group_attempts=8)))
    run = plan.run_id(cell, 2)
    if stop_at:
        number, order = next((n, s) for n, s in enumerate(schedule, 1) if s[:2] == [plan.NEW, plan.FINISH])
    else:
        number, order = next((n, s) for n, s in enumerate(schedule, 1)
                             if len(s) == 4 and s.index(plan.FINISH) < s.index(plan.NEW))
    b = dict(block=number, leg=2, process=run, finished=True, order=order, groups_started_order=order,
             clean={}, attempt_states={})
    if stop_at:
        b.update(finished=False, groups_started_order=order[:stop_at])
        del b['attempt_states']
    groups, rows, rewards = [], [], {}
    with sqlite3.connect(files['luna']) as db:
        for i, m in enumerate(b['groups_started_order'], 1):
            short = plan.SHORT[m]
            name = f'b{number:02d}-{short}'
            group = dict(group=name, block=number, mode=m, process=run, finished=True, source_position=name+'-a1',
                         first_start_epoch=1, note_ready_epoch=8, note_ready_seconds=7, practice_seconds=12,
                         writer=dict(state='note'))
            if i == stop_at:
                group.update(finished=False, practice_seconds=None)
            groups.append(group)
            states = {}
            for n in range(1, 2 if i == stop_at else 9):
                rid = f'{name}-a{n}'
                missing = i == stop_at or (broken and m in (plan.NEW, plan.ROUND) and n == 8)
                states[rid] = ('interrupted_unknown' if m == plan.NEW else 'grade_failed') if missing else 'completed'
                rows.append(dict(block=number, part=short, kind='attempt', process=run, id=rid, n=n,
                                 note_delivered=n == 3, running_at_note_ready=n in (2, 3),
                                 requests_after_note_ready=int(n >= 3), graded=not missing, started=True,
                                 marks=[states[rid].upper()] if missing else []))
                rewards[run, rid] = None if missing else int(n < 6)
                insert(db, run+rid, run, rid, state='unknown' if missing and m == plan.NEW else 'known',
                       created=4 if n < 4 else 8)
            if b['finished']:
                b['attempt_states'][m] = states
                b['clean'][m] = all(v == 'completed' for v in states.values())
    # A second block was lost before the first part finished. Its cost and single start still count.
    cut = next(n for n in range(1, 9) if n != number)
    mode = schedule[cut-1][0]
    short = plan.SHORT[mode]
    rid = f'b{cut:02d}-{short}-a1'
    rows.append(dict(block=cut, id=rid, process=run, part=short, n=1, kind='attempt', started=True, graded=False, marks=[],
                     note_delivered=None, running_at_note_ready=None, requests_after_note_ready=None))
    rewards[run, rid] = 1 if cell == plan.DEV else None  # native grade can survive a missing RESULT marker
    with sqlite3.connect(files['haiku']) as db:
        insert(db, run+rid, run, rid, state='pending', op='/messages', reserved=200)
    review = dict(cell_id=cell, scores_read=False, reviewer_comment='locked fixture', groups=groups, rows=rows,
                  blocks=[b, dict(block=cut, leg=2, process=run, finished=False, order=schedule[cut-1],
                                  groups_started_order=[mode], clean={})],
                  processes=[dict(process=run, leg=2, terminal=True, abandoned=None, lock_sha256=a.digest(lock_path))])
    folder = root / cell
    dump(folder / a.PUBLIC, review)
    return folder, rewards, number


def test_partial_reviews_public_delivery_costs_and_score_join(tmp_path):
    files = make_ledgers(tmp_path)
    cells = [CELLS[0], CELLS[1], plan.DEV]
    fixtures = [fixture_cell(tmp_path, cell, files, broken=(i == 0)) for i, cell in enumerate(cells)]
    folders = [f for f, _, _ in fixtures]
    rewards = {k: v for _, rs, _ in fixtures for k, v in rs.items()}
    selection = tmp_path / 'selection.json'
    dump(selection, dict(taken=[c.replace('b2-', 's2-') for c in CELLS[:3]]))
    opts = dict(ledgers=files, locks=tmp_path, selection=selection)
    public = a.prepare(folders, **opts)[1]
    assert public['coverage']['missing'] == [CELLS[2]]
    assert public['before_note']['formal']['tokens']['denominator']['pairs'] == 1
    of = next(g for g in public['groups'] if g['cell'] == cells[0] and g['mode'] == plan.FINISH and g['delivery'])
    d = of['delivery']
    assert (d['running'], d['subsequent_request'], d['received']) == (2, 1, 1)
    assert of['before_note']['tokens'] == 30 and of['cost']['tokens'] == 80
    seen = []
    def score(_, row):
        key = row['process'], row['id']
        seen.append(key)
        return rewards[key]
    out = tmp_path / 'out'
    result = a.analyze(out, folders, score=score, score2=lambda *_: None, **opts)
    assert len(seen) == len(set(seen)) == len(rewards)
    assert a.read(out/'ANALYSIS.json') == result and result['public'] == public
    assert result['formal']['primary']['denominator']['pairs'] == 1
    assert result['development']['primary']['denominator']['pairs'] == 1
    assert result['formal']['wave']['denominator']['pairs'] == 1
    serial = result['formal']['sequential']
    assert serial[plan.FINISH]['denominator']['pairs'] == serial[plan.NEW]['denominator']['pairs'] == 1
    assert serial[plan.FINISH]['all_eligible_pairs']['denominator']['pairs'] == 2
    assert result['formal']['excluding_previously_used']['denominator']['pairs'] == 1
    for label, diff in [('worst_for_on_finish', -.5), ('best_for_on_finish', 0.)]:
        alt = result['formal']['sensitivity'][label]
        assert alt['result']['denominator']['pairs'] == 2
        assert alt['result']['metrics']['successes']['effect'] == diff
        assert not alt['reading_changed']
    for cell in cells:
        table = result['all_positions'][cell]
        assert sum(v['planned'] for v in table.values()) == (8*3+4)*8
        assert sum(v['started'] for v in table.values()) == 33
        assert sum(v['cost']['requests'] for v in table.values()) == 33
        assert sum(v['unknown'] for v in table.values()) == {cells[0]: 3, cells[1]: 1, plan.DEV: 0}[cell]
        assert all(v['known_failures'] + v['successes'] + v['unknown'] == v['started'] for v in table.values())
    scored = next(g for g in result['scored_groups'] if g['cell'] == of['cell'] and g['block'] == of['block']
                  and g['mode'] == of['mode'])
    assert scored['received_outcomes'] == dict(received=1, right=1, unknown=0)
    with pytest.raises(FileExistsError):
        a.analyze(out, folders, score=lambda *_: pytest.fail('repeat read'), **opts)
    # Without the dev review it is listed as missing. An unfinished cell is not replaced.
    partial = a.analyze(tmp_path/'partial', folders[:-1], score=score, score2=lambda *_: None, **opts)
    assert partial['public']['coverage']['missing'] == [CELLS[2], plan.DEV]
    assert partial['formal'] == result['formal'] and partial['development']['primary']['denominator']['pairs'] == 0


def test_pre_score_order_lock_and_review_gates(tmp_path):
    files = make_ledgers(tmp_path)
    folder, _, _ = fixture_cell(tmp_path, CELLS[0], files)
    path = folder / a.PUBLIC
    original = a.read(path)
    def reject(message):
        with pytest.raises(ValueError, match=message):
            a.analyze(tmp_path/'out', [folder], locks=tmp_path, ledgers=files,
                      score=lambda *_: pytest.fail('read scores before validating all inputs'))
        assert not (tmp_path/'out/ANALYSIS.json').exists()
    dump(path, dict(original, scores_read=True))
    reject('before reading scores')
    dump(path, dict(original, processes=[dict(original['processes'][0], lock_sha256='wrong')]))
    reject('digest')
    original['blocks'][0]['order'].reverse()
    dump(path, original)
    reject('actual order')
    original['blocks'][0]['order'].reverse()
    original['blocks'][0]['groups_started_order'].reverse()
    dump(path, original)
    reject('group start')


@pytest.mark.parametrize(('stop_at', 'expected_pairs'), [(3, 1), (2, 0)])
def test_primary_pair_in_interrupted_block(tmp_path, stop_at, expected_pairs):
    files = make_ledgers(tmp_path)
    folder, rewards, number = fixture_cell(tmp_path, CELLS[0], files, stop_at=stop_at)
    result = a.analyze(tmp_path/'out', [folder], locks=tmp_path, ledgers=files,
                       score=lambda _, r: rewards[r['process'], r['id']], score2=lambda *_: None)
    groups = [g for g in result['public']['groups'] if g['block'] == number]
    assert all(g['block_finished'] is False for g in groups)
    assert sum(g['started'] for g in groups) == 8 * (stop_at - 1) + 1
    assert result['formal']['primary']['denominator']['pairs'] == expected_pairs
    assert result['formal']['wave']['denominator']['pairs'] == 0


@pytest.mark.parametrize('change', ['mark', 'graded', 'writer', 'block_flag'])
def test_finished_block_clean_must_match_public_group(tmp_path, change):
    files = make_ledgers(tmp_path)
    folder, _, _ = fixture_cell(tmp_path, CELLS[0], files)
    path = folder / a.PUBLIC
    review = a.read(path)
    group = review['groups'][0]
    if change == 'mark':
        review['rows'][0]['marks'] = ['INTERRUPTED_DOCKER']
    elif change == 'graded':
        review['rows'][0]['graded'] = False
    elif change == 'writer':
        group['writer']['state'] = 'unknown'
    else:
        review['blocks'][0]['clean'][group['mode']] = False
    dump(path, review)
    with pytest.raises(ValueError, match=f"{group['group']}: block clean flag"):
        a.prepare([folder], locks=tmp_path, ledgers=files)


def test_second_grade_only_reports_agreement(tmp_path, monkeypatch):
    files = make_ledgers(tmp_path)
    cell = CELLS[0]
    folder, rewards, number = fixture_cell(tmp_path, cell, files)
    path = folder / a.PUBLIC
    review = a.read(path)
    run = review['processes'][0]['process']
    name = f'b{number:02d}-of'
    same, different, missing_second = [f'{name}-a{n}' for n in (1, 2, 3)]
    missing_first = review['rows'][-1]['id']
    second = {same: 1, different: 0, missing_first: 1}
    for r in review['rows']:
        if r['id'] == missing_second:
            r['marks'] = ['INTERRUPTED_KNOWN', 'GRADE2_FAILED']
    dump(path, review)
    read_public = a.read
    def read_fixture(path):
        if path.name != 'SCORE.json':
            return read_public(path)
        process, _, rid, grading, _ = path.relative_to(tmp_path).parts
        value = {'grading': rewards[process, rid], 'grading2': second.get(rid)}[grading]
        if value is None:
            raise FileNotFoundError
        return {'rewards': {'reward': value}}
    monkeypatch.setattr(a, 'read', read_fixture)
    result = a.analyze(tmp_path/'out', [folder], locks=tmp_path, ledgers=files, data=tmp_path)
    assert result['grade_agreement'] == dict(both_scored=2, disagreements=[
        dict(cell=cell, process=run, id=different, first=1, second=0)])
    group = next(g for g in result['scored_groups'] if g['block'] == number and g['mode'] == plan.FINISH)
    assert group['rewards'][different] == group['rewards'][missing_second] == 1
    assert result['formal']['primary']['denominator']['pairs'] == 1
    assert sum(g['unknown'] for g in result['scored_groups']) == 1


def test_sensitivity_bounds_point_against_and_for_in_flight_delivery():
    # Both arms of one pair miss one outcome to an unknown request. Filling both with 1 (or 0) would cancel out.
    order = next(o for o in plan.schedule(plan.POINTS[CELLS[0]]['seed']) if len(o) == 3)
    def group(mode):
        return dict(cell=CELLS[0], block=1, mode=mode, actual_order=list(order), seconds=10., tokens=100,
                    tokens_upper=200, successes=4, unknown=1, exclusions=['unclean_group', 'unknown_request'],
                    sensitivity_eligible=True)
    result = a.comparisons([group(plan.FINISH), group(plan.NEW)], development=False)
    effect = {k: v['result']['metrics']['successes']['effect'] for k, v in result['sensitivity'].items()}
    assert effect == dict(worst_for_on_finish=-1, best_for_on_finish=1)
    assert result['primary']['denominator']['pairs'] == 0


def test_resent_haiku_error_is_booked_at_the_counted_input(tmp_path):
    ledgers = make_ledgers(tmp_path)
    run, name = plan.run_id(CELLS[0]), 'b01-nw'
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

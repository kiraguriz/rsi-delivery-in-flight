"""Synthetic public records, scores and SQLite ledgers for the frozen E-line rules."""
import json
import sqlite3
from pathlib import Path

import pytest

from rsi_bline_v2_20261118.test_analysis import make_ledgers, insert, dump
from . import analyze as a, accounting, budget, drive, evidence, judgment as j, plan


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


def test_real_ledger_shapes_resends_504_unknowns_and_note_cutoff(tmp_path):
    ledgers = make_ledgers(tmp_path)
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-sp'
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
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-sp'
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
    assert cost['resent'] == 1 and cost['unknown'] == 0 and cost['count_requests'] == 2   # both lanes are b01-sp


def test_round_caps_and_driver(tmp_path, monkeypatch):
    files = make_ledgers(tmp_path)
    first, second, *rest = plan.DRIVE_ORDER
    a_run, b_run = plan.run_id(first), plan.run_id(second, 2)
    for provider, path in files.items():
        with sqlite3.connect(path) as db:
            insert(db, 'old', 'rsi-cline4-c4-medium-lste-1', 'b01-sp-a1')
            insert(db, 'held', a_run, 'b01-sp-a2', state='pending', reserved=105)
            insert(db, 'known', b_run, 'b01-sp-a2', tokens=11)
    for run, marker, seconds in [(a_run, 'CLEANUP', 700), (b_run, 'ABANDONED', 300), ('old','CLEANUP', 900)]:
        dump(tmp_path/run/'WORK_START.json', dict(epoch=0))
        dump(tmp_path/run/(marker+'.json'), dict(elapsed_seconds=seconds))
    live = plan.run_id(rest[0])
    dump(tmp_path/live/'WORK_START.json', dict(epoch=240))
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    use = budget.round_use(files, now=600)
    assert use == pytest.approx(dict(hours=1360/3600, budget_usd=.52, haiku_usd=.26, max_requests=4, max_tokens=232))
    assert budget.haiku_left(first, 2, files['haiku']) == 6.75
    assert budget.ROUND_CAPS == dict(hours=30, budget_usd=40, max_requests=80000, max_tokens=1300000000, haiku_usd=16)
    assert budget.HAIKU_CEILING_USD == 120
    assert set(budget.room(use, budget.ROUND_CAPS, 30, 16)) == set(budget.ROUND_CAPS)
    for cell, usd, requests, tokens, haiku in zip(plan.DRIVE_ORDER, (12,10,16), (30,20,30),
                                                   (5,3,5), (7,6,10), strict=True):
        caps = budget.CELL_LIMITS[cell]
        assert caps == dict(budget_usd=usd, max_requests=requests*1000, max_tokens=tokens*100_000_000)
        assert budget.CELL_HAIKU_USD[cell] == haiku and budget.room(use,caps,14,haiku) == []
    assert drive.parse([]) == []
    calls = []
    def launch(cell, leg):
        calls.append((cell,leg))
        return cell != second
    monkeypatch.setattr(drive, 'leg', launch)
    assert drive.main(drive.parse([first+':2',second,*rest])) == 1 and calls == [(first,2),(second,1)]
    run = tmp_path/a_run
    dump(run/'CLEANUP.json', dict(passed=True))
    dump(run/'TERMINAL.json', dict(failure=None, result=dict(next_block=15, whole_blocks=[1,2,3])))
    assert drive.ended(run, first)['clean'] and drive.ended(run, first)['last_block_run']
    dump(run/'FAILURE.json', {})
    assert not drive.ended(run,first)['clean']


def test_old_review_rejected_before_score_or_ledger(tmp_path):
    dump(tmp_path/a.PUBLIC, dict(cell_id='c4-medium-lste'))
    with pytest.raises(ValueError, match='Unknown'):
        a.analyze(tmp_path/'out', [tmp_path], data=tmp_path, score=lambda *_:pytest.fail('old score read'))



@pytest.mark.parametrize(('n','order','delivery'), [
    (0, [], []), (1,[1],[]), (2,[2,1],[2]), (3,[2,1,3],[2]), (4,[4,1,3,2],[1,4]),
])
def test_draw_examples(n, order, delivery):
    gid, cell = 'b01-sp', plan.DRIVE_ORDER[0]
    def ids(indices):
        return [f'{gid}-a{k}' for k in indices]
    roster = ids(range(1,n+1))
    expected = dict(order=ids(order), coin=False, deliver=ids(delivery),
                    withhold=[x for x in roster if x not in ids(delivery)])
    assert plan.draw(cell, gid, reversed(roster)) == plan.draw(cell, gid, roster) == expected
    if n == 4:
        assert plan.draw(cell, 'b02-sp', roster) != expected


def test_randomization_against_full_enumeration():
    from fractions import Fraction
    from itertools import product
    def peer(arm, score, t):
        return dict(arm=j.ARMS[arm], score=score, remaining_seconds=t)
    groups = {'a': [[peer(0,1,4), peer(1,0,7), peer(1,None,1)], [peer(0,1,3)]],
              'b': [[peer(1,0,8), peer(0,1,2)]]}
    first, time = j.first_step(groups), j.time_step(groups)
    # Enumerate fair coin flips per peer and retain only balanced assignments.
    all_groups = [g for gs in groups.values() for g in gs]
    worlds = [[bits for bits in product((0,1), repeat=len(g)) if abs(len(g)-2*sum(bits))<=1] for g in all_groups]
    score_tail = time_tail = total = 0
    for assignment in product(*worlds):
        diffs, seconds = [], []
        for bits, group in zip(assignment, all_groups):
            diffs.append(sum((p['score'] or 0)*(2*z-1) for p,z in zip(group,bits)))
            seconds.append(sum(p['remaining_seconds']*(2*z-1) for p,z in zip(group,bits)))
        score_stat = sum(diffs[:2])/3 + diffs[2]/2
        time_stat = sum(seconds[:2])/15 + seconds[2]/10
        score_tail += score_stat >= first['statistic']-1e-12
        time_tail += time_stat <= time['statistic']+1e-12
        total += 1
    assert Fraction(first['exact_p']) == Fraction(score_tail, total)
    assert time['draws'] == 200000 and abs(time['p'] - time_tail/total) < .005
    assert first['statistic'] == pytest.approx(2/3 + 1/2)
    assert time['statistic'] == pytest.approx(-1/15 - 6/10)


@pytest.mark.parametrize(('reading','scores','times','groups'), [
    ('both',(1,0),(1,2),12), ('first_only',(1,0),(2,1),12),
    ('none',(1,1),(1,2),12), ('harm',(0,1),(1,2),12), ('incomplete',(1,0),(1,2),11),
])
def test_fixed_sequence(reading, scores, times, groups, monkeypatch):
    # Full-size Monte Carlo is checked against exact enumeration separately.
    monkeypatch.setitem(j.RULE, 'time_draws', 1000)
    cells = {cell: [[dict(arm=a, score=s, remaining_seconds=t) for a,s,t in zip(j.ARMS, scores, times)]
                    for _ in range(groups)] for cell in plan.DRIVE_ORDER[:2]}
    result = j.readings(j.first_step(cells), j.time_step(cells))
    assert result['reading'] == reading and result['text'].endswith(j.CONTEXT)
    assert result['second']['judged'] == (reading in ('both','first_only'))

def synthetic_cell(root, cell, ledgers):
    """Fourteen clean split groups. Reconstruct peer records using the public times only."""
    run = plan.run_id(cell)
    blocks, groups, rows = [], [], []
    schedule = list(map(list, plan.schedule(cell)))
    lock = root / f'LOCK.{cell}.json'
    dump(lock, dict(schema='rsi-eline/1-lock', cell_id=cell, drive_order=list(plan.DRIVE_ORDER),
                    predictions=list(plan.PREDICTIONS), cell=plan.POINTS[cell], judgment=j.RULE,
                    block=dict(order=schedule, group_attempts=8, assignment=plan.ASSIGNMENT,
                               seed_label_format=plan.SEED_FORMAT)))
    digest = a.digest(lock)
    expected = {}
    with sqlite3.connect(ledgers['luna']) as db:
        for block, order in enumerate(schedule, 1):
            name = f'b{block:02d}-sp'
            roster = [name+'-a2', name+'-a3']
            draw = plan.draw(cell, name, roster)
            split = dict(schema='rsi-eline/1-split', cell=cell, group=name, utc='fixture', ready_epoch=5,
                         seed_label=plan.seed_label(cell, name), starts=dict.fromkeys(roster, 1), in_flight=roster, **draw)
            blocks.append(dict(block=block, leg=1, process=run, order=order, groups_started_order=order,
                               clean={'split':True}, finished=True))
            group = dict(block=block, group=name, mode='split', process=run, split=split, has_note=True,
                         note_ready_epoch=5, note_ready_seconds=4, source_position=name+'-a1', finished=True,
                         writer_replies=1, empty_retries=0, clean=True, reasons=[], total_usd=.08, haiku_usd=0.,
                         practice_seconds=12, in_flight_count=2)
            mine = []
            for k in range(1, 9):
                rid = f'{name}-a{k}'
                takes = rid in draw['deliver']
                is_peer = rid in roster
                received = takes or k>3
                row = dict(id=rid, part='sp', n=k, process=run, block=block, kind='attempt', started=True,
                           graded=True, ended=True, actor_status='done', start_epoch=1 if k<=3 else 8,
                           end_epoch=6 if takes else 10 if k>1 else 4, audit_passed=True, received=received,
                           receipt_epoch=5.5 if received else None, requests_after_note_ready=int(k>1))
                expected[run,rid] = int(takes or not is_peer)
                mine.append(row)
                insert(db, run+rid, run, rid)
            rows.extend(mine)
            group['peers'] = evidence.peer_rows(cell, group, mine)
            groups.append(group)
    record = dict(cell_id=cell, processes=[dict(process=run, leg=1, terminal=True, lock_sha256=digest)],
                  groups=groups, blocks=blocks, rows=rows, reviewer_comment='synthetic', scores_read=False)
    folder = root / cell
    dump(folder/a.PUBLIC, dict(**record, summary=evidence.summary(record)))
    return folder, expected


def test_three_cells_two_grades_concurrent_one_publication(tmp_path, fixture_locks):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    files = make_ledgers(tmp_path)
    reviews, expected = [], {}
    for cell in plan.DRIVE_ORDER:
        folder, outcomes = synthetic_cell(tmp_path, cell, files)
        reviews.append(folder)
        expected.update(outcomes)
    opts = dict(locks=tmp_path, data=tmp_path, ledgers=files)
    entered, release = Event(), Event()
    calls = []
    def score(_, row):
        key = row['process'], row['id']
        entered.set()
        assert release.wait(10)
        calls.append(key)
        return expected[key]
    def run():
        return a.analyze(tmp_path/'out', reviews, score=score,
                         score2=lambda _, r:1-expected[r['process'],r['id']], **opts)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run)
        assert entered.wait(10)
        second = pool.submit(run)
        release.set()
        result = first.result()
        with pytest.raises(FileExistsError):
            second.result()
    assert len(set(calls)) == len(calls) == 336
    assert result['first_grade']['reading'] == 'both'
    assert result['second_grade']['reading'] == 'harm' and not result['grade_agreement']['same_reading']
    assert result['first_grade']['first']['exact_p'] == f'1/{2**42}'
    assert result['first_grade']['second']['p'] == 1/200001
    assert result['first_grade']['first']['ci95'] == [1,1]
    assert result['descriptive']['actual_receipt']['deliver_received']['correct'] == 42
    assert result['descriptive']['source_post_hoc']['correct']['withhold']['scored'] == 42
    assert result['descriptive']['tokens']['tokens']['ratio'] == 1
    assert len(result['grade_agreement']['disagreements']) == 336
    assert a.read(tmp_path/'out/ANALYSIS.json')['first_grade'] == result['first_grade']


@pytest.mark.parametrize('defect', ['digest','summary','extra_leg','ledger','peers'])
def test_score_barrier_on_invalid_public_evidence(tmp_path, fixture_locks, defect):
    files = make_ledgers(tmp_path)
    cell = plan.DRIVE_ORDER[0]
    folder, _ = synthetic_cell(tmp_path, cell, files)
    review = a.read(folder/a.PUBLIC)
    if defect == 'digest':
        review['processes'][0]['lock_sha256'] = 'changed'
    elif defect == 'summary':
        review['summary']['deliver'] += 1
    elif defect == 'extra_leg':
        (tmp_path/plan.run_id(cell,2)).mkdir()
    elif defect == 'ledger':
        review['groups'][0]['haiku_usd'] = .05
    else:
        review['groups'][0]['peers'][0]['arm'] = 'changed'
    dump(folder/a.PUBLIC, review)
    with pytest.raises(ValueError):
        a.analyze(tmp_path/'out', [folder], locks=tmp_path, data=tmp_path, ledgers=files, score=lambda *_:pytest.fail())
    assert not (tmp_path/'out/ANALYSIS.json').exists()

def test_peer_clock_boundary_and_missing_end():
    cell = plan.DRIVE_ORDER[1]
    gid, rid, ready = 'b02-sp', 'b02-sp-a1', 10.
    draw = plan.draw(cell, gid, [rid])
    split = dict(schema='rsi-eline/1-split', group=gid, cell=cell, seed_label=plan.seed_label(cell, gid),
                 in_flight=[rid], starts={rid:1.}, ready_epoch=ready, utc='fixture', **draw)
    group = dict(group=gid, block=2, split=split, source_position=gid+'-a2', note_ready_epoch=ready)
    row = dict(id=rid, end_epoch=8., received=False, requests_after_note_ready=0)
    p, = evidence.peer_rows(cell, group, [row])
    assert p['boundary_within_2s'] and p['remaining_seconds'] == 0
    assert p['ended_before_ready']
    row['end_epoch'] = 3.
    p, = evidence.peer_rows(cell, group, [row])
    assert p['ended_before_ready'] and p['remaining_seconds'] == 0 and not p['boundary_within_2s']
    row['end_epoch'] = 10.
    assert not evidence.peer_rows(cell, group, [row])[0]['ended_before_ready']
    row['end_epoch'] = None
    assert evidence.peer_rows(cell, group, [row])[0]['remaining_seconds'] is None
    split['starts'][rid] = ready + 2.01
    with pytest.raises(ValueError, match='attempt times'):
        evidence.peer_rows(cell, group, [row])


def test_independent_cell_minimum_and_unestimable_arm():
    cells = {plan.DRIVE_ORDER[0]: [[dict(arm=a, score=1) for a in j.ARMS] for _ in range(24)],
             plan.DRIVE_ORDER[1]: [[dict(arm='deliver', score=1)]]}
    data = j.first_step(cells)
    assert min(data['counts'].values()) == 24 and not data['enough']
    assert data['effect'] is None and data['ci95'] is None
    assert data['per_cell'][plan.DRIVE_ORDER[0]]['ci95'] == [0,0]


def test_attempt_ended_before_the_note_keeps_its_place_without_an_outcome():
    """Three on the roster, one of them already ended: the two working peers are compared, the assignment stays
    the three-way draw."""
    from fractions import Fraction
    from itertools import combinations
    def peer(arm, score, t):
        return dict(arm=arm, score=score, remaining_seconds=t)
    group = [peer('deliver', 1, 5.), peer('withhold', 0, 9.), peer('deliver', None, None)]
    cells = {plan.DRIVE_ORDER[0]: [group]}
    first, time = j.first_step(cells), j.time_step(cells)
    row = first['per_cell'][plan.DRIVE_ORDER[0]]
    assert (row['deliver_n'], row['withhold_n']) == (1, 1) and first['effect'] == 1
    values = [1, 0, 0]
    worlds = [2 * sum(c) - 1 for size in (1, 2) for c in combinations(values, size)]
    assert first['statistic'] == pytest.approx(1.) and Fraction(first['exact_p']) == Fraction(
        sum(w >= 1 for w in worlds), len(worlds))
    assert time['statistic'] == pytest.approx(2 * (5 - 9) / 14)
    assert time['per_cell'][plan.DRIVE_ORDER[0]]['effect'] == pytest.approx(5 / 9)

"""Synthetic public records, scores and SQLite ledgers for the frozen F-line rules."""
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
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-sx'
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
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-sx'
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
    assert cost['resent'] == 1 and cost['unknown'] == 0 and cost['count_requests'] == 2   # both lanes are b01-sx


def test_round_caps_and_driver(tmp_path, monkeypatch):
    files = make_ledgers(tmp_path)
    first, second, *rest = plan.DRIVE_ORDER
    a_run, b_run = plan.run_id(first), plan.run_id(second, 2)
    for provider, path in files.items():
        with sqlite3.connect(path) as db:
            insert(db, 'old', 'rsi-cline4-c4-medium-lste-1', 'b01-sx-a1')
            insert(db, 'held', a_run, 'b01-sx-a2', state='pending', reserved=105)
            insert(db, 'known', b_run, 'b01-sx-a2', tokens=11)
    for run, marker, seconds in [(a_run, 'CLEANUP', 700), (b_run, 'ABANDONED', 300), ('old','CLEANUP', 900)]:
        dump(tmp_path/run/'WORK_START.json', dict(epoch=0))
        dump(tmp_path/run/(marker+'.json'), dict(elapsed_seconds=seconds))
    live = plan.run_id(first, 3)
    dump(tmp_path/live/'WORK_START.json', dict(epoch=240))
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    use = budget.round_use(files, now=600)
    assert use == pytest.approx(dict(hours=1360/3600, budget_usd=.52, haiku_usd=.26, max_requests=4, max_tokens=232))
    assert budget.haiku_left(first, 2, files['haiku']) == 6.75
    assert budget.ROUND_CAPS == dict(hours=48, budget_usd=40, max_requests=100000, max_tokens=1200000000, haiku_usd=14)
    assert budget.HAIKU_CEILING_USD == 125
    assert set(budget.room(use, budget.ROUND_CAPS, 48, 14)) == set(budget.ROUND_CAPS)
    for cell, usd, requests, tokens, haiku in zip(plan.DRIVE_ORDER, (14,18), (35,40),
                                                   (4,6), (7,7), strict=True):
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
    dump(run/'TERMINAL.json', dict(failure=None, result=dict(next_block=21, whole_blocks=[1,2,3])))
    assert drive.ended(run, first)['clean'] and drive.ended(run, first)['last_block_run']
    dump(run/'FAILURE.json', {})
    assert not drive.ended(run,first)['clean']


def test_old_review_rejected_before_score_or_ledger(tmp_path):
    dump(tmp_path/a.PUBLIC, dict(cell_id='c4-medium-lste'))
    with pytest.raises(ValueError, match='Unknown'):
        a.analyze(tmp_path/'out', [tmp_path], data=tmp_path, score=lambda *_:pytest.fail('old score read'))



@pytest.mark.parametrize(('n','order','delivery'), [
    (0, [], []), (1,[1],[]), (2,[1,2],[1]), (3,[1,2,3],[1]), (4,[1,2,4,3],[1,2]),
])
def test_draw_examples(n, order, delivery):
    gid, cell = 'b01-sx', plan.DRIVE_ORDER[0]
    def ids(indices):
        return [f'{gid}-a{k}' for k in indices]
    roster = ids(range(1,n+1))
    expected = dict(order=ids(order), coin=n == 4, deliver=ids(delivery),
                    withhold=[x for x in roster if x not in ids(delivery)])
    assert plan.draw(cell, gid, reversed(roster)) == plan.draw(cell, gid, roster) == expected
    if n == 4:
        assert plan.draw(cell, 'b02-sx', roster) != expected


def synthetic_cell(root, cell, ledgers):
    """Twenty clean split groups. Reconstruct peer records using the public times only."""
    run = plan.run_id(cell)
    blocks, groups, rows = [], [], []
    schedule = list(map(list, plan.schedule(cell)))
    lock = root / f'LOCK.{cell}.json'
    dump(lock, dict(schema='rsi-fline/1-lock', cell_id=cell, drive_order=list(plan.DRIVE_ORDER),
                    predictions=list(plan.PREDICTIONS), cell=plan.POINTS[cell], judgment=j.RULE, ours=dict(stop_tool={plan.SPLIT:False}),
                    block=dict(barrier=plan.BARRIER_RULE, stop_tool={plan.SPLIT:False}, order=schedule, group_attempts=8, assignment=plan.ASSIGNMENT,
                               seed_label_format=plan.SEED_FORMAT)))
    digest = a.digest(lock)
    expected = {}
    with sqlite3.connect(ledgers['luna']) as db:
        for block, order in enumerate(schedule, 1):
            name = f'b{block:02d}-sx'
            roster = [name+'-a2', name+'-a3']
            draw = plan.draw(cell, name, roster)
            split = dict(schema='rsi-fline/1-split', cell=cell, group=name, utc='fixture', ready_epoch=5,
                         seed_label=plan.seed_label(cell, name), starts=dict.fromkeys(roster, 1), in_flight=roster, **draw)
            registered = {f'{name}-a{k}': (1 if k<=3 else 8) for k in range(1, 9)}
            split.update(source_epoch=3.9, registered_epoch=4)
            barrier = dict(schema='rsi-fline/1-barrier', cell=cell, group=name, source=name+'-a1',
                           source_epoch=3.9, registered_epoch=4, deadline=64, released_epoch=5, reason='note',
                           waited_seconds=1, source_to_registered_seconds=4-3.9, running_at_release=roster, started_before_source=list(registered)[:3],
                           held_starts=1, free_slots=2, unstarted=5)
            blocks.append(dict(block=block, leg=1, process=run, order=order, groups_started_order=order,
                               clean={'split_free':True}, finished=True))
            group = dict(block=block, group=name, mode='split_free', process=run, split=split, barrier=barrier, registered_starts=registered, late_note=False, has_note=True,
                         note_ready_epoch=5, note_ready_seconds=4, source_position=name+'-a1', finished=True,
                         writer_replies=1, empty_retries=0, clean=True, reasons=[], total_usd=.08, haiku_usd=0.,
                         practice_seconds=12, in_flight_count=2)
            group['starts_before_registration'] = list(registered)[:3]
            mine = []
            for k in range(1, 9):
                rid = f'{name}-a{k}'
                takes = rid in draw['deliver']
                is_peer = rid in roster
                received = takes or k>3
                row = dict(id=rid, part='sx', n=k, process=run, block=block, kind='attempt', started=True,
                           stop_tool=False, stop_refusals=0, graded=True, ended=True, actor_status='done', start_epoch=1 if k<=3 else 8,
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


@pytest.mark.parametrize('reverse', [False, True])
def test_two_cells_two_grades_concurrent_one_publication(tmp_path, fixture_locks, reverse):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    files = make_ledgers(tmp_path)
    reviews, expected = [], {}
    for cell in plan.DRIVE_ORDER:
        folder, outcomes = synthetic_cell(tmp_path, cell, files)
        reviews.append(folder)
        expected.update({k: 1-v if reverse else v for k, v in outcomes.items()})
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
    assert len(set(calls)) == len(calls) == 320
    strong, weak = (result['second'], result['first_grade']) if reverse else (result['first_grade'], result['second'])
    assert strong['reading']['correct'] == strong['reading']['time'] == 'pass'
    assert weak['reading']['correct'] == 'fail' and weak['reading']['adverse']['correct']
    assert result['reading'] == result['first_grade']['reading'] and not result['grade_agreement']['same_reading']
    assert strong['correctness']['exact_p'] == f'1/{2**40}'
    assert result['first_grade']['time'] == result['second']['time']
    assert result['first_grade']['time']['p'] == 1/200001
    assert strong['correctness']['main']['ci95'] == [1,1]
    assert result['grade_agreement']['sensitivity_note'] == (None if reverse else j.SENSITIVE)
    assert result['reading']['sensitive_to_grading'] == (not reverse)
    assert (j.SENSITIVE in result['first_grade']['text']) == (not reverse)
    assert result['descriptive']['actual_receipt']['deliver_received']['correct'] == (0 if reverse else 40)
    source_label = 'wrong' if reverse else 'correct'
    assert result['descriptive']['source_post_hoc'][source_label]['withhold']['scored'] == 40
    assert result['descriptive']['tokens']['tokens']['ratio'] == 1
    assert len(result['grade_agreement']['disagreements']) == 320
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
    gid, rid, ready = 'b02-sx', 'b02-sx-a1', 10.
    draw = plan.draw(cell, gid, [rid])
    split = dict(schema='rsi-fline/1-split', group=gid, cell=cell, seed_label=plan.seed_label(cell, gid),
                 in_flight=[rid], starts={rid:1.}, source_epoch=2., ready_epoch=ready, utc='fixture', **draw)
    group = dict(group=gid, block=2, split=split, registered_starts={rid:1.}, source_position=gid+'-a2', note_ready_epoch=ready)
    row = dict(id=rid, end_epoch=8., received=False, requests_after_note_ready=0)
    p, = evidence.peer_rows(cell, group, [row])
    assert p['boundary_within_2s'] and p['remaining_seconds'] == 0
    assert p['ended_before_ready']
    row['end_epoch'] = 3.
    p, = evidence.peer_rows(cell, group, [row])
    assert p['ended_before_ready'] and p['remaining_seconds'] == 0 and not p['boundary_within_2s']
    row['end_epoch'] = 10.
    assert evidence.peer_rows(cell, group, [row])[0]['ended_before_ready']
    row['end_epoch'] = None
    assert evidence.peer_rows(cell, group, [row])[0]['remaining_seconds'] is None
    split['starts'][rid] = ready + 2.01
    with pytest.raises(ValueError, match='attempt times'):
        evidence.peer_rows(cell, group, [row])



def test_fixed_counts_against_enumeration():
    from fractions import Fraction
    from itertools import combinations, product
    from math import log
    def peer(arm, score, seconds):
        return dict(arm=j.ARMS[arm], score=score, remaining_seconds=seconds)
    cells = dict(zip(plan.DRIVE_ORDER, (
        [[peer(0,1,4), peer(1,0,7), peer(1,1,1)], [peer(0,1,3)]],
        [[peer(1,0,8), peer(0,1,2), peer(0,0,3)]]), strict=True))
    correct, timing = j.correct(cells), j.timing(cells)
    groups = [g for gs in cells.values() for g in gs]
    sizes = [sum(p['arm']=='deliver' for p in g) for g in groups]
    worlds = [list(combinations(range(len(g)), k)) for g, k in zip(groups, sizes)]
    score_tail = time_tail = n = 0
    for assignment in product(*worlds):
        diffs, ratios = [], []
        for indices in ((0,1),(2,)):
            sides = [[],[]]
            for i in indices:
                for k, p in enumerate(groups[i]):
                    sides[k not in assignment[i]].append(p)
            d,w = sides
            diffs.append(sum(p['score'] for p in d)/len(d)-sum(p['score'] for p in w)/len(w))
            ratios.append(log((sum(p['remaining_seconds'] for p in d)/len(d)) /
                              (sum(p['remaining_seconds'] for p in w)/len(w))))
        score_tail += sum(diffs)/2 >= correct['statistic']-1e-12
        time_tail += sum(ratios)/2 <= timing['statistic']+1e-12
        n += 1
    assert Fraction(correct['exact_p']) == Fraction(score_tail, n)
    assert timing['draws'] == 200000 and abs(timing['p']-time_tail/n) < .005


def test_ordinary_rates_and_missing_grades():
    def peers(d, w):
        return [dict(arm=a, score=v) for a, vals in zip(j.ARMS, (d,w)) for v in vals]
    # More successes on the larger side (2 vs 1), yet lower success rate (2/3 vs 1).
    cells = dict.fromkeys(plan.DRIVE_ORDER, [peers([1,1],[1]), peers([0],[])])
    result = j.correct(cells)
    assert result['statistic'] == pytest.approx(-1/3) and result['p'] == 1
    group = peers([1,None],[0,None])
    group.append(dict(arm='deliver', score=1, ended_before_ready=True))
    result = j.correctness(dict.fromkeys(plan.DRIVE_ORDER, [group]*10))
    assert result['p'] == result['worst']['p'] > result['main']['p']
    assert result['best']['statistic'] == result['main']['statistic'] == 1
    for row in result['worst']['per_cell'].values():
        assert row['deliver_n'] == row['withhold_n'] == 20


def decision(p1, p2, *, p_worst=None, main_effect=.2, worst_effect=.2, time_effect=-.2,
             correct_ci=(0,.4), time_ci=(.5,1), bad_groups=()):
    from fractions import Fraction
    main = dict(enough=True, statistic=main_effect, ci95=correct_ci, exact_p=str(p1))
    robust_p = max(Fraction(str(p1)), Fraction(str(p_worst if p_worst is not None else p1)))
    scores = dict(main=main, worst=dict(statistic=worst_effect), exact_p=str(robust_p))
    time = dict(enough=True, statistic=time_effect, ci95=time_ci, mc_p_fraction=str(p2))
    return j.readings(scores, time, bad_groups)


@pytest.mark.parametrize(('p1','p2','expected'), [
    (.025,.05,('pass','pass')), (.02,.06,('pass','fail')), (.05,.01,('pass','pass')),
    (.06,.02,('fail','pass')), (.03,.04,('fail','fail')),
])
def test_holm(p1, p2, expected):
    outcome = decision(p1, p2)
    assert tuple(outcome['reading'][k] for k in ('correct','time')) == expected
    assert outcome['text'].endswith(j.CONTEXT)


@pytest.mark.parametrize(('groups','n'), [(5,2),(6,1)])
def test_minimum_per_cell(groups, n, monkeypatch):
    monkeypatch.setitem(j.RULE, 'time_draws', 20)
    group = [dict(arm=a, score=1, remaining_seconds=1) for a in j.ARMS for _ in range(n)]
    cells = dict(zip(plan.DRIVE_ORDER, ([group]*12, [group]*groups)))
    score, time = j.correctness(cells), j.timing(cells)
    outcome = j.readings(score,time)
    assert outcome['reading']['round'] == 'judged'
    assert outcome['reading']['correct'] == outcome['reading']['time'] == 'short'
    assert score['main']['statistic'] == 0 and time['effect'] == 1


def test_bootstrap_redraws_empty_arms_and_missing_cell(monkeypatch):
    monkeypatch.setitem(j.RULE,'ci_draws',100)
    groups = [[dict(arm='deliver', score=1)], [dict(arm='withhold', score=0)]]
    result = j.correctness(dict.fromkeys(plan.DRIVE_ORDER,groups))['main']
    assert result['bootstrap']['accepted'] == 100 and result['bootstrap']['discarded'] > 0
    assert result['ci95'] == [1,1]
    result = j.correctness({plan.DRIVE_ORDER[0]:groups})['main']
    assert result['ci95'] is None and result['per_cell'][plan.DRIVE_ORDER[0]]['ci95'] == [1,1]


def test_one_missing_grade_shortens_only_correctness(monkeypatch):
    monkeypatch.setitem(j.RULE, 'time_draws', 80)
    full = [dict(arm=a, score=1-i, remaining_seconds=i+1) for i,a in enumerate(j.ARMS)]
    missing = [dict(p, score=None if p['arm']=='withhold' else 1) for p in full]
    cells = dict(zip(plan.DRIVE_ORDER, ([full]*10, [full]*9 + [missing])))
    scores, time = j.correctness(cells), j.timing(cells)
    assert time['enough'] and not scores['main']['enough']
    assert scores['worst']['enough'] and scores['main']['p'] is not None and time['p'] is not None
    reading = j.readings(scores, time)['reading']
    assert reading['correct'] == 'short' and reading['time'] == 'pass' and time['p'] <= .025
    assert j.readings(scores, dict(time, mc_p_fraction='3/100'))['reading']['time'] == 'fail'


def test_public_peer_age_and_encounter_use_registered_starts():
    cell, gid = plan.DRIVE_ORDER[0], 'b01-sx'
    source = gid+'-a1'
    peers = [gid+'-a2',gid+'-a3']
    draw = plan.draw(cell,gid,peers)
    times = dict(zip(peers, [10.,12.]))
    ready = 80.
    split = dict(schema='rsi-fline/1-split', group=gid, cell=cell, utc='fixture', source_epoch=11.,
                 registered_epoch=13., ready_epoch=ready, in_flight=peers, starts=times,
                 seed_label=plan.seed_label(cell,gid), **draw)
    group = dict(group=gid, block=1, source_position=source, note_ready_epoch=ready, split=split,
                 registered_starts=dict(times))
    group['registered_starts'][gid+'-a4'] = 82
    rows = [dict(id=p,end_epoch=83,received=False,requests_after_note_ready=0) for p in peers]
    public = evidence.peer_rows(cell, group, rows)
    assert [p['age_at_ready'] for p in public] == [70,68]
    assert [p['started_after_source'] for p in public] == [False,True]
    assert all(p['met_later_start'] == (p['arm']=='withhold') for p in public)
    group['registered_starts'][gid+'-a4'] = 83
    assert not any(p['met_later_start'] for p in evidence.peer_rows(cell, group, rows))


def test_exact_holm_boundary_survives_display_rounding():
    from fractions import Fraction
    p = Fraction(1,40) + Fraction(1,10**20)
    assert float(p) == .025
    reading = decision(p, '1/25')['reading']
    assert reading['correct'] == reading['time'] == 'fail'


def test_direction_and_sufficiency_before_holm():
    for main_effect in (-.2, 0):
        result = decision(.001, .04, main_effect=main_effect)
        assert result['reading']['correct'] == result['reading']['time'] == 'fail'
    for worst_effect in (-.2, 0):
        result = decision(.001, .04, worst_effect=worst_effect)
        assert result['reading']['correct'] == 'depends_on_missing' and result['reading']['time'] == 'fail'
    assert decision(.04, .001, time_effect=0)['reading']['correct'] == 'fail'


def test_reading_sentences_match_design():
    prefix = '在这两个选定的配置上，不能放弃时，分到送达的在途同伴'
    context = ('这一轮量的是直接参与分配的在途同伴，不是整组；同一个组里的人共用名额和机器，分不开自己拿到笔记和同伴拿到笔记各起了多少作用；'
               '两个配置是看过以前的成绩后选定的；整组 8 次的总数上，B 线和 D 线事先定的检验都没测出差别。')
    adverse = decision(.01, .99, time_effect=.3, time_ci=[1.1,2])
    assert adverse['reading'] == dict(round='judged', correct='pass', time='fail',
                                      adverse=dict(correct=False, time=True), sensitive_to_grading=False)
    assert adverse['text'] == prefix+'做对更多。'+prefix+'收尾更快没有测出来。'+prefix+'收尾更慢。'+context
    failed = decision(.03,.04)
    assert failed['text'] == prefix+'做对更多没有测出来。'+prefix+'收尾更快没有测出来。'+'拿掉停止工具后，E 线看到的差别没有重现。'+context
    missing = decision(.04,.01,p_worst=.06)
    assert missing['reading']['correct'] == 'depends_on_missing'
    assert missing['text'] == prefix+'做对更多取决于缺分怎么填，没有确认。'+prefix+'收尾更快。'+context
    reading = dict(adverse['reading'], correct='short', time='short', adverse=dict(correct=True,time=False))
    assert j.reading_text(reading, []) == '做对这一项人数不够，没有判。'+'收尾时间这一项人数不够，没有判。'+prefix+'做对更少。'+context
    reading = dict(adverse['reading'], sensitive_to_grading=True)
    assert j.reading_text(reading, []) == adverse['text'].removesuffix(context)+'结论对评分波动敏感。'+context


def test_real_missing_grades_change_confirmed_result():
    mixed = [dict(arm=arm, score=s) for arm, values in zip(j.ARMS, ([1,None], [0,None])) for s in values]
    scores = j.correctness(dict.fromkeys(plan.DRIVE_ORDER, [mixed]*10))
    assert scores['main']['statistic'] == 1 and scores['worst']['statistic'] == 0
    result = j.readings(scores, dict(enough=False, ci95=None))
    assert (result['reading']['correct'], result['reading']['time']) == ('depends_on_missing', 'short')


def test_unclean_group_limit_and_peer_table(tmp_path, fixture_locks, monkeypatch):
    monkeypatch.setitem(j.RULE, 'time_draws', 200)
    monkeypatch.setitem(j.RULE, 'ci_draws', 100)
    files = make_ledgers(tmp_path)
    folders, scores, bad_peers = [], {}, []
    for cell in plan.DRIVE_ORDER:
        folder, outcomes = synthetic_cell(tmp_path, cell, files)
        folders.append(folder)
        scores.update(outcomes)
        if cell != plan.DRIVE_ORDER[0]:
            continue
        review = a.read(folder/a.PUBLIC)
        for group, block in zip(review['groups'][:4], review['blocks'][:4]):
            rows = [r for r in review['rows'] if r['block'] == group['block']]
            rows[0]['audit_passed'] = False
            group['reasons'] = evidence.reasons(group, rows)
            group['clean'] = block['clean'][plan.SPLIT] = False
            for peer in group['peers']:
                bad_peers.append(dict(cell=cell, group=group['group'], id=peer['id'], arm=peer['arm'],
                                      actor_status='done', ending='done', score=outcomes[group['process'], peer['id']]))
        review['summary'] = evidence.summary(review)
        assert review['summary']['unclean_peers'] == [
            {k:v for k,v in peer.items() if k not in ('cell','score')} for peer in bad_peers]
        dump(folder/a.PUBLIC, review)
    def score(_, row):
        return scores[row['process'],row['id']]
    result = a.analyze(tmp_path/'out', folders, locks=tmp_path, ledgers=files, data=tmp_path, score=score, score2=score)
    assert result['unclean_peers'] == bad_peers
    for grade in (result['first_grade'], result['second']):
        assert grade['reading']['round'] == 'incomplete'
        assert grade['reading']['correct'] is grade['reading']['time'] is None
        assert grade['unjudged'] == dict(correct='pass', time='pass')
        assert len(grade['bad_groups']) == 4
        assert grade['text'].startswith('判断不完整。') and j.PREFIX not in grade['text']
        assert all(g['group'] in grade['text'] for g in grade['bad_groups'])
        assert grade['correctness']['main']['per_cell'][plan.DRIVE_ORDER[0]]['deliver_n'] == 16
    at_limit = [dict(cell=cell, group=f'b{k:02d}-sx') for cell in plan.DRIVE_ORDER for k in (1,2,3)]
    assert decision(.01,.02,bad_groups=at_limit)['reading']['round'] == 'judged'


def test_unestimable_and_exhausted_bootstrap(monkeypatch):
    assert j.RULE['ci_draws'] == 10_000 and j.RULE['ci_max_attempts'] == 200_000
    monkeypatch.setitem(j.RULE, 'ci_draws', 4)
    monkeypatch.setitem(j.RULE, 'ci_max_attempts', 6)
    calls = []
    def draw(self, batch, *, k):
        calls.append(k)
        return list(batch) if len(calls) <= 2 else [batch[0]]*k
    monkeypatch.setattr(j.random.Random, 'choices', draw)
    one_arm = [[dict(arm='deliver', score=1)]]
    result = j.correctness(dict.fromkeys(plan.DRIVE_ORDER, one_arm))['main']
    assert result['ci95'] is None and calls == []
    assert result['bootstrap']['accepted'] == result['bootstrap']['discarded'] == 0
    groups = one_arm + [[dict(arm='withhold', score=0)], [dict(arm='withhold', score=None)]]
    result = j.correctness(dict.fromkeys(plan.DRIVE_ORDER,groups))['main']
    assert calls == [2]*12  # Two eligible groups per cell, six draws.
    assert result['ci95'] is None and result['bootstrap']['accepted'] == 1 and result['bootstrap']['discarded'] == 5
    assert all(row['ci95'] is None and row['accepted_draws'] == 1 for row in result['per_cell'].values())


def test_small_single_cell_p_does_not_enter_reading(monkeypatch):
    monkeypatch.setitem(j.RULE, 'ci_draws', 100)
    groups = {cell: [[dict(arm='deliver', score=1-i), dict(arm='withhold', score=i)]]*12
              for i, cell in enumerate(plan.DRIVE_ORDER)}
    scores = j.correctness(groups)
    assert scores['main']['per_cell'][plan.DRIVE_ORDER[0]]['p'] < .001
    result = j.readings(scores, dict(enough=True, ci95=[1,1], statistic=0))
    assert result['reading']['correct'] == result['reading']['time'] == 'fail'
    assert result['text'] == decision(.5,.5)['text']


def test_full_first_cell_clock_still_admits_the_second():
    # Claude's review, 2026-11-27: the round clock was raised from 44 to 48 hours so that the second cell is admitted
    # even when the first has used its whole clock (67,800 s + 103,800 s = 47.67 h).
    first, second = plan.DRIVE_ORDER
    clocks = [plan.POINTS[c]['blocks'] * budget.block_seconds(limit) + 1800
              for c,limit in zip((first, second), (900, 1800), strict=True)]
    assert clocks == [67800, 103800]
    use = dict(budget.CELL_LIMITS[first], hours=clocks[0]/3600, haiku_usd=budget.CELL_HAIKU_USD[first])
    assert budget.room(use, budget.CELL_LIMITS[second], clocks[1]/3600, budget.CELL_HAIKU_USD[second]) == []
    use['hours'] = (48*3600 - clocks[1])/3600 + .01
    assert budget.room(use, budget.CELL_LIMITS[second], clocks[1]/3600, budget.CELL_HAIKU_USD[second]) == ['hours']

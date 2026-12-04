"""Synthetic public records, scores and SQLite ledgers for the frozen G-line rules."""
import json
import sqlite3
from pathlib import Path

import pytest

from rsi_bline_v2_20261118.test_analysis import insert, dump
from .conftest import make_ledgers
from . import records
from .conftest import SELECTED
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
    original = records.once
    def publish(path, value):
        # No test creates a real protocol lock or authorization filename.
        return original(path.with_suffix('.fixture') if path.match('LOCK.*.json') else path, value)
    monkeypatch.setattr(records, 'once', publish)
    monkeypatch.setattr(records, 'committed', records.read)
    dump(tmp_path/'LOCK.screen.json', dict(tasks=[]))
    monkeypatch.setattr(plan, 'STAGE0', tmp_path/'LOCK.screen.json')
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    env = {}
    for item in SELECTED:
        folder = tmp_path/'results/environment'/item['short']
        dump(folder/'IMAGE.json', dict(id='fixture'))
        dump(folder/'ENVIRONMENT.json', dict(status='pass', task=item['task'], image_sha256=records.digest(folder/'IMAGE.json'),
                                             lock_sha256=records.digest(plan.STAGE0)))
        env[item['short']] = records.digest(folder/'ENVIRONMENT.json')
    dump(tmp_path/'results'/'SELECTION.json', dict(environment=env, selected=SELECTED, M=5, K=2, open_formal=True,
         stage0_sha256=a.digest(tmp_path/'LOCK.screen.json')))


def test_real_ledger_shapes_resends_504_unknowns_and_note_cutoff(tmp_path):
    ledgers = make_ledgers(tmp_path)
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-sx'
    lane = name + '-a2'
    with sqlite3.connect(ledgers['muse']) as db:
        insert(db, 'gateway', run, lane, state='unknown_released', http_status=504, reserved=1000)
        insert(db, 'cut', run, lane, state='unknown_released', http_status=502, input_bound=12, reserved=1_128_000,
               audit=dict(kind='muse_error_status', status=502, resent=True))
        insert(db, 'reply', run, 'writer-' + name + '-r2', created=5, tokens=9, op='/messages',
               usage=dict(input_tokens=2, output_tokens=3, cache_read_input_tokens=3, cache_creation_input_tokens=1))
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
        gateway='unknown', cut='muse_error_502', error='haiku_error_503', counter='haiku_error_529',
        last='haiku_error_500', loose='unknown', haiku_504='unknown')
    assert [ac.muse[key][k] for k in accounting.USAGE] == [2,3,3,1]
    early = ac.before_note[key]
    assert early['tokens'] == 1_001_012 and early['tokens_upper'] == 1_001_012 + 32_000 + 128_000
    assert early['requests'] == 4 and early['resent'] == 3 and early['count_requests'] == 1 and early['unknown'] == 1
    assert ac.groups[key]['tokens'] == early['tokens'] + 9 + 12345 + 100
    assert ac.groups[key]['requests'] == 7 and ac.groups[key]['unknown'] == 3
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
    assert use == pytest.approx(dict(hours=1360/3600, budget_usd=.52, muse_usd=.26, haiku_usd=.26,
                                     max_requests=4, max_tokens=232))
    assert budget.HAIKU_CEILING_USD == 185
    assert budget.ROUND_CAPS['hours'] == 146 and budget.SCREEN_CAPS['hours'] == 54
    assert budget.haiku_left(first, 2, files['haiku']) == 15.75


def synthetic_cell(root, cell, ledgers):
    """Twenty clean split groups. Reconstruct peer records using the public times only."""
    run = plan.run_id(cell)
    blocks, groups, rows = [], [], []
    schedule = list(map(list, plan.schedule(cell)))
    lock = root / f'LOCK.{cell}.json'
    dump(lock, dict(stage0_sha256=a.digest(root/'LOCK.screen.json'), selection_sha256=a.digest(root/'results'/'SELECTION.json'), schema='rsi-hline/2-lock', cell_id=cell, drive_order=list(plan.DRIVE_ORDER),
                    predictions=list(plan.PREDICTIONS), cell=plan.POINTS[cell], judgment=j.RULE, ours=dict(stop_tool={plan.SPLIT:False}),
                    block=dict(barrier=plan.BARRIER_RULE, stop_tool={plan.SPLIT:False}, order=schedule, group_attempts=8, assignment=plan.ASSIGNMENT,
                               seed_label_format=plan.SEED_FORMAT)))
    digest = a.digest(lock)
    expected = {}
    with sqlite3.connect(ledgers['muse']) as db:
        for block, order in enumerate(schedule, 1):
            name = f'b{block:02d}-sx'
            roster = [name+'-a2', name+'-a3']
            draw = plan.draw(cell, name, roster)
            split = dict(schema='rsi-hline/2-split', cell=cell, group=name, utc='fixture', ready_epoch=5,
                         seed_label=plan.seed_label(cell, name), starts=dict.fromkeys(roster, 1), in_flight=roster, **draw)
            registered = {f'{name}-a{k}': (1 if k<=3 else 8) for k in range(1, 9)}
            split.update(source_epoch=3.9, registered_epoch=4)
            barrier = dict(schema='rsi-hline/2-barrier', cell=cell, group=name, source=name+'-a1',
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
    record = dict(cell_id=cell, processes=[dict(process=run, leg=1, terminal=True, secured=True, lock_sha256=digest)],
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
        return a.analyze(tmp_path/'results/ANALYSIS', reviews, score=score,
                         score2=lambda _, r:1-expected[r['process'],r['id']], **opts)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run)
        assert entered.wait(10)
        second = pool.submit(run)
        release.set()
        result = first.result()
        with pytest.raises(FileExistsError):
            second.result()
    assert len(set(calls)) == len(calls) == 384
    strong, weak = (result['second'], result['first_grade']) if reverse else (result['first_grade'], result['second'])
    assert strong['reading']['correct'] == strong['reading']['time'] == 'pass'
    assert weak['reading']['correct'] == 'fail' and weak['reading']['adverse']['correct']
    assert result['reading'] == result['first_grade']['reading'] and not result['grade_agreement']['same_reading']
    assert strong['correctness']['exact_p'] == f'1/{2**48}'
    assert result['first_grade']['time'] == result['second']['time']
    assert result['first_grade']['time']['p'] == 1/200001
    assert strong['correctness']['main']['ci95'] == [1,1]
    assert result['reading']['sensitive_to_grading'] == dict(correct=True, time=False)
    assert j.SENSITIVE in result['first_grade']['text']
    assert result['descriptive']['actual_receipt']['deliver_received']['correct'] == (0 if reverse else 48)
    source_label = 'wrong' if reverse else 'correct'
    assert result['descriptive']['source_post_hoc'][source_label]['withhold']['scored'] == 48
    assert result['descriptive']['tokens']['tokens']['ratio'] == 1
    assert len(result['grade_agreement']['disagreements']) == 384
    assert a.read(tmp_path/'results/ANALYSIS/ANALYSIS.json')['first_grade'] == result['first_grade']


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
        a.analyze(tmp_path/'results/ANALYSIS', [folder], locks=tmp_path, data=tmp_path, ledgers=files, score=lambda *_:pytest.fail())
    assert not (tmp_path/'results/ANALYSIS/ANALYSIS.json').exists()

def test_peer_clock_boundary_and_missing_end():
    cell = plan.DRIVE_ORDER[1]
    gid, rid, ready = 'b02-sx', 'b02-sx-a1', 10.
    draw = plan.draw(cell, gid, [rid])
    split = dict(schema='rsi-hline/2-split', group=gid, cell=cell, seed_label=plan.seed_label(cell, gid),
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
    scores = dict(main=main, best=dict(ci95=correct_ci), worst=dict(statistic=worst_effect), exact_p=str(robust_p))
    time = dict(enough=True, statistic=time_effect, ci95=time_ci, mc_p_fraction=str(p2))
    return j.readings(scores, time, bad_groups)


@pytest.mark.parametrize(('p1','p2','expected'), [
    (.025,.05,('pass','pass')), (.02,.06,('pass','fail')), (.05,.01,('pass','pass')),
    (.06,.02,('fail','pass')), (.03,.04,('fail','fail')),
])
def test_holm(p1, p2, expected):
    outcome = decision(p1, p2)
    assert tuple(outcome['reading'][k] for k in ('correct','time')) == expected
    assert outcome['holm_p']['time'] == str(__import__('fractions').Fraction(str(p2)))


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
    assert result['per_cell'][plan.DRIVE_ORDER[0]]['ci95'] == [1,1]


def test_public_peer_age_and_encounter_use_registered_starts():
    cell, gid = plan.DRIVE_ORDER[0], 'b01-sx'
    source = gid+'-a1'
    peers = [gid+'-a2',gid+'-a3']
    draw = plan.draw(cell,gid,peers)
    times = dict(zip(peers, [10.,12.]))
    ready = 80.
    split = dict(schema='rsi-hline/2-split', group=gid, cell=cell, utc='fixture', source_epoch=11.,
                 registered_epoch=13., ready_epoch=ready, in_flight=peers, starts=times,
                 seed_label=plan.seed_label(cell,gid), **draw)
    group = dict(group=gid, block=1, source_position=source, note_ready_epoch=ready, split=split,
                 registered_starts=dict(times))
    group['registered_starts'][gid+'-a4'] = 82
    rows = [dict(id=p,end_epoch=83,received=False,requests_after_note_ready=0) for p in peers]
    public = evidence.peer_rows(cell, group, rows)
    assert [p['age_at_ready'] for p in public] == [70,68]
    assert [p['started_after_source'] for p in public] == [False,True]
    assert all(p['met_later_start'] for p in public)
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
    result = a.analyze(tmp_path/'results/ANALYSIS', folders, locks=tmp_path, ledgers=files, data=tmp_path, score=score, score2=score)
    assert result['unclean_peers'] == bad_peers
    for grade in (result['first_grade'], result['second']):
        assert grade['reading']['round'] == 'incomplete'
        assert grade['reading']['correct'] is grade['reading']['time'] is None
        assert grade['correctness']['excluded'][plan.DRIVE_ORDER[0]] == 'unit_incomplete'
        assert len(grade['bad_groups']) == 4
        assert grade['text'].startswith('判断不完整。') and j.PREFIX not in grade['text']
        assert '4 个组' in grade['text']
        assert plan.DRIVE_ORDER[1] + ' 单元坏了 0 个组' in grade['text']
        assert grade['per_configuration'][plan.DRIVE_ORDER[0]]['correct']['deliver_n'] == 20
    at_limit = [dict(cell=cell, group=f'b{k:02d}-sx') for cell in plan.DRIVE_ORDER for k in (1,2,3)]
    assert decision(.01,.02,bad_groups=at_limit)['reading']['round'] == 'judged'


@pytest.mark.parametrize('clock_stop', [True, False])
def test_formal_bad_count_uses_structure_and_cell_limits(tmp_path, fixture_locks, monkeypatch, clock_stop):
    monkeypatch.setitem(j.RULE, 'time_draws', 200)
    monkeypatch.setitem(j.RULE, 'ci_draws', 100)
    files = make_ledgers(tmp_path)
    first, other = plan.DRIVE_ORDER
    folders, scores = [], {}
    for cell in (first, other):
        folder, outcomes = synthetic_cell(tmp_path, cell, files)
        folders.append(folder)
        scores.update(outcomes)
        value = a.read(folder/a.PUBLIC)
        if cell == first:
            for group in value['groups'][:5]:
                rows = [r for r in value['rows'] if r['block'] == group['block']]
                rows[1].update(actor_status='safety_ceiling', ending='limit')
                group['task_faults'] = ['task container reached memory limit']
                group['peers'] = evidence.peer_rows(cell, group, rows)
                group['reasons'] = evidence.reasons(group, rows)
                assert not group['reasons']
            row = value['rows'][2]
            row.update(marks=['INTERRUPTED_UNKNOWN'], graded=False)
            group = value['groups'][0]
            group['peers'] = evidence.peer_rows(cell, group, [r for r in value['rows'] if r['block']==1])
            scores[row['process'], row['id']] = 1  # An unknown attempt may have a stale grade file.
        else:
            # The final two groups have no starts, attempts or ledger events.
            last = len(value['blocks']) - 2
            for key in ('blocks', 'groups', 'rows'):
                value[key] = [r for r in value[key] if r['block'] <= last]
            with sqlite3.connect(files['muse']) as db:
                for n in (last+1, last+2):
                    db.execute('DELETE FROM calls WHERE run_id=? AND id GLOB ?',
                               (plan.run_id(cell), f'{plan.run_id(cell)}b{n:02d}-*'))
            if clock_stop:
                value['processes'][-1]['stop_reason'] = 'next block did not fit remaining clock'
            else:
                value['processes'].append(dict(process=plan.run_id(cell, 2), leg=2, terminal=True, secured=True,
                    preflight_fault=dict(kind='false_positive')))
        value['summary'] = evidence.summary(value)
        dump(folder/a.PUBLIC, value)
    def score(_, row):
        return scores[row['process'], row['id']]
    result = a.analyze(tmp_path/'results/ANALYSIS', folders, locks=tmp_path, data=tmp_path, ledgers=files,
                       score=score, score2=score)
    for grade in (result['first_grade'], result['second']):
        assert [g['cell'] for g in grade['bad_groups']] == [other, other]
        assert (other in grade['correctness']['included']) is clock_stop
        assert (other in grade['time']['included']) is clock_stop
        assert result['units'][other] == ('complete' if clock_stop else 'unit_incomplete')
        assert first in grade['correctness']['included'] and first in grade['time']['included']
        assert grade['correctness']['worst']['per_cell'][first]['deliver_n'] == 24
    peer = next(p for p in result['peers'] if p['unknown_request'])
    assert peer['clean'] and not peer['ended_before_ready']
    assert 0 < peer['remaining_seconds'] < float('inf')
    assert peer['remaining_seconds'] == peer['end_epoch'] - peer['ready_epoch']
    assert peer['start_epoch'] == 1 and peer['ready_epoch'] == 5
    assert len(result['grade_agreement']['missing_grades']) == 1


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
    assert calls[:12] == [2]*12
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


@pytest.mark.parametrize('changed',['selection','stage0'])
def test_formal_input_digest_precedes_score_access(tmp_path,fixture_locks,changed):
    files=make_ledgers(tmp_path)
    cell=plan.DRIVE_ORDER[0]
    folder,_=synthetic_cell(tmp_path,cell,files)
    path=tmp_path/('results/SELECTION.json' if changed=='selection' else 'LOCK.screen.json')
    path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='digest'):
        a.analyze(tmp_path/'results/ANALYSIS',[folder],locks=tmp_path,data=tmp_path,ledgers=files,
                  score=lambda *_:pytest.fail('score opened before digest check'))


@pytest.mark.parametrize('ending,started', [('false_positive', 10), ('false_positive', 0), ('manual', 10),
                                           ('retryable', 10)])
def test_unit_endings_before_scores(tmp_path, fixture_locks, monkeypatch, ending, started):
    from unittest.mock import Mock
    import sys
    selection_path = tmp_path/'results/SELECTION.json'
    selected = [*SELECTED, dict(task='mteb-retrieve', short='mteb', effort='medium')]
    selection = dict(a.read(selection_path), selected=selected, K=3)
    dump(selection_path, selection)
    plan.configure_formal(selection)
    monkeypatch.setattr(plan, 'SELECTION', selection_path)
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    cell, *others = plan.DRIVE_ORDER
    files = make_ledgers(tmp_path)
    try:
        folder, _ = synthetic_cell(tmp_path, cell, files)
        review = a.read(folder/a.PUBLIC)
        assert len(review['groups']) == 20
        for key in ('rows', 'blocks', 'groups'):
            review[key] = [r for r in review[key] if r['block'] <= started]
        remaining = {r['id'] for r in review['rows']}
        with sqlite3.connect(files['muse']) as db:
            for n in range(started + 1, 21):
                db.execute('DELETE FROM calls WHERE id GLOB ?', (plan.run_id(cell) + f'b{n:02d}-*',))
        for other in others:
            dump(tmp_path/'results'/other/'NOT_STARTED.json', dict(cell=other, reason='Insufficient round budget: hours'))
        runs = review['processes']
        if started:
            runs.append(dict(process=plan.run_id(cell, 2), leg=2, secured=True, terminal=True))
        last = runs[-1]
        last['failure'] = 'ordinary driver failure'
        if ending != 'manual':
            last['preflight_fault'] = dict(kind=ending)
        review['summary'] = evidence.summary(review)
        for leg in runs:
            dump(tmp_path/leg['process']/'TERMINAL.json', dict(failure=dict(detail='synthetic')))
            dump(tmp_path/leg['process']/'CLEANUP.json', dict(passed=True))
        dump(folder/a.PUBLIC, review)
        out = tmp_path/'results/ANALYSIS'
        score = Mock(return_value=1)
        def analyze():
            return a.analyze(out, [folder], locks=tmp_path, data=tmp_path, ledgers=files, score=score, score2=score)
        if ending != 'false_positive':
            with pytest.raises(ValueError, match=f'{cell}: waiting for next leg'):
                analyze()
            score.assert_not_called()
            assert not (out/'SCORES_READ.json').exists()
        if ending == 'manual':
            monkeypatch.setattr(sys, 'argv', ['drive', '--end', cell, '--reason', 'fixture cannot resume'])
            cleanup = tmp_path/last['process']/'CLEANUP.json'
            dump(cleanup, dict(passed=False))
            with pytest.raises(RuntimeError, match='not secured'):
                drive.main()
            dump(cleanup, dict(passed=True))
            path = drive.main()
            record = a.read(path)
            assert record['last_leg'] == 2 and record['cell'] == cell and record['utc']
            with pytest.raises(FileExistsError):
                drive.main()
            with pytest.raises(RuntimeError, match='already closed'):
                drive.check_leg(cell, 3)
            def without_commit(p):
                if Path(p) == path:
                    raise ValueError('unit ending is uncommitted')
                return records.read(p)
            monkeypatch.setattr(records, 'committed', without_commit)
            with pytest.raises(ValueError, match='uncommitted'):
                analyze()
            score.assert_not_called()
            monkeypatch.setattr(records, 'committed', records.read)
        if ending == 'retryable':
            for n in (3, 4):
                runs.append(dict(last, leg=n, process=plan.run_id(cell, n)))
            dump(folder/a.PUBLIC, review)
        result = analyze()
        assert score.call_count == 2 * len(remaining)
        assert result['units'][cell] == 'unit_incomplete'
        for grade in (result['first_grade'], result['second']):
            assert len(grade['bad_groups']) == 20 - started
            assert cell not in grade['correctness']['included'] and cell not in grade['time']['included']
            assert all(c in grade['text'] for c in (cell, *others))
            assert grade['reading']['round'] == 'incomplete'
        assert result['coverage']['unit_endings'][cell]['kind'] == (
            'preflight_exhausted' if ending == 'retryable' else ending)
    finally:
        plan.configure(SELECTED)


def test_score_marker_survives_interruption_and_alternate_out(tmp_path, fixture_locks):
    from unittest.mock import Mock
    files = make_ledgers(tmp_path)
    reviews = [synthetic_cell(tmp_path, c, files)[0] for c in plan.DRIVE_ORDER]
    out = tmp_path/'results/ANALYSIS'
    marker = out/'SCORES_READ.json'
    def interrupted(*_):
        value = records.read(marker)
        assert value['commit'] and value['utc']
        raise InterruptedError('fixture interrupted during first grade')
    def analyze(folder, score):
        return a.analyze(folder, reviews, locks=tmp_path, data=tmp_path, ledgers=files, score=score)
    with pytest.raises(InterruptedError):
        analyze(out, interrupted)
    assert not (out/'ANALYSIS.json').exists()
    retry = Mock(return_value=0)
    with pytest.raises(ValueError, match='fixed'):
        analyze(tmp_path/'different', retry)
    retry.assert_not_called()
    assert analyze(out, retry)['grade_agreement']['both_scored'] == 0
    assert retry.call_count == 384


def test_resume_scores_after_interruption(tmp_path, fixture_locks, monkeypatch):
    files = make_ledgers(tmp_path)
    monkeypatch.setitem(j.RULE, 'time_draws', 100)
    monkeypatch.setitem(j.RULE, 'ci_draws', 50)
    folders = [synthetic_cell(tmp_path, cell, files)[0] for cell in plan.DRIVE_ORDER]
    seen = []
    def first(_, row):
        key = row['process'], row['id']
        assert key not in seen
        seen.append(key)
        return 1
    def interrupt(*args):
        raise KeyboardInterrupt
    out = tmp_path/'results/ANALYSIS'
    def run(second):
        return a.analyze(out, folders, locks=tmp_path, data=tmp_path, ledgers=files, score=first, score2=second)
    with pytest.raises(KeyboardInterrupt):
        run(interrupt)
    assert (out/'SCORES_READ.json').exists() and len(seen) == 1
    assert run(lambda *_: 0)['grade_agreement']['both_scored'] == 384


def test_native_score_input_survives_interruption_before_value(tmp_path, monkeypatch):
    out, source = tmp_path/'analysis', tmp_path/'runtime'
    row = dict(process='process', id='position')
    grade = source/'process/positions/position/grading/SCORE.json'
    dump(grade, dict(rewards=dict(reward=1)))
    read_once = a.checkpoint(out, a.native_score, 'grading')
    with monkeypatch.context() as patch:
        def interrupt(*_):
            raise KeyboardInterrupt
        patch.setattr(records, 'once', interrupt)
        with pytest.raises(KeyboardInterrupt):
            read_once(source, row)
    dump(grade, dict(rewards=dict(reward=0)))
    assert read_once(source, row) == 1

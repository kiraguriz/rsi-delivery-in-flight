"""Synthetic public records, scores and SQLite ledgers for the frozen D-line rules."""
import json
import sqlite3
from pathlib import Path

import pytest

from rsi_bline_v2_20261118.test_analysis import make_ledgers, insert, dump
from . import analyze as a, accounting, budget, drive, judgment as j, plan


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
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-of'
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
    run, name = plan.run_id(plan.DRIVE_ORDER[0]), 'b01-nw'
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


def formal_review(root, cell, files):
    schedule = list(map(list, plan.schedule(cell)))
    lock = root / f'LOCK.{cell}.json'
    dump(lock, dict(schema='rsi-dline/1-lock', cell_id=cell, cell=plan.POINTS[cell],
                    kind=plan.POINTS[cell]['kind'], drive_order=list(plan.DRIVE_ORDER),
                    predictions=list(plan.PREDICTIONS), judgment=j.RULE,
                    block=dict(order=schedule, group_attempts=8)))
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
                               rows=rows, groups=groups, blocks=blocks, summary=dict(positions=len(rows), graded=len(rows),
                               blocks_started=[b['block'] for b in blocks])))
    return folder


def pairs(sizes, contrasts):
    groups = []
    for cell, n, diff in zip(plan.DRIVE_ORDER, sizes, contrasts, strict=True):
        for block, order in enumerate(plan.schedule(cell)[:n], 1):
            for mode in order:
                groups.append(dict(cell=cell, mode=mode, block=block, actual_order=order,
                                   successes=4 + (diff if mode == plan.FINISH else 0), exclusions=[]))
    return j.paired(groups)


@pytest.mark.parametrize(('sizes', 'diffs', 'reading', 'second'), [
    ((8,8,6,6), (1,1,1,1), 'both', 'judged'),
    ((8,8,6,6), (0,0,2,2), 'first_only', 'judged'),
    ((5,5,6,6), (1,1,1,1), 'first_only', 'insufficient'),
    ((8,8,6,6), (0,0,0,0), 'none', 'gated'),
    ((8,8,6,6), (-1,-1,-1,-1), 'harm', 'gated'),
    ((4,4,6,6), (1,1,4,4), 'incomplete', 'gated'),
    ((5,4,5,5), (1,1,1,1), 'first_only', 'insufficient'),
])
def test_readings_and_minima(sizes, diffs, reading, second):
    result = j.readings(pairs(sizes, diffs))
    assert (result['reading'], result['second']['status']) == (reading, second)
    assert (result['second']['test'] is not None) == (second == 'judged')
    assert result['first']['effect'] == sum(diffs) / 4
    if reading == 'first_only':
        assert ('配对不足' in result['text']) == (second == 'insufficient')


def test_second_step_harm_has_priority():
    result = j.readings(pairs((8,8,6,6), (-1,-1,4,4)))
    assert result['first']['passed'] and result['second']['ci95'] == [-1, -1]
    assert result['reading'] == 'harm'


def test_exact_statistics_two_grades_and_coverage(tmp_path, fixture_locks):
    files = make_ledgers(tmp_path)
    folders = [formal_review(tmp_path, c, files) for c in plan.DRIVE_ORDER]
    opts = dict(locks=tmp_path, ledgers=files, data=tmp_path)
    def first(_, row):
        return int(row['n'] <= (6 if row['part'] == 'of' else 4))
    def second(_, row):
        return int(row['n'] <= 4)
    # One favorable allocation out of C(8,4)^2 * C(6,3)^2; second step uses just the first two cells.
    public = a.prepare(folders, locks=tmp_path, ledgers=files)[1]
    assert sum(r['started'] for r in public['summary'].values()) == 448
    for cell in plan.DRIVE_ORDER:
        (tmp_path / plan.run_id(cell)).mkdir()
    target = tmp_path / 'out'
    for missing in (0, 2):
        with pytest.raises(ValueError, match='Missing locked public review'):
            a.analyze(target, folders[:missing] + folders[missing+1:], score=lambda *_:pytest.fail('score read'), **opts)
    extra = tmp_path / plan.run_id(plan.DRIVE_ORDER[1], 2)
    extra.mkdir()
    with pytest.raises(ValueError, match=extra.name):
        a.analyze(target, folders, score=lambda *_:pytest.fail('unreviewed leg'), **opts)
    extra.rmdir()
    result = a.analyze(target, folders, score=first, score2=second, **opts)
    assert a.read(target/'ANALYSIS.json') == result
    primary = result['first_grade']
    for name, count in [('first', 70**2 * 20**2), ('second', 70**2)]:
        assert primary[name]['test'] == dict(at_least_observed=1, assignments=count, p=1/count)
        assert primary[name]['effect'] == 2 and primary[name]['ci95'] == [2, 2]
    assert primary['reading'] == 'both' and result['second_grade']['reading'] == 'none'
    assert result['coverage']['missing'] == [] and not result['grade_agreement']['same_reading']
    assert len(result['grade_agreement']['disagreements']) == 56
    assert result['descriptive']['seen']['successes']['test']['p'] == 1/400
    assert result['source_post_hoc']['same_class']['no_source'] == dict(pairs=28, mean_difference=2)
    for cell in plan.DRIVE_ORDER:
        n = plan.POINTS[cell]['blocks']
        assert result['descriptive'][cell]['successes']['test']['p'] == 1/(70 if n == 8 else 20)
        for key in ('seconds','tokens','tokens_upper'):
            assert result['descriptive'][cell][key]['ci95'] == [1,1]
        assert result['all_positions'][cell][plan.FINISH]['successes_by_block'] == [6]*n
    with pytest.raises(FileExistsError):
        a.analyze(target, folders, score=lambda *_:pytest.fail('repeat read'), **opts)


def test_partial_coverage_unknown_and_source_classification(tmp_path, fixture_locks):
    files = make_ledgers(tmp_path)
    cell = plan.DRIVE_ORDER[0]
    folder = formal_review(tmp_path, cell, files)
    review = a.read(folder / a.PUBLIC)
    group = next(g for g in review['groups'] if g['block'] == 1 and g['mode'] == plan.FINISH)
    group['source_position'] = group['group'] + '-a2'
    unknown = 'b02-of-a5'
    row = next(r for r in review['rows'] if r['id'] == unknown)
    row.update(graded=False, marks=['INTERRUPTED_UNKNOWN'])
    review['summary']['graded'] -= 1
    review['blocks'][1]['clean'][plan.FINISH] = False
    group = next(g for g in review['groups'] if g['group'] == 'b02-of')
    with sqlite3.connect(files['haiku']) as db:
        insert(db, 'unknown', plan.run_id(cell), unknown, state='unknown')
    group.update(total_usd=.26, haiku_usd=.25)
    dump(folder/a.PUBLIC, review)
    def score(_, r):
        return None if r['id'] == unknown else int(r['n'] <= 4)
    result = a.analyze(tmp_path/'out', [folder], locks=tmp_path, ledgers=files, data=tmp_path,
                       score=score, score2=lambda *_:1)
    assert result['first_grade']['first']['pairs'] == result['second_grade']['first']['pairs'] == 7
    assert result['coverage']['missing'] == list(plan.DRIVE_ORDER[1:])
    assert sum(r['planned'] for arms in result['all_positions'].values() for r in arms.values()) == 448
    assert result['all_positions'][cell][plan.FINISH]['unknown'] == 1
    lo, hi = (result['sensitivity'][k] for k in ('worst_for_inflight','best_for_inflight'))
    assert lo['pairs'] == hi['pairs'] == 8 and lo['effect'] == 0 and hi['effect'] == 1/8
    assert dict(A='no_source', B='correct', pairs=1, mean_difference=0) in result['source_post_hoc']['by_A_and_B']


def test_round_caps_and_driver(tmp_path, monkeypatch):
    files = make_ledgers(tmp_path)
    first, second, *rest = plan.DRIVE_ORDER
    a_run, b_run = plan.run_id(first), plan.run_id(second, 2)
    for provider, path in files.items():
        with sqlite3.connect(path) as db:
            insert(db, 'old', 'rsi-cline4-c4-medium-lste-1', 'b01-nw-a1')
            insert(db, 'held', a_run, 'b01-of-a2', state='pending', reserved=105)
            insert(db, 'known', b_run, 'b01-of-a2', tokens=11)
    for run, marker, seconds in [(a_run, 'CLEANUP', 700), (b_run, 'ABANDONED', 300), ('old','CLEANUP', 900)]:
        dump(tmp_path/run/'WORK_START.json', dict(epoch=0))
        dump(tmp_path/run/(marker+'.json'), dict(elapsed_seconds=seconds))
    live = plan.run_id(rest[0])
    dump(tmp_path/live/'WORK_START.json', dict(epoch=240))
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    use = budget.round_use(files, now=600)
    assert use == pytest.approx(dict(hours=1360/3600, budget_usd=.52, haiku_usd=.26, max_requests=4, max_tokens=232))
    assert budget.haiku_left(first, 2, files['haiku']) == 5.75
    assert budget.ROUND_CAPS == dict(hours=36, budget_usd=40, max_requests=80000, max_tokens=1200000000, haiku_usd=18)
    assert budget.HAIKU_CEILING_USD == 115
    assert set(budget.room(use, budget.ROUND_CAPS, 36, 18)) == set(budget.ROUND_CAPS)
    for cell, usd, requests, tokens, haiku in zip(plan.DRIVE_ORDER, (8,16,10,10), (20,30,20,20),
                                                   (3,5,3,3), (6,12,7,7), strict=True):
        caps = budget.CELL_LIMITS[cell]
        assert caps == dict(budget_usd=usd, max_requests=requests*1000, max_tokens=tokens*100_000_000)
        assert budget.CELL_HAIKU_USD[cell] == haiku and budget.room(use,caps,14,haiku) == []
    assert drive.parse([]) == [(rest[1], 1)]
    calls = []
    def launch(cell, leg):
        calls.append((cell,leg))
        return cell != second
    monkeypatch.setattr(drive, 'leg', launch)
    assert drive.main(drive.parse([first+':2',second,*rest])) == 1 and calls == [(first,2),(second,1)]
    run = tmp_path/a_run
    dump(run/'CLEANUP.json', dict(passed=True))
    dump(run/'TERMINAL.json', dict(failure=None, result=dict(next_block=9, whole_blocks=[1,2,3])))
    assert drive.ended(run, first)['clean'] and drive.ended(run, first)['last_block_run']
    dump(run/'FAILURE.json', {})
    assert not drive.ended(run,first)['clean']


def test_old_review_rejected_before_score_or_ledger(tmp_path):
    dump(tmp_path/a.PUBLIC, dict(cell_id='c4-medium-lste'))
    with pytest.raises(ValueError, match='Unknown'):
        a.analyze(tmp_path/'out', [tmp_path], data=tmp_path, score=lambda *_:pytest.fail('old score read'))


def test_concurrent_analysis_scores_once(tmp_path, fixture_locks):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    files = make_ledgers(tmp_path)
    cell = plan.DRIVE_ORDER[-1]
    folder = formal_review(tmp_path, cell, files)
    ready, release = Event(), Event()
    calls = []
    def score(_, row):
        calls.append(row['id'])
        ready.set()
        assert release.wait(5)
        return 1
    def run():
        return a.analyze(tmp_path/'out', [folder], locks=tmp_path, ledgers=files, data=tmp_path,
                         score=score, score2=lambda *_:1)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(run)
        assert ready.wait(5)
        second = pool.submit(run)
        release.set()
        assert first.result()['coverage']['supplied'] == [cell]
        with pytest.raises(FileExistsError):
            second.result()
    assert len(calls) == len(set(calls)) == 96


@pytest.mark.parametrize('defect', ['digest', 'summary', 'name', 'ledger', 'order'])
def test_public_review_inconsistency_prevents_score_access(tmp_path, fixture_locks, defect):
    files = make_ledgers(tmp_path)
    folder = formal_review(tmp_path, plan.DRIVE_ORDER[1], files)
    record = a.read(folder / a.PUBLIC)
    if defect == 'digest':
        record['processes'][0]['lock_sha256'] = 'wrong'
    elif defect == 'summary':
        record['summary']['positions'] -= 1
    elif defect == 'name':
        record['processes'][0]['process'] = 'rsi-cline4-c4-medium-lste-1'
    elif defect == 'ledger':
        record['groups'][0]['haiku_usd'] = .10
    else:
        record['blocks'][0]['groups_started_order'].reverse()
    dump(folder / a.PUBLIC, record)
    with pytest.raises(ValueError):
        a.analyze(tmp_path/'out', [folder], locks=tmp_path, ledgers=files, data=tmp_path,
                  score=lambda *_: pytest.fail('unverified records reached scoring'))

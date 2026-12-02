import json
import sqlite3

import pytest

from rsi_bline_v2_20261118.test_analysis import insert
from . import accounting, budget, compare, exact_stats, plan, writer_fix
from .fixtures import fixture_locks, make_ledgers


def test_exact_statistics():
    assert exact_stats.clopper_pearson(2, 5) == pytest.approx([.0527449505263, .8533672003653])
    assert exact_stats.clopper_pearson(0, 4) == pytest.approx([0., 1-.025**.25])
    assert exact_stats.clopper_pearson(4, 4) == pytest.approx([.025**.25, 1.])
    assert exact_stats.clopper_pearson(0, 0) is None
    assert exact_stats.fisher(1, 10, 11, 14) == pytest.approx(.00275945618522)
    assert exact_stats.fisher(0, 0, 1, 2) is None
    assert exact_stats.holm(dict(ml=.043, mh=.01, mx=.04)) == dict(ml=.08, mh=.03, mx=.08)
    assert exact_stats.holm(dict(ml=.04, mh=None, mx=.02)) == dict(ml=.08, mh=None, mx=.06)


def arm(k, total, limit=2, cost=.3, mean=4):
    return dict(approved_correct=k, approved_positions=total, accuracy=k/total if total else None,
                limit=limit, checker_usd=cost, mean_correct=mean)


@pytest.mark.parametrize('ml,mh,mx,chosen', [
    (arm(7,10,0), arm(8,10,1), arm(9,10,2), 'mx'),  # exactly ten points is outside the tie
    (arm(17,20,0), arm(9,10,1), arm(9,10,2), 'ml'),
    (arm(17,20,2,.1), arm(9,10,1,.3), arm(9,10,1,.2), 'mx'),
    (arm(17,20), arm(9,10), arm(9,10), 'ml'),
    (arm(0,0,0,0), arm(1,10), arm(0,10,0), 'mh'),
])
def test_selection(ml, mh, mx, chosen):
    assert exact_stats.interpret(dict(h=arm(9,10), ml=ml, mh=mh, mx=mx))['selected'] == chosen


@pytest.mark.parametrize('h,ml,verdict', [
    (arm(9,10,mean=5), arm(8,10,mean=4), 'not_worse'),
    (arm(9,10,mean=5), arm(8,10,mean=3.99), 'worse'),
    (arm(9,10), arm(79,100), 'worse'),
    (arm(0,0), arm(10,10), 'incomplete'),
    (arm(1,10), arm(0,0), 'incomplete'),
])
def test_verdict(h, ml, verdict):
    result = exact_stats.interpret(dict(h=h, ml=ml, mh=arm(0,0), mx=arm(0,0)))
    assert result['verdict'] == verdict and result['text']
    assert result['fisher']['mh']['p_holm'] is None and result['fisher']['mh']['reason']


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def sample(root, cell, files):
    run = plan.run_id(cell)
    point = plan.POINTS[cell]
    checker = budget.checker(cell)
    lock = root/f'LOCK.{cell}.json'  # fixture_locks maps even the exclusive name to .fixture
    put(lock, dict(cell=point, cell_id=cell, checker=checker, schema='rsi-ckcmp/1-lock',
                   writer_check=compare.writer.RULE, fixes=[writer_fix.record(cell)],
                   block=dict(order=[[plan.NEW_FREE]], group_attempts=8, drive_order=list(plan.DRIVE_ORDER))))
    proc = dict(process=run, leg=1, terminal=True, abandoned=False, checker=checker,
                lock_sha256=compare.digest(lock), transport={'CAP_TRUNCATIONS.jsonl': dict(count=2)},
                known_reply_cuts=[dict(provider='luna', resent=True), dict(provider=checker['provider'])],
                checker_cut_resends=1)
    block = dict(block=1, leg=1, finished=False, process=run, groups_started_order=[plan.NEW_FREE])
    group = dict(block=1, mode=plan.NEW_FREE, group='b01-nx', process=run, checker=checker, finished=False,
                 note_ready_epoch=4, source_position='b01-nx-a1', submitted=4, approved=2,
                 checker_usd=.03, total_usd=.06, practice_seconds=30)
    rows = []
    # One partially completed group, including an ungraded started position.
    for n, (sub, approved, ending, first, second) in enumerate([
        (1, 1, 'submitted', 1, 0), (2, 1, 'submitted', 0, 1), (1, 0, 'limit', 1, 1),
        (0, 0, 'other', None, None)], 1):
        rid = f'b01-nx-a{n}'
        row = dict(id=rid, block=1, part='nx', n=n, kind='attempt', process=run, started=True,
                   ending=ending, approved=approved, submitted=sub, marks=[], graded=first is not None)
        rows.append(row)
        if first is not None:
            for name, grade in [('grading', first), ('grading2', second)]:
                put(root/run/'positions'/rid/name/'SCORE.json', dict(rewards=dict(reward=grade)))
            for provider in ('luna', checker['provider']):
                with sqlite3.connect(files[provider]) as db:
                    insert(db, run+rid, run, rid, created=n)
    with sqlite3.connect(files[checker['provider']]) as db:
        insert(db, run+'-gate', run, 'technical')
    accounts = accounting.ledger([run], {(run, 'b01-nx'):group}, files)
    folder = root/'reviews'/cell
    put(folder/'PUBLIC_REVIEW.json', dict(cell_id=cell, reviewer_comment='offline fixture', scores_read=False,
        checker=checker, processes=[proc], blocks=[block], groups=[group], rows=rows, summary=dict(positions=4),
        ledger=accounting.report(accounts)))
    return folder


def test_mixed_ledgers_and_scores(tmp_path, fixture_locks):
    files = make_ledgers(tmp_path)
    folders = [sample(tmp_path, c, files) for c in ('k1-h', 'k1-mh', 'k2-h')]
    options = dict(locks=tmp_path, data=tmp_path, ledgers=files)
    def forbidden(*args):
        pytest.fail('public or rejected comparison attempted to grade')
    public = compare.compare(folders[:1], score=forbidden, **options)
    assert public['coverage']['omitted'] == ['k1-mh', 'k2-h']
    h = public['arms']['h']
    assert h['reply_cuts'] == dict(luna=1, haiku=1) and h['resends'] == 2
    assert h['transport']['CAP_TRUNCATIONS.jsonl'] == 2
    assert (h['submitted'], h['approved'], h['limit'], h['other']) == (4,2,1,1)
    with pytest.raises(ValueError, match='Missing locked public reviews'):
        compare.compare(folders[:1], out=tmp_path, score=forbidden, **options)
    stale_leg = tmp_path/plan.run_id('k1-h', 2)
    stale_leg.mkdir()
    with pytest.raises(ValueError, match='locked processes'):
        compare.compare(folders, out=tmp_path, score=forbidden, **options)
    stale_leg.rmdir()
    result = compare.compare(folders, out=tmp_path, **options)
    assert len(result['coverage']['missing']) == 13
    assert result['first']['verdict'] == result['second']['verdict'] == 'not_worse'
    assert result['grade_agreement']['both_scored'] == 9 and len(result['grade_agreement']['disagreements']) == 6
    for grade, source_correct in [('first', 1), ('second', 0)]:
        unit = result[grade]['cells']['k1-h']
        assert [unit[k] for k in ('attempts','started','scored','correct','approved_correct','limit_correct',
                                  'other_correct','source_correct','checker_requests')] == [8,4,3,2,1,1,0,source_correct,3]
        assert unit['note'] and unit['total_usd'] == pytest.approx(.06) and unit['process_total_usd'] == pytest.approx(.07)
        totals = result[grade]['arms']['h']
        assert totals['groups'] == 2 and totals['accuracy'] == .5 and totals['mean_correct'] == 2
        assert totals['notes'] == totals['sources'] == 2 and totals['sources_correct'] == 2*source_correct
        assert totals['mean_seconds'] == 30 and totals['checker_usd'] == pytest.approx(.06)
    assert json.loads((tmp_path/'COMPARE.json').read_text()) == result
    with pytest.raises(FileExistsError):
        compare.compare(folders, out=tmp_path, score=forbidden, **options)
    with sqlite3.connect(files['haiku']) as db:
        insert(db, 'drift', plan.run_id('k1-h'), 'technical')
    with pytest.raises(ValueError, match='ledger differs'):
        compare.compare(folders, score=forbidden, **options)


@pytest.mark.parametrize('defect', ['old_cell', 'digest', 'checker', 'run_id', 'orders', 'summary', 'counts', 'cost'])
def test_public_evidence_before_grades(tmp_path, fixture_locks, defect):
    files = make_ledgers(tmp_path)
    folder = sample(tmp_path, 'k1-mx', files)
    path = folder/'PUBLIC_REVIEW.json'
    review = json.loads(path.read_text())
    if defect == 'old_cell':
        review['cell_id'] = 'mt-low-eig-c'
    elif defect == 'digest':
        review['processes'][0]['lock_sha256'] = 'stale'
    elif defect == 'checker':
        review['processes'][0]['checker']['effort'] = 'low'
    elif defect == 'run_id':
        review['processes'][0]['process'] = plan.run_id('k1-mh')
    elif defect == 'orders':
        review['blocks'][0]['groups_started_order'].append('on_finish')
    elif defect == 'summary':
        review['summary']['positions'] = 7
    elif defect == 'counts':
        review['groups'][0]['approved'] = 9
    else:
        review['groups'][0]['total_usd'] = 99.
    put(path, review)
    with pytest.raises(ValueError):
        compare.compare([folder], data=tmp_path, locks=tmp_path, ledgers=files,
                        score=lambda *_: pytest.fail(), out=tmp_path)
    assert not (tmp_path/'COMPARE.json').exists()


def test_unknown_approved_grade(tmp_path, fixture_locks):
    files = make_ledgers(tmp_path)
    folders = [sample(tmp_path, c, files) for c in ('k1-h', 'k1-ml', 'k1-mh')]
    (tmp_path/plan.run_id('k1-mh')/'positions/b01-nx-a1/grading/SCORE.json').unlink()
    result = compare.compare(folders, out=tmp_path, data=tmp_path, ledgers=files, locks=tmp_path)
    mh = result['first']['arms']['mh']
    assert (mh['approved_unscored'], mh['approved_positions'], mh['approved_correct']) == (1, 2, 0)
    assert mh['accuracy'] is None and mh['ci95'] is None
    assert result['first']['verdict'] == 'incomplete' and result['second']['verdict'] == 'not_worse'

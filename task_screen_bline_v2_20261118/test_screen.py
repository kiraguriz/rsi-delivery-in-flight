"""Offline: the B line's screen. Its rule, its cells, a cell's three blocks on the scripted world, the reading of
locked reviews, the driver's reading of a leg's end and the round's room. No request is sent.

Run alone (a process runs one package's cells):
    python -m pytest -q -p no:cacheprovider task_screen_bline_v2_20261118/test_screen.py
"""
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from rsiagent_return_v3.bootstrap import activate

activate()

from task_screen_bline_v2_20261118 import budget, drive, rule, select  # noqa: E402

PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def result(first=(12, 6, 6, 5), note_blocks=3, with_note=(12, 9)):
    graded, right, done, done_right = first
    return dict(first=dict(graded=graded, right=right, done=done, done_right=done_right), note_blocks=note_blocks,
                with_note=dict(graded=with_note[0], right=with_note[1]))


# ---- the rule ----------------------------------------------------------------------------------------------------------

def test_the_candidates_are_the_plans_seven_in_its_order():
    assert [(t, e) for _, t, e in rule.CANDIDATES] == [
        ('tune-mjcf', 'low'), ('pytorch-model-cli', 'low'), ('largest-eigenval', 'medium'), ('code-from-image', 'medium'),
        ('largest-eigenval', 'low'), ('git-multibranch', 'low'), ('sparql-university', 'high')]
    assert len(set(rule.CELLS)) == 7 and rule.run_id('s2-medium-eig') == 'rsi-bscreen-medium-eig1'
    assert rule.run_id('s2-low-eig', 2) == 'rsi-bscreen-low-eig2' and set(rule.USED_BEFORE) <= set(rule.SHORT)


def test_gate_1_needs_ten_graded_three_right_and_three_wrong():
    assert rule.gates(result())['1'] and rule.gates(result(first=(12, 3, 3, 3)))['1']
    assert rule.gates(result(first=(12, 9, 9, 9)))['1'] and rule.gates(result(first=(10, 7, 7, 7)))['1']
    assert not rule.gates(result(first=(12, 2, 2, 2)))['1'] and not rule.gates(result(first=(12, 10, 10, 10)))['1']
    assert not rule.gates(result(first=(9, 5, 5, 5)))['1']          # too few graded
    assert not rule.gates(result(first=(10, 8, 8, 8)))['1']         # ten graded, only two wrong


def test_gate_2_needs_half_of_the_first_waves_finishers_right():
    assert rule.gates(result(first=(12, 4, 6, 3)))['2'] and rule.gates(result(first=(12, 4, 0, 0)))['2']
    assert not rule.gates(result(first=(12, 4, 7, 3)))['2']


def test_gate_3_needs_a_note_in_two_blocks_and_gate_4_six_noted_attempts_not_worse_than_the_first_wave():
    assert rule.gates(result(note_blocks=2))['3'] and not rule.gates(result(note_blocks=1))['3']
    assert rule.gates(result(with_note=(6, 3)))['4']                # 3/6 against 6/12: not below
    assert not rule.gates(result(with_note=(5, 5)))['4']            # too few
    assert not rule.gates(result(with_note=(8, 3)))['4']            # 3/8 below 6/12
    assert rule.gates(result(first=(11, 4, 4, 4), with_note=(7, 3)))['4']    # 3/7 above 4/11
    assert rule.eligible(result()) and not rule.eligible(result(note_blocks=1))


def test_choose_takes_eligible_points_in_order_one_effort_a_task_at_most_four():
    good, bad = result(), result(first=(12, 12, 12, 12))
    every = {c: good for c in rule.CELLS}
    chosen = rule.choose(every)
    assert chosen['taken'] == ['s2-low-mjcf', 's2-low-ptcli', 's2-medium-eig', 's2-medium-cfi'] and chosen['formal_round']
    assert chosen['used_before'] == ['s2-low-mjcf']
    # the first two at ceiling: the substitutes come in; largest-eigenval once, at its first eligible effort
    later = rule.choose(dict(every, **{'s2-low-mjcf': bad, 's2-low-ptcli': bad}))
    assert later['taken'] == ['s2-medium-eig', 's2-medium-cfi', 's2-low-gitmb', 's2-high-sparql']
    low_eig = rule.choose(dict(every, **{'s2-medium-eig': bad}))
    assert low_eig['taken'] == ['s2-low-mjcf', 's2-low-ptcli', 's2-medium-cfi', 's2-low-eig']
    few = rule.choose({'s2-low-mjcf': good, 's2-medium-eig': good, 's2-low-eig': good, 's2-low-ptcli': bad})
    assert few['taken'] == ['s2-low-mjcf', 's2-medium-eig'] and not few['formal_round']


# ---- the cells ---------------------------------------------------------------------------------------------------------

PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from task_screen_bline_v2_20261118 import bind, rule
c = bind()
from rsi_ladder_v1_20261109 import protocol as pilot
from rsi_bline_v1_20261114 import modes, tasks
from rsi_ours_v1_20261109 import protocol as ours
modes.adopt()
rows = ours.rows(1, 'round', c.CELL['task'], pilot.block_seed(1))
lock = c.lock()
import writer_concrete_v2_20261115 as wc
print(c.PARTS, c.GROUP_ATTEMPTS, c.BLOCKS_MAX, c.BLOCK_WORST_SECONDS, c.enough({}), len(rows),
      [r['round'] for r in rows], lock['kind'], lock['cell']['effort'], pilot.RUN_ID, pilot.CELL.task,
      pilot.OUTPUT == c.OUT_ROOT / rule.run_id(c.CELL_ID), wc.active(), lock['writer_check'] == wc.RULE,
      lock['rule'] == rule.RULE, lock['haiku_ceiling_usd'], lock['limits']['budget_usd'], c.CELL_WORK_SECONDS,
      tasks.SHORT[c.CELL['task']] == rule.SHORT[c.CELL['task']], pilot.REVERSE, sep='|')
"""


def probe(cell, leg='1'):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    done = subprocess.run([sys.executable, '-B', '-c', PROBE], env=dict(env, BLINE_CELL=cell, LADDER_LEG=leg),
                          capture_output=True, text=True, cwd=PARENT, check=True)
    return done.stdout.strip().splitlines()[-1].split('|')


def test_a_cell_is_three_blocks_of_one_round_group_of_eight_with_the_formal_rounds_writer_check():
    mjcf = probe('s2-low-mjcf')
    assert mjcf[:8] == ["('round',)", '8', '3', str(2 * (900 + 600) + 300), 'False', '8',
                        '[1, 1, 1, 1, 2, 2, 2, 2]', 'screen']
    assert mjcf[8:11] == ['low', 'rsi-bscreen-low-mjcf1', 'tune-mjcf']
    assert mjcf[11:15] == ['True', 'True', 'True', 'True'] and mjcf[15:18] == ['93.83', '4.0', '14400']
    assert mjcf[18] == 'True' and mjcf[19] == "{'tune-mjcf': {'empty': 'true'}}"
    gitmb = probe('s2-low-gitmb', '2')
    assert gitmb[9:11] == ['rsi-bscreen-low-gitmb2', 'git-multibranch'] and gitmb[3] == '3300'
    assert gitmb[16] == '8.0'                    # the wider dollar guard of a cell that had not run all its blocks
    cfi = probe('s2-medium-cfi')
    assert cfi[3] == str(2 * (1200 + 600) + 300) and cfi[8:10] == ['medium', 'rsi-bscreen-medium-cfi1']
    assert probe('s2-high-sparql')[8:11] == ['high', 'rsi-bscreen-high-sparql1', 'sparql-university']


def test_no_candidate_is_on_the_exclusion_list_and_each_fits_the_machine():
    from task_screen_bline_v2_20261118 import protocol  # noqa: F401  (git-multibranch joins the table)
    from rsi_bline_v1_20261114 import tasks
    seen = {task: tasks.task(task)['agent_seconds'] for _, task, _ in rule.CANDIDATES}
    assert seen == {'tune-mjcf': 900, 'pytorch-model-cli': 900, 'largest-eigenval': 900, 'code-from-image': 1200,
                    'git-multibranch': 900, 'sparql-university': 900}
    assert not set(seen) & tasks.excluded() and len(set(tasks.SHORT.values())) == len(tasks.SHORT)


def test_every_cell_has_its_committed_lock_and_an_approval_for_its_limits():
    for cell in rule.CELLS:
        lock = json.loads((drive.HERE / f'LOCK.{cell}.json').read_text())
        auth = json.loads((drive.HERE / f'AUTHORIZATION.{cell}.json').read_text())
        assert lock['cell_id'] == cell == auth['cell_id'] and lock['rule'] == json.loads(json.dumps(rule.RULE))
        assert auth['cell_limits'] == dict(budget.cell_limits(cell), work_seconds=budget.CELL_WORK_HOURS * 3600)
        assert lock['limits'] == dict(budget.cell_limits(cell), of='the cell, over all its legs')
        assert auth['approved_by_user'] is True and auth['delegated'] is True and auth['limits_set_by'] == 'Claude'
        assert '2026-11-10' == auth['standing_delegation']['date'] and auth['run_family'] == 'rsi-ladder'


# ---- a cell on the scripted world, its review and its counts -----------------------------------------------------------

def test_a_cell_runs_three_round_groups_and_only_the_second_wave_starts_with_the_note(tmp_path):
    from task_screen_bline_v2_20261118 import runner, review    # v2's runner: campaign.run runs the cell's blocks
    from rsi_ladder_v1_20261109 import campaign, preflight as pilot_preflight, runner as base
    from rsi_ladder_v1_20261109.test_ladder import Once, context, read
    from rsi_bline_v1_20261114 import modes, preflight
    import pressure_stale_wait_v1_20261115 as stale_wait
    assert campaign.run_block is modes.run_block and pilot_preflight.run is preflight.run and stale_wait.adopted()
    assert base.verify_package is runner.verify_package and runner.lock_path().name == 'LOCK.s2-low-mjcf.json'
    assert runner.PACKAGES[-3:] == ('rsi_bline_v1_20261114', 'writer_concrete_v2_20261115',
                                    'task_screen_bline_v2_20261118')
    assert 'rsi_ladder_v3_20261113' not in runner.PACKAGES and base.PACKAGES == runner.PACKAGES
    ctx, w, settled = context(tmp_path / 'run', Once())
    out = campaign.run(ctx, [1], runner.c.PARTS)
    root = ctx.runtime.root
    assert [b['block'] for b in out['blocks']] == [1, 2, 3] and out['next_block'] == 4 and not out['not_started']
    assert all(list(b['parts']) == ['round'] and len(b['parts']['round']['attempts']) == 8 for b in out['blocks'])
    positions = sorted(x.name for x in (root / 'positions').iterdir())
    assert len(positions) == 24 and all('-rd-a' in x for x in positions)
    for block in (1, 2, 3):
        got = [read(root / f'position_locks/b{block:02d}-rd-a{k}/PUBLIC_LOCK.json')['note_delivered'] for k in range(1, 9)]
        assert got == [False] * 4 + [True] * 4
    value = review.collect({1: root})
    assert [b['block'] for b in value['blocks']] == [1, 2, 3] and all(b['whole'] for b in value['blocks'])
    assert len(value['rows']) == 24 and len(value['groups']) == 3
    # scores as a reader of the locked record would find them: the first wave half right, the second all right
    found = select.counts(dict(value, cell_id='s2-low-mjcf'), lambda r: 1 if r['n'] > 4 or r['n'] % 2 else 0)
    assert found['first']['started'] == 12 and found['first']['graded'] == 12 and found['first']['right'] == 6
    assert found['with_note']['graded'] == 12 and found['with_note']['right'] == 12
    assert found['second_without_note']['started'] == 0 and found['note_blocks'] == 3
    assert [b['started_with_note'] for b in found['blocks']] == [4, 4, 4]
    assert all(b['source_wave'] == 1 and b['source'] for b in found['blocks'])
    assert found['gates'] == {'1': True, '2': True, '3': True, '4': True} and found['eligible']
    assert found['described']['share_right_first_wave'] == .5 and found['described']['share_right_with_note'] == 1.


# ---- reading locked reviews ---------------------------------------------------------------------------------------------

def fake_review(tmp_path, cell, first, second, notes=(True, True, True), scores_read=False):
    """A locked review of one cell: first / second are lists of 12 (status, reward) by wave; reward None = not graded."""
    folder = tmp_path / cell
    folder.mkdir()
    process = rule.run_id(cell)
    rows, groups = [], []
    for block in (1, 2, 3):
        for k in range(1, 9):
            status, reward = (first if k <= 4 else second)[(block - 1) * 4 + (k - 1) % 4]
            row = dict(id=f'b{block:02d}-rd-a{k}', process=process, part='rd', kind='attempt', n=k, block=block,
                       started=True, actor_status=status, active_seconds=100. * k, graded=reward is not None,
                       note_delivered=k > 4 and notes[block - 1])
            rows.append(row)
            if reward is not None:
                at = tmp_path / 'data' / process / 'positions' / row['id'] / 'grading'
                at.mkdir(parents=True, exist_ok=True)
                (at / 'SCORE.json').write_text(json.dumps(dict(rewards=dict(reward=reward))))
        groups.append(dict(group=f'b{block:02d}-rd', mode='round', block=block,
                           source_position=f'b{block:02d}-rd-a1' if notes[block - 1] else None,
                           note_ready_seconds=500. if notes[block - 1] else None))
    blocks = [dict(block=b, whole=True) for b in (1, 2, 3)]
    (folder / 'PUBLIC_REVIEW.json').write_text(json.dumps(dict(cell_id=cell, scores_read=scores_read, rows=rows,
                                                               groups=groups, blocks=blocks)))
    return folder


HALF = [('done', 1), ('done', 0), ('stopped', 0), ('done', 1)] * 3
ALL = [('done', 1)] * 12


def test_select_reads_locked_reviews_once_and_applies_the_rule(tmp_path):
    a = fake_review(tmp_path, 's2-low-mjcf', HALF, ALL)
    b = fake_review(tmp_path, 's2-low-ptcli', ALL, ALL)                               # at ceiling without a note
    c = fake_review(tmp_path, 's2-medium-eig', HALF, ALL, notes=(True, False, False))  # a note in one block only
    d = fake_review(tmp_path, 's2-medium-cfi', HALF, [('done', 0)] * 12)              # the note did not help
    e = fake_review(tmp_path, 's2-low-eig', HALF, ALL)
    f = fake_review(tmp_path, 's2-low-gitmb', [('done', 1), ('done', 0), ('stopped', None), ('done', 1)] * 3, ALL)
    v = select.select(tmp_path / 'out', [a, b, c, d, e, f], data=tmp_path / 'data')
    r = v['results']
    assert r['s2-low-mjcf']['gates'] == {'1': True, '2': True, '3': True, '4': True}
    assert r['s2-low-mjcf']['first']['right'] == 6 and r['s2-low-mjcf']['first']['done_right'] == 6
    assert r['s2-low-mjcf']['blocks'][0]['source_right'] is True
    assert r['s2-low-ptcli']['gates']['1'] is False
    assert r['s2-medium-eig']['gates'] == {'1': True, '2': True, '3': False, '4': False}
    assert r['s2-medium-eig']['with_note']['graded'] == 4 and r['s2-medium-eig']['second_without_note']['started'] == 8
    assert r['s2-medium-cfi']['gates'] == {'1': True, '2': True, '3': True, '4': False}
    assert r['s2-low-gitmb']['first']['graded'] == 9 and r['s2-low-gitmb']['gates']['1'] is False
    assert v['taken'] == ['s2-low-mjcf', 's2-low-eig'] and v['formal_round'] is False
    assert v['missing'] == ['s2-high-sparql'] and v['used_before'] == ['s2-low-mjcf']
    assert json.loads((tmp_path / 'out' / 'SELECTION.json').read_text())['taken'] == v['taken']
    with pytest.raises(FileExistsError):
        select.select(tmp_path / 'out', [a], data=tmp_path / 'data')


def test_select_refuses_a_review_read_before_its_lock(tmp_path):
    a = fake_review(tmp_path, 's2-low-mjcf', HALF, ALL, scores_read=True)
    with pytest.raises(RuntimeError, match='locked'):
        select.select(tmp_path / 'out', [a], data=tmp_path / 'data')


# ---- the driver --------------------------------------------------------------------------------------------------------

def test_the_driver_reads_a_legs_end_from_its_own_records(tmp_path):
    run = tmp_path / 'run'
    run.mkdir()
    assert drive.ended(run) == dict(clean=False, last_block_run=False, failure=None, cleanup_passed=None, blocks=0)
    (run / 'CLEANUP.json').write_text(json.dumps(dict(passed=True)))
    (run / 'TERMINAL.json').write_text(json.dumps(dict(failure=None, result=dict(blocks=[1, 2, 3], next_block=4,
                                                                                not_started=[]))))
    assert drive.ended(run)['clean'] and drive.ended(run)['last_block_run'] and drive.ended(run)['blocks'] == 3
    (run / 'TERMINAL.json').write_text(json.dumps(dict(failure=None, result=dict(blocks=[1, 2], next_block=3,
                                                                                not_started=[3]))))
    assert drive.ended(run)['clean'] and not drive.ended(run)['last_block_run']      # the clock held no third block
    (run / 'FAILURE.json').write_text('{}')
    assert not drive.ended(run)['clean']
    assert drive.parse(['s2-low-eig:2', 's2-low-gitmb']) == [('s2-low-eig', 2), ('s2-low-gitmb', 1)]
    assert drive.parse([]) == [(c, 1) for c in rule.CELLS]
    with pytest.raises(SystemExit):
        drive.parse(['s-max-sparql'])


def ledger(path, rows):
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT, run_id TEXT, state TEXT, reserved_usd REAL, reserved_tokens INT, '
                   'estimated_usd REAL, actual_tokens INT)')
        db.executemany('INSERT INTO calls VALUES (?,?,?,?,?,?,?)', rows)
    return path


def test_the_rounds_use_counts_only_its_runs_and_a_cell_starts_only_inside_the_caps(tmp_path):
    luna = ledger(tmp_path / 'luna.sqlite3', [('1', 'rsi-bscreen-low-mjcf1', 'known', 1., 1000, .2, 500),
                                             ('2', 'rsi-bscreen-low-mjcf1', 'unknown', 1., 1000, None, None),
                                             ('3', 'rsi-ladder-max-sparql9', 'known', 9., 9000, 9., 9000)])
    haiku = ledger(tmp_path / 'haiku.sqlite3', [('4', 'rsi-bscreen-low-mjcf1', 'known', 1., 2000, .3, 1500)])
    done, running = tmp_path / 'out' / 'rsi-bscreen-low-mjcf1', tmp_path / 'out' / 'rsi-bscreen-low-ptcli1'
    other = tmp_path / 'out' / 'rsi-bscreen-low-mjcf1-admission'
    for folder in (done, running, other):
        folder.mkdir(parents=True)
    (done / 'WORK_START.json').write_text(json.dumps(dict(epoch=0.)))
    (done / 'CLEANUP.json').write_text(json.dumps(dict(elapsed_seconds=3600.)))
    (running / 'WORK_START.json').write_text(json.dumps(dict(epoch=1000.)))
    use = budget.round_use(dict(luna=luna, haiku=haiku), tmp_path / 'out', now=1000. + 1800.)
    assert use == dict(budget_usd=pytest.approx(1.5), max_requests=3, max_tokens=3000, haiku_usd=pytest.approx(.3),
                       hours=pytest.approx(1.5))
    assert budget.room(use) == []
    assert budget.room(dict(use, max_tokens=1_150_000_000, hours=93.)) == ['max_tokens', 'hours']
    assert budget.room(dict(use, budget_usd=50.01)) == ['budget_usd']
    # seven cells' guards together stay inside the round's caps
    guards = [budget.cell_limits(cell)['budget_usd'] for cell in rule.CELLS]
    assert guards == [4.] + [8.] * 6 and sum(guards) <= budget.ROUND_CAPS['budget_usd']
    # four attempts with the Checker at once hold four Haiku reservations; the wider guard holds them and the cell's use
    assert 4 * 1.08 + 1. < budget.WIDER_USD
    assert 7 * budget.CELL_LIMITS['max_tokens'] <= budget.ROUND_CAPS['max_tokens']
    assert 7 * budget.CELL_WORK_HOURS <= budget.ROUND_CAPS['hours']
    assert budget.HAIKU_BEFORE_USD + budget.ROUND_CAPS['haiku_usd'] < 100


def test_the_launcher_names_its_log_and_pid_after_the_cells_run():
    from task_screen_bline_v2_20261118 import launch
    log, pid = launch.paths()
    assert log.name == 'launch-rsi-bscreen-low-mjcf1.log' and pid.name == 'RUNNER-rsi-bscreen-low-mjcf1.pid'
    assert log.parent == budget.OUT_ROOT

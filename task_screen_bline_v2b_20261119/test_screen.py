"""Offline: the screen's second batch. Its rule on top of the first batch's selection, its cells (one at an effort the
original's list did not name), a cell's three blocks on the scripted world, the reading of locked reviews, the
driver's reading of a leg's end and the round's room. No request is sent.

Run alone (a process runs one package's cells):
    python -m pytest -q -p no:cacheprovider task_screen_bline_v2b_20261119/test_screen.py
"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from rsiagent_return_v3.bootstrap import activate

activate()

from task_screen_bline_v2_20261118 import budget as first_budget, rule as first_rule  # noqa: E402
from task_screen_bline_v2b_20261119 import budget, drive, rule, select  # noqa: E402

PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def result(first=(12, 6, 6, 5), note_blocks=3, with_note=(12, 9)):
    graded, right, done, done_right = first
    return dict(first=dict(graded=graded, right=right, done=done, done_right=done_right), note_blocks=note_blocks,
                with_note=dict(graded=with_note[0], right=with_note[1]))


# ---- the rule ----------------------------------------------------------------------------------------------------------

def test_the_candidates_are_the_three_named_to_the_user_and_none_repeats_the_first_batch():
    assert [(t, e) for _, t, e in rule.CANDIDATES] == [
        ('build-pmars', 'low'), ('pytorch-model-cli', 'none'), ('tune-mjcf', 'medium')]
    assert [rule.run_id(c) for c in rule.CELLS] == [
        'rsi-bscreen-low-pmars1', 'rsi-bscreen-none-ptcli1', 'rsi-bscreen-medium-mjcf1']
    assert rule.run_id('s3-none-ptcli', 2) == 'rsi-bscreen-none-ptcli2'
    legs = (1, 2, 3, 4)
    assert not ({rule.run_id(c, n) for c in rule.CELLS for n in legs}
                & {first_rule.run_id(c, n) for c in first_rule.CELLS for n in legs})
    assert not set(rule.CELLS) & set(first_rule.CELLS)
    assert not {(t, e) for _, t, e in rule.CANDIDATES} & {(t, e) for _, t, e in first_rule.CANDIDATES}
    assert not {t for _, t, _ in rule.CANDIDATES} & {t for _, t, _ in rule.FIRST_TAKEN}
    assert len(set(rule.SHORT.values())) == len(rule.SHORT) and rule.USED_BEFORE is first_rule.USED_BEFORE


def test_the_first_batchs_taken_points_are_its_committed_selection():
    selection = json.loads((Path(PARENT) / 'task_screen_bline_v2_result_v1_20261118' / 'SELECTION.json').read_text())
    assert selection['taken'] == [c for c, _, _ in rule.FIRST_TAKEN] and selection['formal_round'] is False
    assert all(c in first_rule.CANDIDATES for c in rule.FIRST_TAKEN)
    assert rule.RULE['first_batch']['taken'] == [list(c) for c in rule.FIRST_TAKEN]


def test_the_cell_the_gates_and_their_numbers_are_the_first_batchs():
    assert rule.gates is first_rule.gates and rule.eligible is first_rule.eligible
    assert rule.RULE['gates'] == first_rule.RULE['gates'] and rule.RULE['cell'] == first_rule.RULE['cell']
    assert (rule.BLOCKS, rule.GROUP_ATTEMPTS, rule.WAVE, rule.TASKS_MAX, rule.TASKS_MIN) == (3, 8, 4, 4, 3)
    assert rule.eligible(result()) and not rule.eligible(result(first=(12, 10, 10, 10)))
    assert not rule.eligible(result(note_blocks=1)) and not rule.eligible(result(with_note=(5, 5)))


def test_choose_adds_to_the_first_batchs_two_in_order_at_most_two_and_one_is_enough():
    good, bad = result(), result(first=(12, 12, 12, 12))
    none = rule.choose({c: bad for c in rule.CELLS})
    assert none['taken'] == [] and none['all_taken'] == ['s2-medium-eig', 's2-high-sparql'] and not none['formal_round']
    assert none['first_batch'] == ['s2-medium-eig', 's2-high-sparql'] and none['used_before'] == ['s2-high-sparql']
    for cell in rule.CELLS:
        one = rule.choose(dict({c: bad for c in rule.CELLS}, **{cell: good}))
        assert one['taken'] == [cell] and one['formal_round'] and len(one['all_taken']) == 3
    every = rule.choose({c: good for c in rule.CELLS})
    assert every['taken'] == ['s3-low-pmars', 's3-none-ptcli'] and len(every['all_taken']) == 4
    assert every['used_before'] == ['s2-high-sparql']
    last = rule.choose({'s3-low-pmars': bad, 's3-none-ptcli': good, 's3-medium-mjcf': good})
    assert last['taken'] == ['s3-none-ptcli', 's3-medium-mjcf']
    assert last['used_before'] == ['s2-high-sparql', 's3-medium-mjcf']
    assert rule.choose({}) == dict(none, taken=[])                                   # no cell ran
    alone = rule.choose({'s3-medium-mjcf': good})                                    # the others did not run
    assert alone['taken'] == ['s3-medium-mjcf'] and alone['formal_round']


# ---- the cells ---------------------------------------------------------------------------------------------------------

PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from task_screen_bline_v2b_20261119 import bind, rule
c = bind()
from rsi_ladder_v1_20261109 import protocol as pilot
from rsi_original_v1_20261109 import protocol as original, routing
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
      tasks.SHORT[c.CELL['task']] == rule.SHORT[c.CELL['task']], pilot.REVERSE,
      pilot.CELL.effort, pilot.EFFORT_GATE[0][2], pilot.EFFORT_GATE[1][2], ','.join(original.EFFORTS),
      routing.p is original, lock['actor_efforts']['listed'] == list(original.EFFORTS), sep='|')
"""


def probe(cell, leg='1', code=PROBE):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    done = subprocess.run([sys.executable, '-B', '-c', code], env=dict(env, BLINE_CELL=cell, LADDER_LEG=leg),
                          capture_output=True, text=True, cwd=PARENT, check=True)
    return done.stdout.strip().splitlines()[-1].split('|')


def test_a_cell_is_three_blocks_of_one_round_group_of_eight_as_in_the_first_batch():
    pmars = probe('s3-low-pmars')
    assert pmars[:8] == ["('round',)", '8', '3', str(2 * (900 + 600) + 300), 'False', '8',
                         '[1, 1, 1, 1, 2, 2, 2, 2]', 'screen']
    assert pmars[8:11] == ['low', 'rsi-bscreen-low-pmars1', 'build-pmars']
    assert pmars[11:15] == ['True', 'True', 'True', 'True'] and pmars[15:18] == ['93.83', '10.0', '14400']
    assert pmars[18] == 'True' and pmars[19] == "{'build-pmars': {'empty': 'true'}}"
    assert pmars[20:23] == ['low', 'low', 'high'] and pmars[23] == 'low,medium,high,xhigh,max'
    mjcf = probe('s3-medium-mjcf', '2')
    assert mjcf[8:11] == ['medium', 'rsi-bscreen-medium-mjcf2', 'tune-mjcf'] and mjcf[3] == '3300'
    assert mjcf[20:23] == ['medium', 'medium', 'high'] and mjcf[23] == 'low,medium,high,xhigh,max'


def test_only_the_cell_at_none_adds_none_to_the_actors_efforts_and_its_gate_asks_for_it():
    ptcli = probe('s3-none-ptcli')
    assert ptcli[8:11] == ['none', 'rsi-bscreen-none-ptcli1', 'pytorch-model-cli']
    assert ptcli[20:23] == ['none', 'none', 'high']          # the cell, the effort gate's Actor row, the writer's row
    assert ptcli[23] == 'none,low,medium,high,xhigh,max' and ptcli[24:26] == ['True', 'True']
    assert ptcli[11:15] == ['True', 'True', 'True', 'True'] and ptcli[16] == '10.0'


SENDING = """
import json, pathlib, tempfile
from rsiagent_return_v3.bootstrap import activate
activate()
from task_screen_bline_v2b_20261119 import bind
c = bind()
from model_providers_v2 import responses
from model_providers_v2.native_tools import definitions
from rsi_ours_v1_20261109 import protocol as ours
from rsi_ours_v1_20261109.test_ours import Bodies, Clock, PROGRAM, ROUTE, ReplyStream, call, luna_client
tmp = pathlib.Path(tempfile.mkdtemp())
http = Bodies([ReplyStream([call('program', PROGRAM)]), ReplyStream([call('program', PROGRAM)])])
luna = luna_client(tmp, http, Clock(), c.CELL['effort'])
for route, kwargs in (
        (dict(lane='b01-rd-a1', phase='assessment', position='b01-rd-a1', framework_role='target'),
         dict(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))),
        (dict(lane='writer-b01-rd', phase='source_distillation', position='writer-b01-rd', framework_role='writer'),
         dict(system=ours.WRITER_SYSTEM, operation='source_distillation', items=[responses.message('user', '{}')]))):
    token = ROUTE.set(route)
    try:
        luna.generate(**kwargs)
    finally:
        ROUTE.reset(token)
print(luna.effort, *[b['reasoning']['effort'] for b in http.bodies],
      sorted(t['name'] for t in http.bodies[0]['tools']), bool(http.bodies[1].get('tools')), sep='|')
"""


def test_at_none_the_actors_request_carries_none_and_the_writers_high():
    assert probe('s3-none-ptcli', code=SENDING) == ['none', 'none', 'high', "['done', 'program', 'stop']", 'False']
    assert probe('s3-low-pmars', code=SENDING)[:3] == ['low', 'low', 'high']


def test_no_candidate_is_on_the_exclusion_list_and_each_fits_the_machine():
    from task_screen_bline_v2b_20261119 import protocol  # noqa: F401  (build-pmars joins the table)
    from rsi_bline_v1_20261114 import tasks
    seen = {task: tasks.task(task)['agent_seconds'] for _, task, _ in rule.CANDIDATES}
    assert seen == {'build-pmars': 900, 'pytorch-model-cli': 900, 'tune-mjcf': 900}
    assert not set(seen) & tasks.excluded() and len(set(tasks.SHORT.values())) == len(tasks.SHORT)
    assert tasks.TASKS['build-pmars'][0] == 'nonsecurity-screen2/tasks/build-pmars'


def test_every_cell_has_its_committed_lock_and_an_approval_that_quotes_the_user():
    for cell in rule.CELLS:
        lock = json.loads((drive.HERE / f'LOCK.{cell}.json').read_text())
        auth = json.loads((drive.HERE / f'AUTHORIZATION.{cell}.json').read_text())
        assert lock['cell_id'] == cell == auth['cell_id'] and lock['rule'] == json.loads(json.dumps(rule.RULE))
        assert auth['cell_limits'] == dict(budget.cell_limits(cell), work_seconds=budget.CELL_WORK_HOURS * 3600)
        assert lock['limits'] == dict(budget.cell_limits(cell), of='the cell, over all its legs')
        assert auth['approved_by_user'] is True and auth['delegated'] is True and auth['limits_set_by'] == 'Claude'
        assert auth['user_approval_text'] == '跑第二批吧' and auth['user_approval_date'] == '2026-11-19'
        assert '2026-11-10' == auth['standing_delegation']['date'] and auth['run_family'] == 'rsi-ladder'
        assert lock['round_caps'] == first_budget.ROUND_CAPS
        assert {k: v for k, v in auth['round_caps'].items() if k != 'of'} == first_budget.ROUND_CAPS


# ---- a cell on the scripted world, its review and its counts -----------------------------------------------------------

def test_a_cell_runs_three_round_groups_and_only_the_second_wave_starts_with_the_note(tmp_path):
    from task_screen_bline_v2b_20261119 import runner, review   # v2's runner: campaign.run runs the cell's blocks
    from rsi_ladder_v1_20261109 import campaign, preflight as pilot_preflight, runner as base
    from rsi_ladder_v1_20261109.test_ladder import Once, context, read
    from rsi_ladder_v2_20261110 import fixes
    from rsi_bline_v1_20261114 import modes, preflight
    import pressure_stale_wait_v1_20261115 as stale_wait
    assert campaign.run_block is modes.run_block and pilot_preflight.run is preflight.run and stale_wait.adopted()
    assert base.verify_package is runner.verify_package and runner.lock_path().name == 'LOCK.s3-low-pmars.json'
    assert runner.PACKAGES[-4:] == ('rsi_bline_v1_20261114', 'writer_concrete_v2_20261115',
                                    'task_screen_bline_v2_20261118', 'task_screen_bline_v2b_20261119')
    assert 'rsi_ladder_v3_20261113' not in runner.PACKAGES and base.PACKAGES == runner.PACKAGES
    # this cell (at low) runs with the screen's entries and without the entry of the cell at none
    assert fixes.FIXES[-2:] == (runner.V3_SENDING, runner.SCREEN) and runner.EFFORT_NONE not in fixes.FIXES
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
    found = select.counts(dict(value, cell_id='s3-low-pmars'), lambda r: 1 if r['n'] > 4 or r['n'] % 2 else 0)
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


def test_select_reads_locked_reviews_once_and_applies_the_rule_on_top_of_the_first_batch(tmp_path):
    a = fake_review(tmp_path, 's3-low-pmars', ALL, ALL)                                # at ceiling without a note
    b = fake_review(tmp_path, 's3-none-ptcli', HALF, ALL)
    v = select.select(tmp_path / 'out', [a, b], data=tmp_path / 'data')
    r = v['results']
    assert r['s3-low-pmars']['gates']['1'] is False and r['s3-low-pmars']['task'] == 'build-pmars'
    assert r['s3-none-ptcli']['gates'] == {'1': True, '2': True, '3': True, '4': True}
    assert r['s3-none-ptcli']['effort'] == 'none' and r['s3-none-ptcli']['first']['right'] == 6
    assert r['s3-none-ptcli']['blocks'][0]['source_right'] is True
    assert v['taken'] == ['s3-none-ptcli'] and v['all_taken'] == ['s2-medium-eig', 's2-high-sparql', 's3-none-ptcli']
    assert v['formal_round'] is True and v['missing'] == ['s3-medium-mjcf'] and v['used_before'] == ['s2-high-sparql']
    assert v['rule'] == rule.RULE
    assert json.loads((tmp_path / 'out' / 'SELECTION.json').read_text())['taken'] == v['taken']
    with pytest.raises(FileExistsError):
        select.select(tmp_path / 'out', [a], data=tmp_path / 'data')


def test_select_with_no_eligible_point_does_not_start_the_formal_round(tmp_path):
    a = fake_review(tmp_path, 's3-low-pmars', ALL, ALL)
    b = fake_review(tmp_path, 's3-none-ptcli', HALF, ALL, notes=(True, False, False))  # a note in one block only
    c = fake_review(tmp_path, 's3-medium-mjcf', HALF, [('done', 0)] * 12)              # the note did not help
    v = select.select(tmp_path / 'out', [a, b, c], data=tmp_path / 'data')
    assert v['results']['s3-none-ptcli']['gates'] == {'1': True, '2': True, '3': False, '4': False}
    assert v['results']['s3-medium-mjcf']['gates'] == {'1': True, '2': True, '3': True, '4': False}
    assert v['taken'] == [] and v['formal_round'] is False and v['missing'] == []


def test_select_refuses_a_review_read_before_its_lock_and_a_cell_of_the_first_batch(tmp_path):
    a = fake_review(tmp_path, 's3-low-pmars', HALF, ALL, scores_read=True)
    with pytest.raises(RuntimeError, match='locked'):
        select.select(tmp_path / 'out', [a], data=tmp_path / 'data')
    folder = tmp_path / 'old'
    folder.mkdir()
    (folder / 'PUBLIC_REVIEW.json').write_text(json.dumps(dict(cell_id='s2-low-eig', scores_read=False, rows=[],
                                                               groups=[], blocks=[])))
    with pytest.raises(ValueError, match='second batch'):
        select.select(tmp_path / 'out', [folder], data=tmp_path / 'data')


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
    assert drive.parse(['s3-none-ptcli:2', 's3-medium-mjcf']) == [('s3-none-ptcli', 2), ('s3-medium-mjcf', 1)]
    assert drive.parse([]) == [(c, 1) for c in rule.CELLS]
    with pytest.raises(SystemExit):
        drive.parse(['s2-low-eig'])                                                  # a cell of the first batch


def ledger(path, rows):
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT, run_id TEXT, state TEXT, reserved_usd REAL, reserved_tokens INT, '
                   'estimated_usd REAL, actual_tokens INT)')
        db.executemany('INSERT INTO calls VALUES (?,?,?,?,?,?,?)', rows)
    return path


def test_the_batch_runs_under_the_rounds_caps_which_count_both_batches(tmp_path):
    assert budget.ROUND_CAPS is first_budget.ROUND_CAPS and budget.HAIKU_BEFORE_USD == first_budget.HAIKU_BEFORE_USD
    assert budget.RUN_PREFIXES == ('rsi-bscreen-',) and budget.OUT_ROOT == first_budget.OUT_ROOT
    luna = ledger(tmp_path / 'luna.sqlite3', [('1', 'rsi-bscreen-low-mjcf1', 'known', 1., 1000, .2, 500),      # batch 1
                                             ('2', 'rsi-bscreen-none-ptcli1', 'unknown', 1., 1000, None, None),
                                             ('3', 'rsi-ladder-max-sparql9', 'known', 9., 9000, 9., 9000),
                                             ('5', 'luna-none-probe1', 'known', .3, 1000, .001, 300)])
    haiku = ledger(tmp_path / 'haiku.sqlite3', [('4', 'rsi-bscreen-low-pmars1', 'known', 1., 2000, .3, 1500)])
    done, running = tmp_path / 'out' / 'rsi-bscreen-low-pmars1', tmp_path / 'out' / 'rsi-bscreen-none-ptcli1'
    other = tmp_path / 'out' / 'rsi-bscreen-low-pmars1-admission'
    for folder in (done, running, other):
        folder.mkdir(parents=True)
    (done / 'WORK_START.json').write_text(json.dumps(dict(epoch=0.)))
    (done / 'CLEANUP.json').write_text(json.dumps(dict(elapsed_seconds=3600.)))
    (running / 'WORK_START.json').write_text(json.dumps(dict(epoch=1000.)))
    use = budget.round_use(dict(luna=luna, haiku=haiku), tmp_path / 'out', now=1000. + 1800.)
    assert use == dict(budget_usd=pytest.approx(1.5), max_requests=3, max_tokens=3000, haiku_usd=pytest.approx(.3),
                       hours=pytest.approx(1.5))
    assert budget.room(use) == []
    assert budget.room(dict(use, max_tokens=960_000_000, hours=93.)) == ['max_tokens', 'hours']
    assert budget.room(dict(use, budget_usd=44.01)) == ['budget_usd']
    assert budget.room(dict(use, max_requests=52_001)) == ['max_requests']
    # one guard for the three cells; it holds four Checker requests and the writer in flight, the dearest cell's
    # booked use in the first batch and as much again for failed requests booked at their reservation
    assert [budget.cell_limits(cell) for cell in rule.CELLS] == [budget.CELL_LIMITS] * 3
    assert 4 * 1.08 + .306 + 2.2 + 2.2 < budget.CELL_LIMITS['budget_usd']
    # what the first batch used, plus the three guards, stays inside the round's caps
    used = dict(budget_usd=5.71, max_requests=7802, max_tokens=110_300_000, hours=8.29)
    caps = budget.ROUND_CAPS
    assert all(used[k] + 3 * budget.CELL_LIMITS[k] <= caps[k] for k in ('budget_usd', 'max_requests', 'max_tokens'))
    assert used['hours'] + 3 * budget.CELL_WORK_HOURS <= caps['hours']
    assert budget.HAIKU_BEFORE_USD + caps['haiku_usd'] < 100


def test_the_launcher_names_its_log_and_pid_after_the_cells_run():
    from task_screen_bline_v2b_20261119 import launch
    log, pid = launch.paths()
    assert log.name == 'launch-rsi-bscreen-low-pmars1.log' and pid.name == 'RUNNER-rsi-bscreen-low-pmars1.pid'
    assert log.parent == budget.OUT_ROOT

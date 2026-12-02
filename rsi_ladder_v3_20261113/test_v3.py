"""Offline checks of version 3 (its low cell). Run this file alone: it loads the pilot's protocol for this cell.

Scripted models, directory guests, no network, no Docker; the ledgers are small files made here.
"""
import json

import pytest

from . import protocol as c, runner, launch
from rsi_ladder_v2_20261110 import analyze, cell, fixes, review, runner as v2
from rsi_ladder_v2_20261110.test_cell import PRACTICE, Breaking, book, fresh, ledgers
from rsi_ladder_v1_20261109 import campaign, protocol as p, runner as pilot_runner, runtime as pilot_runtime
from rsi_ladder_v1_20261109.test_ladder import Once, context, read
from rsi_ladder_v1_phase2_20261110 import phases
from rsi_share_v33.client import CPAError

V2 = c.HERE.parent / 'rsi_ladder_v2_20261110'


def test_the_cell_is_eight_low_blocks_of_the_scheduler_with_its_own_seed_and_run_name():
    assert (c.CELL_ID, c.LEG, c.BLOCKS, c.BLOCKS_MAX, c.DEFAULTS_FROM) == ('v3-low-sched', 1, 8, 9, 1)
    assert c.run_id(1) == 'rsi-ladder-low-sched11' and c.run_id(2) == 'rsi-ladder-low-sched12'
    assert (p.RUN_ID, p.CELL.task, p.CELL.effort, p.CELL.parts) == (
        'rsi-ladder-low-sched11', 'llm-inference-batching-scheduler', 'low', c.PARTS)
    assert p.EFFORT_GATE == (('effort-gate-actor', 'technical', 'low'), ('effort-gate-writer', 'writer', 'high'))
    assert p.SEED == c.SEED not in (2026110902, 2026111001, 2026111201) and p.order(1, c.PARTS) == c.PARTS
    assert launch.paths() == (p.OUT_ROOT / 'launch-rsi-ladder-low-sched11.log',
                              p.OUT_ROOT / 'RUNNER-rsi-ladder-low-sched11.pid')
    # v2's low cell ran as rsi-ladder-low-sched1 to 10; none of its run directories is a leg of this cell
    assert not {c.run_id(n) for n in range(1, 9)} & {f'rsi-ladder-low-sched{n}' for n in range(1, 11)}


def test_the_lock_is_the_protocol_and_differs_from_v2s_only_in_the_cell():
    lock, low = c.lock(), read(V2 / 'LOCK.json')
    assert read(c.HERE / 'LOCK.json') == json.loads(json.dumps(lock))
    for key in ('original', 'ours', 'machine', 'ceilings', 'scores', 'endings', 'haiku_cache', 'haiku_ceiling_usd',
                'block_worst_seconds', 'cleanup_seconds'):
        assert lock[key] == low[key], key
    assert lock['judgments'] == low['judgments'] and lock['block']['exams_per_set'] == low['block']['exams_per_set']
    assert lock['cell'] == dict(task=p.CELL.task, effort='low', whole_blocks=8, blocks_max=9, parts=list(c.PARTS),
                                first_run='rsi-ladder-low-sched11', writer_effort='high', seed=c.SEED)
    assert lock['schema'] == 'rsi-ladder/3-lock' and lock['version']['number'] == 3
    assert lock['original_defaults']['from_block'] == 1
    assert lock['block']['order'] == [list(p.order(b, c.PARTS)) for b in range(1, 10)] and '可以跑到第九块' in lock['stopping']
    assert lock['seed'] == c.SEED and lock['work_seconds'] == c.CELL_WORK_SECONDS >= 8 * 6.4 * 3600 + c.BLOCK_WORST_SECONDS / 2
    assert c.CELL_WORK_SECONDS == 120 * 3600 and '放开 80 小时的上限' in lock['stopping']   # from leg 3 (user, 11/14)
    assert (p.UNKNOWN_POSITIONS_MAX, p.DOCKER_POSITIONS_MAX) == (24, 4)


def test_v2s_modules_run_this_cell_with_every_fix_from_the_first_leg():
    assert v2.c is c and cell.c is c and review.c is c and analyze.c is c
    assert pilot_runner.verify_package is v2.verify_package and pilot_runner.validate_approval is v2.validate_approval
    assert pilot_runtime.create_clients is runner.create_clients and campaign.run is v2.run
    assert campaign.original_part is phases.original_part
    assert pilot_runner.PACKAGES == v2.PACKAGES == runner.PACKAGES
    assert runner.PACKAGES[-16:] == ('haiku_cache_v1_20261110', 'rsi_ladder_v1_phase2_20261110',
                                     'luna_unsent_retry_v1_20261110', 'ledger_release_v1_20261110',
                                     'luna_resend_v1_20261111', 'haiku_cap_closed_v1_20261111',
                                     'original_curriculum_output_v1_20261111', 'rsi_ladder_v2_20261110',
                                     'luna_incomplete_resend_v1_20261112', 'original_incomplete_reply_v1_20261112',
                                     'luna_auto_reply_v1_20261113', 'haiku_unknown_ending_v1_20261113',
                                     'haiku_error_resend_v1_20261113', 'original_verifier_ceiling_v1_20261113',
                                     'original_vm_boundary_v1_20261115', c.HERE.name)
    # v2's seven and the trial's three all run from leg 1; resending a Haiku request after an explicit error from leg 2
    assert [f['package'] for f in fixes.of(c.CELL_ID, 1)][-3:] == [
        'luna_incomplete_resend_v1_20261112 and original_incomplete_reply_v1_20261112', 'luna_auto_reply_v1_20261113',
        'haiku_unknown_ending_v1_20261113'] and len(fixes.of(c.CELL_ID, 1)) == 10
    assert [f['package'] for f in fixes.of(c.CELL_ID, 2)][-2:] == ['haiku_error_resend_v1_20261113',
                                                                   'original_verifier_ceiling_v1_20261113']
    assert len(fixes.of(c.CELL_ID, 2)) == 12 and len(fixes.of('a-later-cell', 1)) == 18
    # the container-boundary ending from leg 3 (2026-11-15)
    assert [f['package'] for f in fixes.of(c.CELL_ID, 3)][-1] == 'original_vm_boundary_v1_20261115'
    assert len(fixes.of(c.CELL_ID, 3)) == 13 and not getattr(phases.ending, 'vm_boundary', False)
    assert getattr(phases.ending, 'haiku_unknown', False)
    assert not getattr(phases.ending, 'verifier_ceiling', False)             # leg 1 ran without it (from leg 2 on)


def test_from_leg_1_luna_sends_a_cut_reply_again_and_may_end_a_reply_without_a_tool_call(tmp_path, monkeypatch):
    import luna_auto_reply_v1_20261113 as auto
    import rsi_share_v33.backend as cpa
    monkeypatch.setattr(cpa.Backend, 'chat', cpa.Backend.chat)
    monkeypatch.setattr(auto, 'STATE', dict(log=None))

    class Luna:
        def body(self, system, items, tools=None, *, cache_key=None):
            return dict(tools=tools, tool_choice='required') if tools else {}
    luna = Luna()
    monkeypatch.setattr(runner, 'V2_CLIENTS', lambda output, **kw: (luna, 'haiku', 'combined'))
    assert c.LEG == 1
    assert runner.create_clients(tmp_path / 'transport', effort='low') == (luna, 'haiku', 'combined')
    assert type(luna).incomplete_resends and luna.incomplete_log == str(tmp_path / 'transport' / 'LUNA_INCOMPLETE_RESENDS.jsonl')
    assert luna.auto_tool_choice and luna.body('s', [], [dict(name='program')])['tool_choice'] == 'auto'
    assert cpa.Backend.chat is auto.chat
    assert auto.STATE['log'] == tmp_path / 'transport' / 'LUNA_WITHOUT_TOOL_CALL.jsonl'


def test_from_leg_2_the_haiku_client_sends_a_request_again_after_an_explicit_error(tmp_path, monkeypatch):
    class Haiku:
        def _request(self, path, body, *, stream=False):
            return 'sent'
    haiku = Haiku()
    monkeypatch.setattr(runner, 'V2_CLIENTS', lambda output, **kw: (type('Luna', (), {})(), haiku, 'combined'))
    import luna_auto_reply_v1_20261113 as auto
    import rsi_share_v33.backend as cpa
    monkeypatch.setattr(cpa.Backend, 'chat', cpa.Backend.chat)
    monkeypatch.setattr(auto, 'STATE', dict(log=None))
    runner.create_clients(tmp_path / 'transport', effort='low')
    assert not getattr(haiku, 'error_resends', False)                         # leg 1 runs without it
    monkeypatch.setattr(c, 'LEG', 2)
    runner.create_clients(tmp_path / 'transport', effort='low')
    assert haiku.error_resends and haiku.error_resend_log == str(tmp_path / 'transport' / 'HAIKU_ERROR_RESENDS.jsonl')
    assert '能' in c.lock()['haiku_resent_requests']


def test_the_approval_on_file_names_this_cell_and_haikus_ceiling_holds(tmp_path):
    auth = read(c.HERE / 'AUTHORIZATION.v3-low-sched.json')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    v2.validate_approval(auth, clean)
    for bad in (dict(auth, cell_id='low-sched'), dict(auth, cell_limits=dict(auth['cell_limits'], budget_usd=50.))):
        with pytest.raises(RuntimeError, match='No approval'):
            v2.validate_approval(bad, clean)
    books = ledgers(tmp_path, dict(haiku=[('old', 51.14, 51.14, 1, 1), ('lost', None, 2.4, None, 1)]))
    assert v2.haiku_room(c.CELL_LIMITS, books['haiku']) == pytest.approx(53.54)
    over = ledgers(tmp_path / 'over', dict(haiku=[('old', 60.1, 60.1, 1, 1)])) if (tmp_path / 'over').mkdir() is None else None
    with pytest.raises(RuntimeError, match='ceiling'):
        v2.haiku_room(c.CELL_LIMITS, over['haiku'])


def test_a_whole_block_does_not_stop_the_cell_and_block_9_is_the_last(tmp_path, monkeypatch):
    ctx, w, settled = context(tmp_path, Once())
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)                 # the offline context runs two exams per set
    result = campaign.run(ctx, [1], c.PARTS, before=fresh(leg=3, started=list(range(1, 9)), next_block=9))
    assert [b['block'] for b in result['blocks']] == [9] and result['whole_blocks'] == [9] and result['next_block'] == 10
    assert not v2.complete(result)                             # one whole block is not eight pairs
    root = ctx.runtime.root
    assert read(root / 'blocks/b09/START.json')['seed'] == p.block_seed(9) and not (root / 'blocks/b10').exists()
    leg = read(root / 'LEG.json')
    assert leg['cell_id'] == 'v3-low-sched' and leg['blocks_max'] == 9 and leg['pairs_needed'] == dict(
        on_finish=8, live=8, ablation=8)
    with pytest.raises(RuntimeError, match='every block'):
        cell.check(dict(fresh(started=list(range(1, 10)), next_block=10), limits=dict(c.CELL_LIMITS),
                        work_seconds=c.CELL_WORK_SECONDS))
    assert c.enough({name: list(range(2, 10)) for name in c.COMPARISONS})
    assert not c.enough({name: list(range(2, 9)) for name in c.COMPARISONS})
    auth = read(c.HERE / 'AUTHORIZATION.v3-low-sched.json')
    assert auth['blocks_max_change']['user_text'] == '可以跑到第九块' and auth['blocks_max_change']['to'] == c.BLOCKS_MAX


def test_when_every_resend_is_cut_short_the_originals_part_ends_and_the_block_goes_on(tmp_path, monkeypatch):
    import sqlite3
    import original_incomplete_reply_v1_20261112 as incomplete
    path = tmp_path / 'luna.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY, state TEXT, receipt TEXT)')
        db.execute("INSERT INTO calls VALUES ('r-inc', 'known', ?)", (json.dumps(dict(response_status='incomplete')),))
    monkeypatch.setattr(phases, 'ending', phases.ending)
    monkeypatch.setattr(incomplete, 'LEDGER', incomplete.LEDGER)
    incomplete.adopt(path)                                     # what the runner does from leg 1 on
    script = Breaking({('memory', 'phase1-practice'): CPAError('known_unusable_response', 'r-inc')})
    ctx, w, settled = context(tmp_path, script)
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)
    monkeypatch.setattr(c, 'BLOCKS_MAX', 4)                    # one block is enough to see it
    result = campaign.run(ctx, [1], c.PARTS, before=fresh(leg=1, started=[1, 2, 3], next_block=4))
    root = ctx.runtime.root
    original = read(root / 'blocks/b04/BLOCK.json')['parts']['original']
    assert original['phase1']['status'] == 'interrupted' and 'phase2' not in original
    assert original['phase1']['known'] == dict(kind='position_incomplete', request_ids=['r-inc'])
    assert read(root / 'blocks/b04/original/phase1_INTERRUPTED.json')['known']['kind'] == 'position_incomplete'
    assert result['pairs'] == dict(on_finish=[], live=[], ablation=[4]) and result['whole_blocks'] == []


def test_a_whole_block_is_reviewed_before_its_scores(tmp_path, monkeypatch):
    ctx, w, settled = context(tmp_path, Once())
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)
    monkeypatch.setattr(c, 'BLOCKS_MAX', 1)                    # one block is enough to see it
    result = campaign.run(ctx, [1], c.PARTS, before=fresh())
    assert result['whole_blocks'] == [1] and not v2.complete(result)
    root = ctx.runtime.root
    (root / 'TERMINAL.json').write_text('{}')
    (root / 'CLEANUP.json').write_text(json.dumps(dict(elapsed_seconds=12., vm_stopped=True)))
    locked = review.lock('offline', tmp_path / 'result', {1: root})
    assert locked['scores_read'] is False and locked['summary']['whole'] == [1] and locked['cell_id'] == 'v3-low-sched'
    assert 'reward' not in json.dumps(locked)
    rows = [('luna', 'b01-phase1', 'known', 1000, .1, .2), ('haiku', 'b01-phase1', 'known', 500, .05, .1),
            ('luna', 'b01-phase2', 'known', 3000, .3, .4), ('luna', 'b01-of-a1', 'known', 200, .02, .03),
            ('luna', 'writer-b01-of', 'known', 50, .005, .01), ('luna', 'b01-lv-a1', 'known', 300, .03, .04),
            ('luna', 'b01-rd-a1', 'known', 700, .07, .1), ('luna', 'b01-none-e1', 'known', 9, .001, .002)]
    out = analyze.analyze(tmp_path / 'result', data=tmp_path, ledgers=book(tmp_path, rows))
    assert out['final']['primary']['on_finish']['reading'] == 'incomplete' and out['cell_id'] == 'v3-low-sched'
    assert out['descriptive']['exams']['none']['exams'] == 2 and 'judgments_from_that_block' not in out
    block = out['blocks'][0]
    assert block['original']['tokens'] == 4500 and block['on_finish']['tokens'] == 250 and block['live']['tokens'] == 300
    assert out['judgments']['primary']['on_finish']['pairs'] == 1 and out['judgments']['ablation']['pairs'] == 1


# ---- cells on a task beside the scheduler (2026-11-15) ----------------------------------------------------------------
NEW_TASK_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from rsi_ladder_v3_20261113 import protocol as c, runner, preflight
from rsi_ladder_v1_20261109 import protocol as p, preflight as pilot_preflight, runner as base
lock = c.lock()
spec = p.task()
print(c.NEW_TASK, c.LOCK_FILE.name, p.RUN_ID, p.TASKS, sorted(p.REVERSE[c.CELL['task']]), spec['agent_seconds'],
      list(spec['target_inputs']), lock['task']['target_inputs'] == list(spec['target_inputs']),
      pilot_preflight.run is preflight.run, base.verify_package is runner.verify_package,
      'rsi_bline_v1_20261114' in runner.PACKAGES, 'writer_concrete_v2_20261115' in runner.PACKAGES,
      lock['writer_check'].startswith('writer_concrete_v2_20261115'), c.writer_concrete.active(), sep='|')
"""


def test_a_cell_on_another_task_runs_it_with_its_inputs_lock_file_and_preflight():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    done = subprocess.run([sys.executable, '-B', '-c', NEW_TASK_PROBE], env=dict(env, LADDER_CELL='v3-max-sparql'),
                          capture_output=True, text=True, check=True,
                          cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    got = done.stdout.strip().splitlines()[-1].split('|')
    assert got == ['True', 'LOCK.v3-max-sparql.json', 'rsi-ladder-max-sparql1', "('sparql-university',)", "['empty']",
                   '900', "['/app/university_graph.ttl']", 'True', 'True', 'True', 'True', 'True', 'True', 'True']


def test_the_scheduler_cell_keeps_its_lock_preflight_and_packages():
    from rsi_ladder_v1_20261109 import preflight as pilot_preflight
    assert c.NEW_TASK is False and c.LOCK_FILE.name == 'LOCK.json'
    assert p.read(c.HERE / 'LOCK.json') == json.loads(json.dumps(c.lock()))
    assert pilot_preflight.run.__module__ == 'rsi_ladder_v1_20261109.preflight'
    assert 'rsi_bline_v1_20261114' not in runner.PACKAGES and 'writer_concrete_v2_20261115' not in runner.PACKAGES
    from opus_live_round_v1_20261109 import writer
    assert writer.concrete.__module__ == 'opus_live_round_v1_20261109.writer'   # numbers only, as the cell ran


def test_the_practice_check_lets_app_be_empty_only_where_the_task_table_says(tmp_path):
    from rsi_ladder_v1_20261109.test_ladder import stub_runtime
    from . import preflight, tasks
    empty = dict(practice=dict(exit_code=0, stdout=''), target=dict(exit_code=0, stdout=preflight.MARK + '\nREADONLY\n'))
    runtime, log = stub_runtime(tmp_path / 'sparql', empty)
    assert preflight.practice_check(runtime, 'image-id', tasks.task('sparql-university')) is True
    code = next(x[1] for x in log if x[0] == 'practice' and x[1] != 'close')
    assert '/app/university_graph.ttl' in code
    runtime, log = stub_runtime(tmp_path / 'doom', empty)
    with pytest.raises(RuntimeError, match='no model request'):
        preflight.practice_check(runtime, 'image-id', tasks.task('make-doom-for-mips'))
    assert set(tasks.ORIGINAL) == {cid_task for cid_task in (c.CELLS[k]['task'] for k in c.CELLS if k.startswith('v3-max-'))}


MAX_CELL_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
import collections, json
from rsi_ladder_v3_20261113 import protocol as c
from rsi_ladder_v1_20261109 import protocol as p
orders = [p.order(b) for b in range(1, 9)]
place = collections.Counter((x, i) for o in orders for i, x in enumerate(o[1:]))
after = collections.Counter((o[1:][i], o[1:][i + 1]) for o in orders for i in range(3))


def block(n, orig=True, of_s=100., lv_s=120., or_s=3000.):
    b = dict(block=n, on_finish=dict(seconds=of_s + n, tokens=1e6 + n, exam_successes=4, exam_unscored=0, successes=6),
             live=dict(seconds=lv_s + n, tokens=1.2e6 + n, exam_successes=4, exam_unscored=0, successes=6),
             round=dict(seconds=300. + n, tokens=1e6 + 2 * n, exam_successes=4, exam_unscored=0, successes=4))
    if orig:
        b['original'] = dict(seconds=or_s + n, tokens=1e7 + n, phase2_seconds=or_s / 2 + n, phase2_tokens=5e6 + n,
                             exam_successes=3, exam_unscored=0)
    return b
full = c.judge([block(n) for n in range(1, 9)])
two = c.judge([block(n, orig=n <= 2) for n in range(1, 9)])
print(json.dumps(dict(
    places=sorted(set(place.values())), afters=sorted(set(after.values())), pairs_after=len(after),
    first=sorted({o[0] for o in orders}), test=full.get('primary_test'),
    full=[full['primary'][v]['reading'] for v in ('on_finish', 'live')],
    paired=[full['primary_paired'][v]['reading'] for v in ('on_finish', 'live')],
    two=[two['primary'][v]['reading'] for v in ('on_finish', 'live')],
    two_paired=two['primary_paired']['on_finish']['reading'], ablation=full['ablation']['reading'])))
"""


def test_a_max_cell_runs_williams_squares_and_judges_ours_against_the_original_unpaired():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    done = subprocess.run([sys.executable, '-B', '-c', MAX_CELL_PROBE], env=dict(env, LADDER_CELL='v3-max-path'),
                          capture_output=True, text=True, check=True,
                          cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    got = json.loads(done.stdout.strip().splitlines()[-1])
    assert got['places'] == [2] and got['afters'] == [2] and got['pairs_after'] == 12 and got['first'] == ['none']
    assert got['test'] == 'unpaired' and got['full'] == ['faster_and_cheaper'] * 2
    assert got['paired'] == ['faster_and_cheaper'] * 2
    assert got['two'] == ['incomplete'] * 2 and got['two_paired'] == 'incomplete'   # two originals: even 8 of ours cannot pass
    assert got['ablation'] in ('faster_only', 'faster_and_more_successes')


def test_the_low_cell_keeps_its_rotation_and_its_paired_judgment():
    assert c.ORDER == 'rotation' and c.PRIMARY_TEST == 'paired' and p.order(2) == ('none', 'on_finish', 'live', 'round', 'original')
    blocks = json.loads((c.HERE.parent / 'rsi_ladder_v3_low_sched_result_v1_20261115' / 'ANALYSIS.json').read_text())['blocks']
    assert c.judge(blocks) == c.judge_paired(blocks) and 'primary_paired' not in c.judge(blocks)


def test_the_review_counts_version_3s_transport_records_by_block_and_part(tmp_path):
    from . import review as v3_review
    from rsi_ladder_v2_20261110 import review as v2_review
    (tmp_path / 'transport').mkdir()
    lines = [dict(position='b02-none-e3'), dict(position='b02-none-e1'), dict(position='b03-phase1-e2'),
             dict(lane='b03-phase2')]
    (tmp_path / 'transport' / 'LUNA_WITHOUT_TOOL_CALL.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in lines))
    got = v3_review.records(tmp_path)
    assert got['without_tool_call']['count'] == 4 and got['incomplete_resends']['count'] == 0
    assert got['without_tool_call']['by'] == [dict(block=2, part='none', count=2), dict(block=3, part='phase1', count=1),
                                              dict(block=3, part='phase2', count=1)]
    assert v2_review.collect is v3_review.collect and 'LUNA_WITHOUT_TOOL_CALL' in v2_review.FILES


STALE_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from rsi_ladder_v3_20261113 import runner
from rsi_ladder_v2_20261110 import fixes
import pressure_stale_wait_v1_20261115 as stale_wait
print(stale_wait.adopted(), 'pressure_stale_wait_v1_20261115' in runner.PACKAGES,
      'pressure_stale_wait_v1_20261115' in [f['package'] for f in fixes.of('v3-max-sparql', runner.c.LEG)], sep='|')
"""


def test_the_max_cell_waits_on_a_stale_memory_reading_from_leg_5_only():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    got = {}
    for leg in (4, 5):
        done = subprocess.run([sys.executable, '-B', '-c', STALE_PROBE], capture_output=True, text=True, check=True,
                              env=dict(env, LADDER_CELL='v3-max-sparql', LADDER_LEG=str(leg)),
                              cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        got[leg] = done.stdout.strip().splitlines()[-1]
    assert got == {4: 'False|False|False', 5: 'True|True|True'}


SETTLE_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from rsi_ladder_v3_20261113 import runner
from rsi_ladder_v2_20261110 import fixes
import haiku_unknown_settle_v1_20261116 as haiku_settle
print(haiku_settle.adopted(), 'haiku_unknown_settle_v1_20261116' in runner.PACKAGES,
      'haiku_unknown_settle_v1_20261116' in [f['package'] for f in fixes.of('v3-max-sparql', runner.c.LEG)], sep='|')
"""


def test_the_max_cell_settles_the_haiku_request_that_ended_a_phase_from_leg_6_only():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    got = {}
    for leg in (5, 6):
        done = subprocess.run([sys.executable, '-B', '-c', SETTLE_PROBE], capture_output=True, text=True, check=True,
                              env=dict(env, LADDER_CELL='v3-max-sparql', LADDER_LEG=str(leg)),
                              cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        got[leg] = done.stdout.strip().splitlines()[-1]
    assert got == {5: 'False|False|False', 6: 'True|True|True'}


BUDGET_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from rsi_ladder_v3_20261113 import runner
from rsi_ladder_v2_20261110 import fixes
from rsi_ladder_v1_phase2_20261110 import phases
print(getattr(phases.ending, 'role_budget', False), 'original_role_budget_v1_20261116' in runner.PACKAGES,
      'original_role_budget_v1_20261116' in [f['package'] for f in fixes.of('v3-max-sparql', runner.c.LEG)],
      getattr(phases.ending, 'vm_boundary', False), sep='|')
"""


def test_the_max_cell_ends_the_original_part_at_a_spent_role_from_leg_7_only():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    got = {}
    for leg in (6, 7):
        done = subprocess.run([sys.executable, '-B', '-c', BUDGET_PROBE], capture_output=True, text=True, check=True,
                              env=dict(env, LADDER_CELL='v3-max-sparql', LADDER_LEG=str(leg)),
                              cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        got[leg] = done.stdout.strip().splitlines()[-1]
    assert got == {6: 'False|False|False|True', 7: 'True|True|True|True'}


OWN_STOPS_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from rsi_ladder_v3_20261113 import runner, protocol as c
from rsi_ladder_v2_20261110 import fixes
from rsi_ladder_v1_phase2_20261110 import phases
print(getattr(phases.ending, 'original_stop', False), 'original_own_stops_v1_20261116' in runner.PACKAGES,
      'original_own_stops_v1_20261116' in [f['package'] for f in fixes.of('v3-max-sparql', runner.c.LEG)],
      getattr(phases.ending, 'role_budget', False), c.BLOCKS_MAX, c.CELL_LIMITS['budget_usd'],
      getattr(phases.ending, 'original_stop_v2', False), 'original_own_stops_v2_20261116' in runner.PACKAGES,
      'original_own_stops_v2_20261116' in [f['package'] for f in fixes.of('v3-max-sparql', runner.c.LEG)], sep='|')
"""


def test_the_max_cell_ends_the_original_part_at_its_own_stops_from_leg_8_and_may_start_block_12():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    got = {}
    for leg in (7, 8):
        done = subprocess.run([sys.executable, '-B', '-c', OWN_STOPS_PROBE], capture_output=True, text=True,
                              check=True, env=dict(env, LADDER_CELL='v3-max-sparql', LADDER_LEG=str(leg)),
                              cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        got[leg] = done.stdout.strip().splitlines()[-1]
    assert got == {7: 'False|False|False|True|12|42.0|False|False|False',
                   8: 'True|True|True|True|12|42.0|True|True|True'}
    auth = json.loads((c.HERE / 'AUTHORIZATION.v3-max-sparql.json').read_text())
    assert auth['blocks_max_change_2']['user_text'] == '再加两块吧，检查问题，别再坏了'
    assert (auth['blocks_max_change_2']['to'], auth['cell_limits']['budget_usd']) == (12, 42.0)

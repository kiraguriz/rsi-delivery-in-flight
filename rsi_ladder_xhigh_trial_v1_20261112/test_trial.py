"""Offline checks of the xhigh trial. Run this file alone: it loads the pilot's protocol for this cell.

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


def test_the_trial_is_one_xhigh_block_of_the_scheduler_with_its_own_seed_and_run_name():
    assert (c.CELL_ID, c.LEG, c.BLOCKS, c.BLOCKS_MAX, c.DEFAULTS_FROM) == ('xhigh-sched', 1, 1, 4, 1)
    assert c.run_id(2) == 'rsi-ladder-xhigh-sched2' and p.order(2, c.PARTS)[-1] == 'original'
    assert c.run_id(3) == 'rsi-ladder-xhigh-sched3'
    assert (p.RUN_ID, p.CELL.task, p.CELL.effort, p.CELL.parts) == (
        'rsi-ladder-xhigh-sched1', 'llm-inference-batching-scheduler', 'xhigh', c.PARTS)
    assert p.EFFORT_GATE == (('effort-gate-actor', 'technical', 'xhigh'), ('effort-gate-writer', 'writer', 'high'))
    assert p.SEED == c.SEED not in (2026110902, 2026111001) and p.order(1, c.PARTS) == c.PARTS
    assert launch.paths() == (p.OUT_ROOT / 'launch-rsi-ladder-xhigh-sched1.log',
                              p.OUT_ROOT / 'RUNNER-rsi-ladder-xhigh-sched1.pid')


def test_the_lock_is_the_protocol_and_differs_from_the_low_cells_only_in_the_trial():
    lock, low = c.lock(), read(V2 / 'LOCK.json')
    assert read(c.HERE / 'LOCK.json') == json.loads(json.dumps(lock))
    for key in ('original', 'ours', 'machine', 'ceilings', 'scores', 'endings', 'haiku_cache', 'haiku_ceiling_usd',
                'block_worst_seconds', 'cleanup_seconds'):
        assert lock[key] == low[key], key
    assert lock['judgments'] == low['judgments'] and lock['block']['exams_per_set'] == low['block']['exams_per_set']
    assert lock['cell'] == dict(task=p.CELL.task, effort='xhigh', whole_blocks=1, blocks_max=4, parts=list(c.PARTS),
                                first_run='rsi-ladder-xhigh-sched1', writer_effort='high')
    assert lock['original_defaults']['from_block'] == 1
    assert lock['block']['order'] == [list(p.order(b, c.PARTS)) for b in (1, 2, 3, 4)] and '重跑第三块' in lock['stopping']
    assert lock['seed'] == c.SEED and lock['work_seconds'] == c.CELL_WORK_SECONDS >= c.BLOCK_WORST_SECONDS + 3600
    assert (p.UNKNOWN_POSITIONS_MAX, p.DOCKER_POSITIONS_MAX) == (24, 4)


def test_v2s_modules_run_this_trial_with_every_fix_of_the_low_cell():
    assert v2.c is c and cell.c is c and review.c is c and analyze.c is c
    assert pilot_runner.verify_package is v2.verify_package and pilot_runner.validate_approval is v2.validate_approval
    assert pilot_runtime.create_clients is runner.create_clients and campaign.run is v2.run
    assert campaign.original_part is phases.original_part
    assert pilot_runner.PACKAGES == v2.PACKAGES == runner.PACKAGES
    assert runner.PACKAGES[-13:] == ('haiku_cache_v1_20261110', 'rsi_ladder_v1_phase2_20261110',
                                     'luna_unsent_retry_v1_20261110', 'ledger_release_v1_20261110',
                                     'luna_resend_v1_20261111', 'haiku_cap_closed_v1_20261111',
                                     'original_curriculum_output_v1_20261111', 'rsi_ladder_v2_20261110',
                                     'luna_incomplete_resend_v1_20261112', 'original_incomplete_reply_v1_20261112',
                                     'luna_auto_reply_v1_20261113', 'haiku_unknown_ending_v1_20261113', c.HERE.name)
    # v2's seven run from leg 1 (no fix names this cell); the incomplete reply of the original's roles from leg 2
    assert len(fixes.of(c.CELL_ID, 1)) == 7
    assert [f['package'] for f in fixes.of(c.CELL_ID, 2)][-1] == (
        'luna_incomplete_resend_v1_20261112 and original_incomplete_reply_v1_20261112')
    # a reply without a tool call goes to the framework from leg 3
    assert len(fixes.of(c.CELL_ID, 2)) == 8 and [f['package'] for f in fixes.of(c.CELL_ID, 3)][-2:] == [
        'luna_incomplete_resend_v1_20261112 and original_incomplete_reply_v1_20261112', 'luna_auto_reply_v1_20261113']


def test_from_leg_2_the_luna_client_sends_a_reply_cut_short_again(tmp_path, monkeypatch):
    class Luna:
        pass
    luna = Luna()
    monkeypatch.setattr(runner, 'V2_CLIENTS', lambda output, **kw: (luna, 'haiku', 'combined'))
    assert runner.create_clients(tmp_path / 'transport', effort='xhigh') == (luna, 'haiku', 'combined')
    assert not getattr(type(luna), 'incomplete_resends', False)              # leg 1 ran without it
    monkeypatch.setattr(c, 'LEG', 2)
    runner.create_clients(tmp_path / 'transport', effort='xhigh')
    assert type(luna).incomplete_resends and luna.incomplete_log == str(tmp_path / 'transport' / 'LUNA_INCOMPLETE_RESENDS.jsonl')
    assert not getattr(luna, 'auto_tool_choice', False)                       # nor did leg 2 offer auto


def test_from_leg_3_luna_may_end_a_reply_without_a_tool_call(tmp_path, monkeypatch):
    import luna_auto_reply_v1_20261113 as auto
    import rsi_share_v33.backend as cpa
    monkeypatch.setattr(cpa.Backend, 'chat', cpa.Backend.chat)
    monkeypatch.setattr(auto, 'STATE', dict(log=None))

    class Luna:
        def body(self, system, items, tools=None, *, cache_key=None):
            return dict(tools=tools, tool_choice='required') if tools else {}
    luna = Luna()
    monkeypatch.setattr(runner, 'V2_CLIENTS', lambda output, **kw: (luna, 'haiku', 'combined'))
    monkeypatch.setattr(c, 'LEG', 3)
    runner.create_clients(tmp_path / 'transport', effort='xhigh')
    assert type(luna).incomplete_resends and luna.auto_tool_choice
    assert luna.body('s', [], [dict(name='program')])['tool_choice'] == 'auto' and luna.body('s', []) == {}
    assert cpa.Backend.chat is auto.chat
    assert auto.STATE['log'] == tmp_path / 'transport' / 'LUNA_WITHOUT_TOOL_CALL.jsonl'


def test_the_approval_on_file_names_this_trial_and_haikus_ceiling_holds(tmp_path):
    auth = read(c.HERE / 'AUTHORIZATION.xhigh-sched.leg4.json')              # the approval now in force
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    v2.validate_approval(auth, clean)
    for bad in (dict(auth, cell_id='low-sched'), dict(auth, cell_limits=dict(auth['cell_limits'], budget_usd=50.))):
        with pytest.raises(RuntimeError, match='No approval'):
            v2.validate_approval(bad, clean)
    books = ledgers(tmp_path, dict(haiku=[('old', 48.7, 48.7, 1, 1), ('lost', None, 2.4, None, 1)]))
    assert v2.haiku_room(c.CELL_LIMITS, books['haiku']) == pytest.approx(51.1)
    over = ledgers(tmp_path / 'over', dict(haiku=[('old', 75.1, 75.1, 1, 1)])) if (tmp_path / 'over').mkdir() is None else None
    with pytest.raises(RuntimeError, match='ceiling'):
        v2.haiku_room(c.CELL_LIMITS, over['haiku'])


def test_leg_4_runs_block_4_and_stops_whole_or_not(tmp_path, monkeypatch):
    script = Breaking({('memory', 'phase2-practice'): CPAError('unknown', 'request-lost')}, PRACTICE)
    ctx, w, settled = context(tmp_path, script)
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)                 # the offline context runs two exams per set
    result = campaign.run(ctx, [1], c.PARTS, before=fresh(leg=4, started=[1, 2, 3], next_block=4))
    assert [b['block'] for b in result['blocks']] == [4] and result['whole_blocks'] == [] and result['next_block'] == 5
    assert result['pairs'] == dict(on_finish=[], live=[], ablation=[4]) and not runner.v2.complete(result)
    root = ctx.runtime.root
    record = read(root / 'blocks/b04/BLOCK.json')
    assert record['parts']['original']['phase2']['status'] == 'interrupted' and record['order'] == list(p.order(4, c.PARTS))
    assert read(root / 'blocks/b04/START.json')['seed'] == p.block_seed(4) and not (root / 'blocks/b05').exists()
    leg = read(root / 'LEG.json')
    assert leg['cell_id'] == 'xhigh-sched' and leg['blocks_max'] == 4 and leg['before']['next_block'] == 4
    assert w.factory.held == 0 and not w.factory.active


def test_when_every_resend_is_cut_short_the_originals_part_ends_and_the_block_goes_on(tmp_path, monkeypatch):
    import sqlite3
    import original_incomplete_reply_v1_20261112 as incomplete
    path = tmp_path / 'luna.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY, state TEXT, receipt TEXT)')
        db.execute("INSERT INTO calls VALUES ('r-inc', 'known', ?)", (json.dumps(dict(response_status='incomplete')),))
    monkeypatch.setattr(phases, 'ending', phases.ending)
    incomplete.adopt(path)                                     # what the runner does from leg 2 on
    script = Breaking({('memory', 'phase1-practice'): CPAError('known_unusable_response', 'r-inc')})
    ctx, w, settled = context(tmp_path, script)
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)
    result = campaign.run(ctx, [1], c.PARTS, before=fresh(leg=4, started=[1, 2, 3], next_block=4))
    root = ctx.runtime.root
    original = read(root / 'blocks/b04/BLOCK.json')['parts']['original']
    assert original['phase1']['status'] == 'interrupted' and 'phase2' not in original
    assert original['phase1']['known'] == dict(kind='position_incomplete', request_ids=['r-inc'])
    assert read(root / 'blocks/b04/original/phase1_INTERRUPTED.json')['known']['kind'] == 'position_incomplete'
    assert result['pairs'] == dict(on_finish=[], live=[], ablation=[4]) and result['whole_blocks'] == []


def test_a_whole_block_completes_the_trial_and_is_reviewed_before_its_scores(tmp_path, monkeypatch):
    ctx, w, settled = context(tmp_path, Once())
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)
    result = campaign.run(ctx, [1], c.PARTS, before=fresh())
    assert result['whole_blocks'] == [1] and v2.complete(result)
    root = ctx.runtime.root
    (root / 'TERMINAL.json').write_text('{}')
    (root / 'CLEANUP.json').write_text(json.dumps(dict(elapsed_seconds=12., vm_stopped=True)))
    locked = review.lock('offline', tmp_path / 'result', {1: root})
    assert locked['scores_read'] is False and locked['summary']['whole'] == [1] and locked['cell_id'] == 'xhigh-sched'
    assert 'reward' not in json.dumps(locked)
    rows = [('luna', 'b01-phase1', 'known', 1000, .1, .2), ('haiku', 'b01-phase1', 'known', 500, .05, .1),
            ('luna', 'b01-phase2', 'known', 3000, .3, .4), ('luna', 'b01-of-a1', 'known', 200, .02, .03),
            ('luna', 'writer-b01-of', 'known', 50, .005, .01), ('luna', 'b01-lv-a1', 'known', 300, .03, .04),
            ('luna', 'b01-rd-a1', 'known', 700, .07, .1), ('luna', 'b01-none-e1', 'known', 9, .001, .002)]
    out = analyze.analyze(tmp_path / 'result', data=tmp_path, ledgers=book(tmp_path, rows))
    assert out['final']['primary']['on_finish']['reading'] == 'incomplete' and out['cell_id'] == 'xhigh-sched'
    assert out['descriptive']['exams']['none']['exams'] == 2 and 'judgments_from_that_block' not in out
    block = out['blocks'][0]
    assert block['original']['tokens'] == 4500 and block['on_finish']['tokens'] == 250 and block['live']['tokens'] == 300
    assert out['judgments']['primary']['on_finish']['pairs'] == 1 and out['judgments']['ablation']['pairs'] == 1

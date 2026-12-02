"""Offline checks of a cell and its legs. Run this file alone: it loads the pilot's protocol for this cell.

Scripted models, directory guests, no network, no Docker; the ledgers are small files made here.
"""
import json
import sqlite3

import pytest

from . import protocol as c, cell, runner
from rsi_ladder_v1_20261109 import campaign, protocol as p, runner as pilot_runner, runtime as pilot_runtime
from rsi_ladder_v1_20261109.test_ladder import Once, context, lines, read
from rsi_ladder_v1_phase2_20261110 import phases
from rsi_original_v1_20261109 import protocol as original
from rsi_share_v33.client import CPAError

PRACTICE = {('phase2-target', 'cycle_001'): 'FAIL'}            # the first target attempt fails, so Phase 2 practises


class Breaking(Once):
    """The first request of a listed (role, phase) fails with the given exception."""
    def __init__(self, breaks=None, verdicts=None):
        super().__init__()
        self.breaks = dict(breaks or {})
        self.verdicts.update(verdicts or {})

    def answer(self, *, role, phase, position, **kw):
        if (role, phase) in self.breaks:
            raise self.breaks.pop((role, phase))
        return super().answer(role=role, phase=phase, position=position, **kw)


# ---- the cell and its lock -------------------------------------------------------------------------------------------

def test_the_cell_is_the_low_scheduler_cell_with_its_own_seed_and_run_names():
    assert (c.CELL_ID, c.LEG, c.BLOCKS, c.BLOCKS_MAX, c.DEFAULTS_FROM) == ('low-sched', 1, 8, 20, 9)
    assert (p.RUN_ID, p.CELL.task, p.CELL.effort, p.CELL.parts) == (
        'rsi-ladder-low-sched5', 'llm-inference-batching-scheduler', 'low', c.PARTS)
    assert c.run_id(1) == 'rsi-ladder-low-sched5' and c.run_id(3) == 'rsi-ladder-low-sched7'
    assert c.output(2) == p.OUT_ROOT / 'rsi-ladder-low-sched6' and not p.PILOT
    assert p.SEED == c.SEED != 2026110902 and len({p.block_seed(b) for b in range(1, 15)}) == 14
    orders = [p.order(b, c.PARTS) for b in range(1, 9)]
    assert all(o[0] == 'none' for o in orders)
    for name in ('original', 'on_finish', 'live', 'round'):   # in eight blocks every part runs twice in each place
        assert sorted(o.index(name) for o in orders) == [1, 1, 2, 2, 3, 3, 4, 4]


def test_the_lock_is_the_protocol_and_the_pilots_rules_are_unchanged():
    lock = c.lock()
    assert read(c.HERE / 'LOCK.json') == json.loads(json.dumps(lock))
    first = read(p.HERE / 'LOCK.json')
    for key in ('ours', 'machine', 'scores'):
        assert lock[key] == first[key]
    assert {k: v for k, v in lock['original'].items() if k != 'phase2_ceiling_seconds'} == {
        k: v for k, v in first['original'].items() if k != 'phase2_ceiling_seconds'}
    assert lock['original']['phase2_ceiling_seconds'] == original.PHASE2_CEILING_SECONDS == c.PHASE2_CEILING_SECONDS
    assert lock['block']['exams_per_set'] == 4 and len(lock['block']['order']) == c.BLOCKS_MAX
    assert lock['cell'] == dict(task=p.CELL.task, effort='low', whole_blocks=8, blocks_max=20, parts=list(c.PARTS),
                                first_run='rsi-ladder-low-sched5')
    assert lock['limits']['budget_usd'] == c.CELL_LIMITS['budget_usd'] and lock['work_seconds'] == c.CELL_WORK_SECONDS
    assert 'run_id' not in lock and lock['judgments']['pairs_min'] == dict(primary=7, ablation=6)
    assert (p.UNKNOWN_POSITIONS_MAX, p.DOCKER_POSITIONS_MAX) == (24, 4) and 'more than 24' in lock['endings']['unknown']
    assert p.BLOCK_WORST_SECONDS == c.BLOCK_WORST_SECONDS == c.PHASE2_CEILING_SECONDS + int(10.5 * 3600) == 13.5 * 3600
    assert c.CELL_WORK_SECONDS >= c.BLOCKS * 6 * 3600 + c.BLOCK_WORST_SECONDS


def test_a_leg_that_could_pass_haikus_ceiling_does_not_start(tmp_path):
    books = ledgers(tmp_path, dict(haiku=[('old', 40., 40., 1, 1), ('lost', None, 5.5, None, 1)]))
    assert runner.haiku_room(dict(budget_usd=54.5), books['haiku']) == 45.5
    with pytest.raises(RuntimeError, match='ceiling'):
        runner.haiku_room(dict(budget_usd=54.6), books['haiku'])


def test_the_runner_is_the_pilots_with_this_versions_pieces():
    assert pilot_runner.verify_package is runner.verify_package and pilot_runner.complete is runner.complete
    assert pilot_runner.validate_approval is runner.validate_approval
    assert pilot_runner.PACKAGES[-8:] == ('haiku_cache_v1_20261110', 'rsi_ladder_v1_phase2_20261110',
                                          'luna_unsent_retry_v1_20261110', 'ledger_release_v1_20261110',
                                          'luna_resend_v1_20261111', 'haiku_cap_closed_v1_20261111',
                                          'original_curriculum_output_v1_20261111', c.HERE.name)
    assert pilot_runtime.create_clients is runner.create_clients and campaign.run is runner.run
    assert campaign.original_part is phases.original_part


def test_an_approval_names_the_cell_and_its_limits_and_finds_clean_ledgers():
    auth = dict(approved_by_user=True, run_family='rsi-ladder', cell_id='low-sched', user_approval_text='x',
                cell_limits=dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS))
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    for bad in (dict(auth, cell_id='high-sched'), dict(auth, approved_by_user=False), dict(auth, user_approval_text=''),
                dict(auth, cell_limits=dict(auth['cell_limits'], budget_usd=99.)), dict(auth, run_family='x')):
        with pytest.raises(RuntimeError, match='No approval'):
            runner.validate_approval(bad, clean)
    with pytest.raises(RuntimeError, match='already used'):
        runner.validate_approval(auth, dict(clean, luna=dict(own_calls=1, unresolved=[])))
    with pytest.raises(RuntimeError, match='open request'):
        runner.validate_approval(auth, dict(clean, haiku=dict(own_calls=0, unresolved=[dict(id='r1')])))


def test_the_clients_of_a_leg_cache_haiku_wait_for_a_refused_connection_and_resend_a_request_without_a_result(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from opus_git_stagger_v1_20261103 import verifier_cap
    from opus_hard_screen_v7_20261104.cpa_refusal import RefusalAwareHTTP

    class Haiku(verifier_cap.Client):
        def __init__(self):
            pass

    class Luna:
        http, deadline = RefusalAwareHTTP(None, object()), 9.
        guard = clock = sleep = staticmethod(lambda *a: 0.)
    luna, haiku = Luna(), Haiku()
    monkeypatch.setattr(runner, 'PILOT_CLIENTS', lambda output, **kw: (luna, haiku, 'combined'))
    assert runner.create_clients(tmp_path / 'transport', effort='low') == (luna, haiku, 'combined')
    assert type(haiku).prompt_cache and type(haiku).cap_closed and type(luna.http).unsent_retry
    assert type(haiku).curriculum_output == 65536
    assert luna.http.patience['log'] == str(tmp_path / 'transport' / 'LUNA_UNSENT_RETRIES.jsonl')
    assert type(luna).resends and type(luna.http).watches_streams
    assert luna.resend_log == str(tmp_path / 'transport' / 'LUNA_RESENDS.jsonl')


def test_a_fix_after_the_lock_is_recorded_from_its_leg_on_and_leaves_the_lock_alone():
    from . import fixes
    assert fixes.of('low-sched', 1) == [] and [f['package'] for f in fixes.of('low-sched', 2)] == [fixes.UNSENT_RETRY]
    assert [f['package'] for f in fixes.of('low-sched', 3)] == [fixes.UNSENT_RETRY, c.HERE.name]
    assert [f['package'] for f in fixes.of('low-sched', 4)] == [fixes.UNSENT_RETRY, c.HERE.name, fixes.RESEND,
                                                                c.HERE.name, c.HERE.name]
    assert fixes.of('low-sched', 5)[-1]['package'] == fixes.CAP_CLOSED and len(fixes.of('low-sched', 5)) == 6
    assert fixes.of('low-sched', 6)[-1]['package'] == fixes.CURRICULUM_OUTPUT and len(fixes.of('low-sched', 6)) == 7
    assert [bool(f.get('changes_the_lock')) for f in fixes.of('another-cell', 1)] == [False, True, True, True, False,
                                                                                      False, True]
    assert c.lock()['original_defaults']['from_block'] == 9 and 'both times' in c.lock()['original_defaults']['rule']
    assert 'pairs' in c.lock()['stopping'] and c.PAIRS_STOP == dict(on_finish=8, live=8, ablation=6)
    assert 'sent again' in c.lock()['resent_requests'] and 'both ways' in c.lock()['resent_requests']
    # what the widened guards left alone
    assert (c.BLOCKS, c.PAIRS_MIN, c.ALPHA, c.CELL_LIMITS['budget_usd'], c.CELL_WORK_SECONDS) == (
        8, dict(primary=7, ablation=6), .05, 50., 80 * 3600)


def test_a_container_that_fills_its_own_limit_in_a_healthy_vm_does_not_stop_the_leg():
    from opus_live_round_v1_20261109 import pressure
    assert pressure.PREFIX == runner.CONTAINERS == 'rsi-' + p.RUN_ID + '-'
    limit = 2048 * 1024**2

    def sample(n, kills=0, counted=0, name=runner.CONTAINERS + 'target-0123456789ab', peak=limit):
        return dict(monotonic=5. * n,
                    host=dict(valid=True, pressure_level=1, page_size=16384, pages=dict(Swapins=0, Swapouts=0)),
                    guest=dict(valid=True, meminfo_kB=dict(MemAvailable=6 * 1024**2), vmstat=dict(oom_kill=kills),
                               memory_psi=dict(full=dict(avg10=0.)),
                               containers=[{'id': 'x', 'name': name, 'memory.max': limit, 'memory.peak': peak,
                                            'memory.events': dict(oom=counted, oom_kill=counted)}]))

    def after(**killed):
        policy = pressure.Policy()
        assert policy.update(sample(1, peak=limit // 2))['mode'] == 'ok'
        frame = sample(2, **killed)
        return policy.update(frame), frame['task_cgroup_oom']

    state, seen = after(kills=1, counted=1)
    assert state['mode'] == 'ok' and seen == dict(local_only=True, container_ids=['x'], guest_kill_delta=1,
                                                  cgroup_kill_delta=1)
    # what still stops the leg: a kill no container counter explains; the same kill in a container of another run, or
    # in one that was not at its limit
    assert after(kills=1)[0]['reason'] == 'new_guest_OOM'
    for other in (dict(name='rsi-another-run-target-0123456789ab'), dict(peak=limit // 2)):
        assert after(kills=1, counted=1, **other)[0]['reason'] == 'new_guest_OOM,new_container_OOM'


# ---- whole blocks ----------------------------------------------------------------------------------------------------

def group_part(states=None, exams=True):
    part = dict(group='g', attempts=states or {f'a{k}': 'completed' for k in range(1, 9)})
    return dict(part, exams=dict(positions={})) if exams else part


def record(**changes):
    parts = dict(none=dict(positions={'e1': 'completed'}),
                 original=dict(phase1={}, exams_phase1={}, phase2={}, exams_phase2={}),
                 on_finish=group_part(), live=group_part(), round=group_part())
    parts.update(changes)
    return dict(parts={k: v for k, v in parts.items() if v is not None})


def test_a_block_gives_a_comparison_a_pair_when_both_of_its_parts_are_clean():
    known = {f'a{k}': 'completed' for k in range(1, 8)}
    lost = group_part(dict(known, a8='interrupted_unknown'))
    cut = dict(phase1={}, exams_phase1={}, phase2=dict(status='interrupted'))
    assert c.pairs_of(record(), {}) == ['on_finish', 'live', 'ablation']
    assert c.pairs_of(record(round=lost), {}) == ['on_finish', 'live']            # the primary does not use round
    assert c.pairs_of(record(live=lost), {}) == ['on_finish', 'ablation']
    assert c.pairs_of(record(original=cut), {}) == ['ablation']
    assert c.pairs_of(record(on_finish=lost), {}) == ['live']
    assert c.pairs_of(record(), dict(on_finish=dict(writer=dict(state='unknown')))) == ['live']
    full = lambda n, first=9: list(range(first, first + n))                       # noqa: E731
    assert c.enough(dict(on_finish=full(8), live=full(8), ablation=full(6, 1)))
    assert not c.enough(dict(on_finish=full(8), live=full(7), ablation=full(8)))
    assert not c.enough(dict(on_finish=full(8), live=full(8), ablation=full(5))) and not c.enough({})
    # a primary comparison's pairs count from the first block run with the original's Curriculum at its own limit
    assert not c.enough(dict(on_finish=full(8, 5), live=full(8, 5), ablation=full(6)))
    assert c.counted('live', [5, 7, 9, 10]) == [9, 10] and c.counted('ablation', [2, 5, 9]) == [2, 5, 9]


def test_a_block_is_whole_only_when_every_part_is_clean():
    assert c.whole(record(), {})
    assert c.whole(record(), dict(live=dict(writer=dict(state='no_note'))))
    known = {f'a{k}': 'completed' for k in range(1, 8)}
    assert c.whole(record(live=group_part(dict(known, a8='interrupted_known'))), {})
    for name in ('interrupted_unknown', 'interrupted_docker', 'grade_failed'):
        assert not c.whole(record(live=group_part(dict(known, a8=name))), {})
    assert not c.whole(record(live=group_part(known)), {})                        # seven attempts
    assert not c.whole(record(), dict(round=dict(writer=dict(state='unknown'))))
    assert not c.whole(record(original=dict(phase1={}, exams_phase1={}, phase2=dict(status='interrupted'))), {})
    assert not c.whole(record(original=dict(phase1=dict(status='interrupted'))), {})
    assert not c.whole(record(round=None), {}) and not c.whole(record(on_finish=group_part(exams=False)), {})


# ---- the judgments ---------------------------------------------------------------------------------------------------

def side(seconds, tokens, exams=4, unscored=0, successes=None):
    out = dict(seconds=seconds, tokens=tokens, tokens_upper=tokens, exam_successes=exams, exam_unscored=unscored)
    if successes is None:                       # the original: Phase 2 is a third of its time and half of its tokens
        return dict(out, phase2_seconds=seconds / 3, phase2_tokens=tokens / 2, phase2_tokens_upper=tokens / 2)
    return dict(out, successes=successes)


def blocks(n=8, **changes):
    out = []
    for i in range(1, n + 1):
        row = dict(block=i, original=side(6000 + 100 * i, 12e6 + 1e5 * i, exams=3),
                   on_finish=side(1500 + 10 * i, 5e6, successes=6), live=side(1200 + 10 * i, 4e6, successes=7),
                   round=side(2200 + 10 * i, 5.5e6, successes=4))
        for name, change in changes.items():
            row[name] = change(i, row[name]) if callable(change) else change
        out.append({k: v for k, v in row.items() if v is not None})
    return out


def test_eight_blocks_that_all_agree_pass_every_judgment():
    out = c.judge(blocks())
    for version in ('on_finish', 'live'):
        v = out['primary'][version]
        assert v['pairs'] == 8 and v['reading'] == 'faster_and_cheaper' and v['same_exams']['holds']
        assert v['time']['p'] == v['tokens']['p'] == 1 / 256 and v['time']['passed'] and v['tokens']['passed']
        assert v['same_exams'] == dict(ours=32, original_with_unscored=24, holds=True, original=24)
    levels = sorted(out['primary'][v][k]['holm_level'] for v in ('on_finish', 'live') for k in ('time', 'tokens'))
    assert levels == [.05 / 4, .05 / 3, .05 / 2, .05]
    assert out['primary']['live']['time']['pooled_ratio_ours_over_other'] < .25
    # against Phase 2 alone (a third of the original's time, half of its tokens): still shorter and cheaper here
    alone = out['phase2_alone']
    assert alone['live']['time']['passed'] and alone['on_finish']['tokens']['passed']
    assert alone['on_finish']['time']['pooled_ratio_ours_over_other'] == pytest.approx(
        3 * out['primary']['on_finish']['time']['pooled_ratio_ours_over_other'])
    a = out['ablation']
    assert a['pairs'] == 8 and a['reading'] == 'faster_and_more_successes' and a['successes']['p'] == 1 / 256
    assert a['successes']['on_finish'] == 48 and a['successes']['round'] == 32 and 'passed' not in a['tokens_reported']


def test_too_few_pairs_fewer_exam_successes_and_a_test_that_does_not_pass():
    six = c.judge(blocks(6))
    assert six['primary']['live']['reading'] == 'incomplete' and six['primary']['live']['time']['verdict'] == 'incomplete'
    assert six['ablation']['reading'] == 'faster_and_more_successes'              # six pairs are enough for two tests
    assert c.judge(blocks(5))['ablation']['reading'] == 'incomplete'
    # a part that does not count in a block leaves that block out of its pairs only
    one = c.judge(blocks(8, live=lambda i, v: None if i == 3 else v))
    assert one['primary']['live']['blocks'] == [1, 2, 4, 5, 6, 7, 8] and one['primary']['on_finish']['pairs'] == 8
    assert one['primary']['live']['reading'] == 'faster_and_cheaper'              # seven pairs, all agreeing: 1/128
    two = c.judge(blocks(8, live=lambda i, v: None if i in (3, 4) else v))
    assert two['primary']['live']['reading'] == two['primary']['on_finish']['reading'] == 'incomplete'
    # the original's exams better than ours: not the same ability
    worse = c.judge(blocks(8, on_finish=lambda i, v: dict(v, exam_successes=2)))
    assert worse['primary']['on_finish']['reading'] == 'fewer_exam_successes'
    assert worse['primary']['live']['reading'] == 'faster_and_cheaper'
    # an unscored exam of the original counts as a success, one of ours as a failure
    unscored = c.judge(blocks(8, original=lambda i, v: dict(v, exam_successes=3, exam_unscored=1),
                              live=lambda i, v: dict(v, exam_successes=3, exam_unscored=1)))
    assert unscored['primary']['live']['same_exams'] == dict(ours=24, original_with_unscored=32, holds=False, original=24)
    # live's tokens above the original's in half the blocks: time passes, tokens do not, the other version is untouched
    mixed = c.judge(blocks(8, live=lambda i, v: dict(v, tokens=30e6 if i % 2 else 4e6)))
    assert mixed['primary']['live']['reading'] == 'faster_only' and not mixed['primary']['live']['tokens']['passed']
    assert mixed['primary']['on_finish']['reading'] == 'faster_and_cheaper'
    # Phase 2 alone shorter than our practice in every block: the secondary family says so, the primary is untouched
    short = c.judge(blocks(8, original=lambda i, v: dict(v, phase2_seconds=600)))
    assert short['phase2_alone']['live']['time']['p'] == 1. and not short['phase2_alone']['live']['time']['passed']
    assert short['primary']['live']['reading'] == 'faster_and_cheaper'
    # the same successes in both groups: only the time is shown
    tied = c.judge(blocks(8, round=lambda i, v: dict(v, successes=6)))
    assert tied['ablation']['reading'] == 'faster_only' and tied['ablation']['successes']['p'] == 1.


def test_a_token_test_passes_only_if_it_passes_with_resent_requests_counted_both_ways():
    from .analyze import final, upper
    same = blocks()
    said = final(c.judge(same), c.judge(upper(same)))
    assert said['primary']['live'] == dict(reading='faster_and_cheaper', time_passed=True, tokens_passed=True,
                                           tokens_passed_at_input_bound=True, tokens_passed_at_upper_bound=True)
    # live's resent requests at their upper bound would lift its tokens above the original's: only the time stands
    heavy = blocks(8, live=lambda i, v: dict(v, tokens_upper=30e6))
    assert upper(heavy)[0]['live']['tokens'] == 30e6 and heavy[0]['live']['tokens'] == 4e6
    said = final(c.judge(heavy), c.judge(upper(heavy)))
    assert said['primary']['live']['reading'] == 'faster_only' and said['primary']['live']['tokens_passed_at_input_bound']
    assert not said['primary']['live']['tokens_passed_at_upper_bound'] and not said['phase2_alone']['live']['tokens_passed']
    assert said['primary']['on_finish']['reading'] == 'faster_and_cheaper' and said['ablation']['reading'] == 'faster_and_more_successes'
    # the original's upper bound only makes it dearer: nothing changes for us
    dear = blocks(8, original=lambda i, v: dict(v, tokens_upper=v['tokens'] * 2, phase2_tokens_upper=v['tokens']))
    assert final(c.judge(dear), c.judge(upper(dear)))['primary']['live']['reading'] == 'faster_and_cheaper'
    few = blocks(6)
    assert final(c.judge(few), c.judge(upper(few)))['primary']['live']['reading'] == 'incomplete'


def test_a_test_passes_only_if_it_also_passes_over_the_blocks_run_with_the_originals_own_limit():
    from .analyze import final, upper

    def said(rows):
        kept = [b for b in rows if b['block'] >= c.DEFAULTS_FROM]
        return final(c.judge(rows), c.judge(upper(rows)), c.judge(kept), c.judge(upper(kept)))
    live = said(blocks(16))['primary']['live']
    assert live['reading'] == 'faster_and_cheaper' and live['from_block_9_on'] == dict(
        pairs=8, reading='faster_and_cheaper', time_passed=True, tokens_passed=True)
    # ten blocks pass over all of them, but only two are from block 9 on
    short = said(blocks(10))['primary']['live']
    assert c.judge(blocks(10))['primary']['live']['reading'] == 'faster_and_cheaper'
    assert short['reading'] == 'incomplete' and short['from_block_9_on']['pairs'] == 2
    # from block 9 on live's tokens are no longer below the original's: sixteen blocks still pass, the later eight do not
    dear = blocks(16, live=lambda i, v: dict(v, tokens=20e6, tokens_upper=20e6) if i >= 9 and i % 2 else v)
    both = said(dear)
    assert c.judge(dear)['primary']['live']['tokens']['passed'] and both['primary']['live']['tokens_passed_at_input_bound']
    assert both['primary']['live']['reading'] == 'faster_only' and not both['primary']['live']['from_block_9_on']['tokens_passed']
    assert both['primary']['on_finish']['reading'] == 'faster_and_cheaper'
    assert not both['phase2_alone']['live']['tokens_passed'] and both['phase2_alone']['live']['time_passed']


# ---- what earlier legs left ------------------------------------------------------------------------------------------

def leg_dir(tmp_path, name, blocks_, *, seconds=3600., ended=True, groups=None):
    root = tmp_path / name
    for number, rec in blocks_.items():
        folder = root / 'blocks' / f'b{number:02d}'
        folder.mkdir(parents=True)
        (folder / 'START.json').write_text('{}')
        if rec is not None:
            (folder / 'BLOCK.json').write_text(json.dumps(rec))
    for group, value in (groups or {}).items():
        (root / 'groups' / group).mkdir(parents=True)
        (root / 'groups' / group / 'GROUP.json').write_text(json.dumps(value))
    root.mkdir(parents=True, exist_ok=True)
    if ended:
        (root / 'TERMINAL.json').write_text('{}')
        (root / 'CLEANUP.json').write_text(json.dumps(dict(elapsed_seconds=seconds)))
    return root


def ledgers(tmp_path, rows):
    out = {}
    for provider in ('luna', 'haiku'):
        path = tmp_path / (provider + '.sqlite3')
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE calls (run_id, estimated_usd, reserved_usd, actual_tokens, reserved_tokens)')
            db.executemany('INSERT INTO calls VALUES (?,?,?,?,?)', rows.get(provider, []))
        out[provider] = path
    return out


def test_a_later_leg_starts_after_the_last_started_block_with_what_is_left(tmp_path):
    cut = record(original=dict(phase1={}, exams_phase1={}, phase2=dict(status='interrupted')))
    one = leg_dir(tmp_path, 'leg1', {1: record(), 2: cut, 3: None}, seconds=40000.)
    two = leg_dir(tmp_path, 'leg2', {4: record()}, seconds=20000., groups=dict(g=dict(writer=dict(state='unknown'))))
    books = ledgers(tmp_path, dict(
        luna=[('leg1', 2.5, 9., 1000, 5000), ('leg1', None, 4., None, 7000), ('leg2', 1., 1., 10, 10), ('other', 50., 50., 1, 1)],
        haiku=[('leg1', .5, .5, 100, 100)]))
    state = cell.before(3, roots={1: one, 2: two}, ledgers=books)
    assert state['started'] == [1, 2, 3, 4] and state['whole'] == [1] and state['next_block'] == 5
    # block 2 lost its original part, block 4 a writer request of group g (every group of these records is g)
    assert state['pairs'] == dict(on_finish=[1], live=[1], ablation=[1, 2])
    assert state['used'] == dict(budget_usd=8., max_requests=4, max_tokens=8110, work_seconds=60000.)
    assert state['limits'] == dict(budget_usd=c.CELL_LIMITS['budget_usd'] - 8., max_requests=c.CELL_LIMITS['max_requests'] - 4,
                                   max_tokens=c.CELL_LIMITS['max_tokens'] - 8110)
    assert state['work_seconds'] == c.CELL_WORK_SECONDS - 60000 and cell.check(state) is state
    assert [x['blocks'] for x in state['earlier']] == [[1, 2, 3], [4]]
    first = cell.before(1, roots={}, ledgers=books)
    assert (first['whole'], first['next_block'], first['limits'], first['work_seconds']) == (
        [], 1, c.CELL_LIMITS, c.CELL_WORK_SECONDS) and first['pairs'] == dict(on_finish=[], live=[], ablation=[])


def test_a_leg_does_not_start_before_the_earlier_ones_ended_or_when_nothing_is_left(tmp_path):
    books = ledgers(tmp_path, {})
    running = leg_dir(tmp_path, 'leg1', {1: None}, ended=False)
    with pytest.raises(RuntimeError, match='has not ended'):
        cell.before(2, roots={1: running}, ledgers=books)
    (running / 'ABANDONED.json').write_text(json.dumps(dict(elapsed_seconds=500., reason='power loss')))
    state = cell.before(2, roots={1: running}, ledgers=books)
    assert state['used']['work_seconds'] == 500. and state['whole'] == [] and state['next_block'] == 2
    with pytest.raises(RuntimeError, match='never started'):
        cell.before(2, roots={1: tmp_path / 'missing'}, ledgers=books)
    twice = leg_dir(tmp_path, 'leg2', {1: record()})
    with pytest.raises(RuntimeError, match='two legs'):
        cell.before(3, roots={1: running, 2: twice}, ledgers=books)
    base = cell.before(1, roots={}, ledgers=books)
    eight = list(range(c.DEFAULTS_FROM, c.DEFAULTS_FROM + 8))
    for change, reason in ((dict(pairs=dict(on_finish=eight, live=eight, ablation=eight)), 'already has'),
                           (dict(next_block=c.BLOCKS_MAX + 1), 'every block'),
                           (dict(work_seconds=c.BLOCK_WORST_SECONDS), 'clock'),
                           (dict(limits=dict(base['limits'], max_requests=0)), 'used up')):
        with pytest.raises(RuntimeError, match=reason):
            cell.check(dict(base, **change))


# ---- a leg -----------------------------------------------------------------------------------------------------------

def fresh(**changes):
    return dict(dict(leg=1, earlier=[], started=[], whole=[], pairs={}, next_block=1), **changes)


def test_a_leg_runs_blocks_until_the_comparisons_have_their_pairs(tmp_path, monkeypatch):
    monkeypatch.setattr(c, 'PARTS', ('none', 'original'))
    monkeypatch.setattr(c, 'COMPARISONS', dict(only=('original', 'none')))        # a pair needs a clean original part
    monkeypatch.setattr(c, 'PAIRS_STOP', dict(only=2))
    monkeypatch.setattr(c, 'BLOCKS_MAX', 4)
    monkeypatch.setattr(c, 'DEFAULTS_FROM', 1)
    script = Breaking({('memory', 'phase2-practice'): CPAError('unknown', 'request-lost')}, PRACTICE)
    ctx, w, settled = context(tmp_path, script)
    result = campaign.run(ctx, [1, 2], c.PARTS, before=fresh())
    assert [b['block'] for b in result['blocks']] == [1, 2, 3] and result['whole_blocks'] == [2, 3]
    assert result['pairs'] == dict(only=[2, 3])
    assert result['not_started'] == [] and result['next_block'] == 4 and runner.complete(result)
    root = ctx.runtime.root
    first = read(root / 'blocks/b01/BLOCK.json')['parts']['original']
    assert first['phase2']['status'] == 'interrupted' and 'exams_phase2' not in first
    assert read(root / 'blocks/b02/BLOCK.json')['order'] == ['none', 'original']
    assert read(root / 'blocks/b01/START.json')['seed'] == p.block_seed(1) != read(root / 'blocks/b02/START.json')['seed']
    leg = read(root / 'LEG.json')
    assert leg['cell_id'] == 'low-sched' and leg['before']['next_block'] == 1 and leg['pairs_needed'] == dict(only=2)
    assert leg['fixes'] == []                                  # leg 1 of this cell ran before the fix
    progress = [e['pairs']['only'] for e in lines(root / 'SCHEDULE.jsonl') if e['kind'] == 'cell_progress']
    assert progress == [[], [2], [2, 3]] and not (root / 'blocks/b04').exists()
    assert w.factory.held == 0 and not w.factory.active


def test_a_leg_stops_at_the_blocks_it_may_start_at_the_clock_and_at_a_pause(tmp_path, monkeypatch):
    monkeypatch.setattr(c, 'PARTS', ('none',))
    monkeypatch.setattr(c, 'COMPARISONS', dict(only=('none', 'none')))
    monkeypatch.setattr(c, 'PAIRS_STOP', dict(only=2))
    monkeypatch.setattr(c, 'BLOCKS_MAX', 5)
    monkeypatch.setattr(c, 'DEFAULTS_FROM', 1)
    ctx, w, settled = context(tmp_path / 'later', Once())
    result = campaign.run(ctx, [1], c.PARTS, before=fresh(leg=2, whole=[2], pairs=dict(only=[2]), started=[1, 2, 3],
                                                          next_block=4))
    assert [b['block'] for b in result['blocks']] == [4] and result['pairs'] == dict(only=[2, 4])
    ctx, w, settled = context(tmp_path / 'clock', Once())
    result = campaign.run(ctx, [1], c.PARTS, before=fresh(), fits=lambda block: block == 1)
    assert [b['block'] for b in result['blocks']] == [1] and result['not_started'] == [2]
    assert result['pairs'] == dict(only=[1]) and not runner.complete(result)
    ctx, w, settled = context(tmp_path / 'pause', Once())
    (ctx.runtime.root).mkdir(parents=True, exist_ok=True)
    (ctx.runtime.root / 'PAUSE').write_text('')
    result = campaign.run(ctx, [1], c.PARTS, before=fresh())
    assert result['blocks'] == [] and result['next_block'] == 1
    assert [e['kind'] for e in lines(ctx.runtime.root / 'SCHEDULE.jsonl')] == ['leg_paused']
    monkeypatch.setattr(c, 'BLOCKS_MAX', 1)
    ctx, w, settled = context(tmp_path / 'max', Once())
    monkeypatch.setattr(c, 'COMPARISONS', dict(only=('none', 'round')))           # a part these blocks do not run
    result = campaign.run(ctx, [1], ('none',), before=fresh())
    assert [b['block'] for b in result['blocks']] == [1] and result['pairs'] == dict(only=[]) and result['next_block'] == 2


# ---- the public record and the analysis ------------------------------------------------------------------------------

def book(tmp_path, rows):
    """Two ledgers in the real layout: rows are (provider, lane, state, tokens, usd, reserved_usd) and, for a
    released row, its audit."""
    out = {}
    for provider in ('luna', 'haiku'):
        path = tmp_path / (provider + '-book.sqlite3')
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE calls (id, run_id, operation, state, actual_tokens, estimated_usd, reserved_usd, receipt)')
            db.execute('CREATE TABLE capacity_releases(request_id TEXT PRIMARY KEY, audit_json TEXT NOT NULL)')
            for i, (who, lane, state, tokens, usd, reserved, *audit) in enumerate(rows):
                if who == provider:
                    db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?)', (
                        f'{provider}-{i}', 'ladder', 'generation', state, tokens, usd, reserved,
                        json.dumps(dict(lane=lane, input_bound=400,
                                        usage=dict(input_tokens=10, cache_read_input_tokens=90)))))
                    if audit:
                        db.execute('INSERT INTO capacity_releases VALUES (?,?)', (f'{provider}-{i}', json.dumps(audit[0])))
        out[provider] = path
    return out


def test_the_review_is_locked_before_the_scores_and_the_analysis_judges_from_it(tmp_path, monkeypatch):
    from . import analyze, review
    monkeypatch.setattr(c, 'PAIRS_STOP', dict(on_finish=1, live=1, ablation=1))
    monkeypatch.setattr(c, 'DEFAULTS_FROM', 1)
    ctx, w, settled = context(tmp_path, Once())
    monkeypatch.setattr(p, 'EXAMS', ctx.exams)                 # the offline context runs two exams per set
    campaign.run(ctx, [1], c.PARTS, before=fresh())
    root = ctx.runtime.root
    roots = {1: root}
    with pytest.raises(RuntimeError, match='every leg has ended'):
        review.lock('too early', tmp_path / 'result', roots)
    (root / 'TERMINAL.json').write_text('{}')
    (root / 'CLEANUP.json').write_text(json.dumps(dict(elapsed_seconds=12., vm_stopped=True)))
    locked = review.lock('offline', tmp_path / 'result', roots)
    assert locked['scores_read'] is False and locked['summary']['whole'] == [1]
    assert locked['summary']['pairs'] == dict(on_finish=[1], live=[1], ablation=[1]) and locked['summary']['cell_has_its_pairs']
    assert locked['blocks'][0]['clean'] == {name: True for name in c.PARTS} and locked['blocks'][0]['leg'] == 1
    assert len(locked['rows']) == 2 * 6 + 3 * 8 and all(r['block'] == 1 and r['graded'] for r in locked['rows'])
    assert {(x['phase'], x['ended']) for x in locked['phases']} == {('phase1', 'result'), ('phase2', 'result')}
    assert all(len(g['attempt_seconds']) == 8 for g in locked['groups']) and 'reward' not in json.dumps(locked)
    with pytest.raises(FileExistsError):
        review.lock('again', tmp_path / 'result', roots)

    rows = [('luna', 'b01-phase1', 'known', 1000, .1, .2), ('haiku', 'b01-phase1', 'known', 500, .05, .1),
            ('luna', 'b01-phase2', 'known', 3000, .3, .4), ('luna', 'b01-of-a1', 'known', 200, .02, .03),
            ('haiku', 'b01-of-a2', 'known', 100, .01, .02), ('luna', 'writer-b01-of', 'known', 50, .005, .01),
            ('luna', 'b01-lv-a3', 'unknown_released', None, None, .5, dict(outcome='unknown')),
            ('luna', 'b01-rd-a1', 'known', 700, .07, .1), ('luna', 'b01-none-e1', 'known', 9, .001, .002),
            # without a result and sent again: a known failure, at its input bound (and plus the output cap)
            ('luna', 'b01-rd-a2', 'unknown_released', None, None, .3, dict(kind='broke', resent=True)),
            # without a result after the last resend: the request stayed unknown
            ('luna', 'b01-lv-a4', 'unknown_released', None, None, .3, dict(kind='cut_at_deadline', resent=False))]
    out = analyze.analyze(tmp_path / 'result', data=tmp_path, ledgers=book(tmp_path, rows))
    block = out['blocks'][0]
    assert block['original']['tokens'] == 4500 and block['original']['phase1_tokens'] == 1500
    assert block['original']['phase2_tokens'] == 3000
    assert block['original']['seconds'] == pytest.approx(block['original']['phase1_seconds'] + block['original']['phase2_seconds'])
    assert block['original']['exam_successes'] == 2 and block['original']['exam_unscored'] == 0
    assert block['round']['tokens'] == 700 + 400 and block['round']['resent'] == 1 and block['round']['refilled_seconds'] > 0
    assert block['round']['tokens_upper'] == 700 + 400 + 128000 and block['on_finish']['tokens_upper'] == 350
    assert block['original']['tokens_upper'] == 4500 and block['original']['phase2_tokens_upper'] == 3000
    assert out['final']['primary']['on_finish']['reading'] == 'incomplete' and 'judgments_upper_bound' in out
    assert block['round']['successes'] == 8 and block['round']['note'] and block['round']['exam_successes'] == 2
    assert block['on_finish']['tokens'] == 350 and block['on_finish']['writer_tokens'] == 50 and block['on_finish']['resent'] == 0
    assert block['on_finish']['successes'] == 8 and block['on_finish']['note'] and block['on_finish']['exam_successes'] == 2
    assert 'live' not in block and block['left_out'] == dict(live='an unknown request')
    judged = out['judgments']
    assert judged['primary']['on_finish']['pairs'] == 1 and judged['primary']['live']['pairs'] == 0
    assert judged['primary']['on_finish']['reading'] == 'incomplete' and judged['ablation']['reading'] == 'incomplete'
    d = out['descriptive']
    assert d['p'] == 1. and d['exams']['none'] == dict(blocks=1, successes=2, unscored=0, exams=2,
                                                       median_active_seconds=d['exams']['none']['median_active_seconds'])
    assert d['practice']['original']['phase2_at_ceiling'] == 0 and d['practice']['round']['resent_after_upstream_error'] == 1
    assert d['practice']['round']['with_note'] == (
        f"{block['round']['successes_with_note']}/{block['round']['got_note']}") and block['round']['got_note']
    assert d['ledger']['ladder haiku']['cache_read_share'] == .9 and d['ledger']['ladder luna']['unknown'] == 2
    assert d['ledger']['ladder luna']['resent_after_upstream_error'] == 1
    assert d['second_grading']['agree'] == d['second_grading']['graded'] == len(locked['rows'])
    assert d['refilling']['blocks'] == 1 and d['unknown_requests_without_a_lane'] == []
    assert out['readings']['ablation'] == c.READINGS['ablation']['incomplete']
    assert d['luna_requests_without_a_result'] == {}
    legs = [dict(requests_without_result=[dict(kind='upstream_error_before_output', resent=True),
                                          dict(kind='upstream_error_before_output', resent=True),
                                          dict(kind='cut_at_deadline', resent=True), dict(kind='cut_at_deadline', resent=False)]),
            dict(requests_without_result=[dict(kind='broke', resent=True)]), dict()]
    assert analyze.without_result(legs) == {'upstream_error_before_output resent': 2, 'cut_at_deadline resent': 1,
                                            'cut_at_deadline not resent': 1, 'broke resent': 1}
    assert analyze.output_cap() == 128000
    with pytest.raises(FileExistsError):
        analyze.analyze(tmp_path / 'result', data=tmp_path, ledgers=book(tmp_path / 'result', rows))


def test_the_layout_with_a_free_slot_refilled_at_once():
    from .analyze import refilled
    assert refilled([100, 100, 100, 100], 4, 40) == 220                       # four at once, started 40 s apart
    assert refilled([100] * 8, 4, 40) == 380                                   # a slot is free at 100; starts stay 40 s apart
    assert refilled([300, 10, 10, 10, 10, 10, 10, 10], 4, 40) == 300           # one long attempt does not hold the rest

"""Offline checks of the measurement run. Run this file alone: it loads the pilot's protocol for this run's cell.

Scripted models, directory guests, no network, no Docker, no ledger.
"""
import json

import pytest

from . import protocol as c, runner, phases
from rsi_ladder_v1_20261109 import campaign, protocol as p, runner as pilot_runner, runtime as pilot_runtime
from rsi_ladder_v1_20261109.test_ladder import Once, context, lines, read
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


def test_the_cell_is_block_two_of_the_pilots_cell_with_the_original_part_only():
    assert (p.RUN_ID, p.CELL.task, p.CELL.effort, p.CELL.parts) == (
        'rsi-ladder-low-sched4', 'llm-inference-batching-scheduler', 'low', ('original',))
    assert p.PILOT and p.order(c.BLOCK, p.CELL.parts) == ('original',) and c.BLOCK == 2
    assert p.block_seed(2) != p.block_seed(1) and c.record()['block_seed'] == p.block_seed(2)
    assert [r['id'] for r in p.exam_rows(c.BLOCK, 'phase2', p.CELL.task)][0] == 'b02-phase2-e1'


def test_the_lock_the_limits_and_the_ceiling_are_this_runs():
    lock = runner.lock()
    assert read(c.HERE / 'LOCK.json') == json.loads(json.dumps(lock))
    assert lock['run_id'] == p.RUN_ID and lock['cell']['parts'] == ['original']
    assert lock['original']['phase2_ceiling_seconds'] == original.PHASE2_CEILING_SECONDS == 6 * 3600
    assert lock['limits'] == p.LIMITS == c.LIMITS and lock['work_seconds'] == p.WORK_SECONDS == c.WORK_SECONDS
    assert p.BLOCK_WORST_SECONDS == c.WORST_SECONDS < p.WORK_SECONDS - p.FINAL_MARGIN_SECONDS - 600
    first = read(p.HERE / 'LOCK.json')                        # the other rules are the pilot's, word for word
    for key in ('ours', 'endings', 'machine', 'seed', 'scores', 'judgments', 'pilot'):
        assert lock[key] == first[key]
    assert {k: v for k, v in lock['original'].items() if k != 'phase2_ceiling_seconds'} == {
        k: v for k, v in first['original'].items() if k != 'phase2_ceiling_seconds'}
    assert pilot_runner.verify_package is runner.verify_package
    assert pilot_runner.PACKAGES[-2:] == ('haiku_cache_v1_20261110', c.HERE.name)
    assert pilot_runtime.create_clients is runner.create_clients and campaign.original_part is phases.original_part


def test_the_block_runs_both_phases_and_their_exams(tmp_path):
    ctx, w, settled = context(tmp_path, Breaking(verdicts=PRACTICE))
    with pytest.raises(RuntimeError, match='one block'):
        campaign.run(ctx, [1, 2], p.CELL.parts)
    result = campaign.run(ctx, [1], p.CELL.parts)             # the runner asks for its one block; block 2 runs
    record = result['blocks'][0]
    part = record['parts']['original']
    assert record['block'] == 2 and record['order'] == ['original'] and result['not_started'] == []
    assert part['phase1']['status'] == 'budget_exhausted' and part['phase2']['transition_ready']
    assert part['phase2']['practice_projects'] >= 1 and part['phase2']['machine_ceiling_reached'] is False
    for phase in ('phase1', 'phase2'):
        assert set(part['exams_' + phase]['positions'].values()) == {'completed'}
        assert read(ctx.runtime.root / f'positions/b02-{phase}-e1/START.json')['memory_manifest']
    kinds = [e['kind'] for e in lines(ctx.runtime.root / 'SCHEDULE.jsonl')]
    assert kinds.count('phase_end') == 2 and kinds.count('exams_start') == 2 and 'phase_interrupted' not in kinds
    assert w.factory.held == 0 and not w.factory.active


def test_a_lost_request_in_phase_two_practice_ends_the_original_part_there_and_the_run_goes_on(tmp_path):
    script = Breaking({('memory', 'phase2-practice'): CPAError('unknown', 'request-lost')}, PRACTICE)
    ctx, w, settled = context(tmp_path, script)
    result = runner.PILOT_RUN(ctx, [2], ('original', 'on_finish'))
    parts = result['blocks'][0]['parts']
    part = parts['original']
    assert part['phase1']['status'] == 'budget_exhausted' and 'exams_phase1' in part
    assert part['phase2']['status'] == 'interrupted' and part['phase2']['unknown_request'] == 'request-lost'
    assert 'Practice stopped without semantic completion' in part['phase2']['detail'] and 'exams_phase2' not in part
    root = ctx.runtime.root
    cut = read(root / 'blocks/b02/original/phase2_INTERRUPTED.json')
    assert cut['unknown_request'] == 'request-lost' and 'CPAError' in cut['recorded_failures']
    assert ('b02-phase2', 'request-lost') in settled and not (root / 'positions/b02-phase2-e1').exists()
    assert len(parts['on_finish']['attempts']) == 8            # the block's other part still ran
    kinds = [e['kind'] for e in lines(root / 'SCHEDULE.jsonl')]
    assert kinds.count('phase_interrupted') == 1 and kinds[-1] == 'block_end'


def test_a_lost_request_in_phase_one_ends_the_original_part_before_its_exams(tmp_path):
    script = Breaking({('actor', 'phase1-practice'): CPAError('unknown', 'request-lost-1')})
    ctx, w, settled = context(tmp_path, script)
    result = runner.PILOT_RUN(ctx, [2], ('original',))
    part = result['blocks'][0]['parts']['original']
    assert part['phase1']['status'] == 'interrupted' and part['phase1']['unknown_request'] == 'request-lost-1'
    assert part['phase1']['error'] == 'PhaseNotFinished' and 'phase2' not in part and 'exams_phase1' not in part
    root = ctx.runtime.root
    assert read(root / 'blocks/b02/original/phase1_INTERRUPTED.json')['unknown_request'] == 'request-lost-1'
    assert ('b02-phase1', 'request-lost-1') in settled and not (root / 'positions').exists()


def test_any_other_failure_inside_a_phase_still_stops_the_run(tmp_path):
    script = Breaking({('memory', 'phase2-practice'): ValueError('not one of the locked endings')}, PRACTICE)
    ctx, w, settled = context(tmp_path, script)
    with pytest.raises(RuntimeError, match='Practice stopped without semantic completion'):
        runner.PILOT_RUN(ctx, [2], ('original',))
    assert not (ctx.runtime.root / 'blocks/b02/original/phase2_INTERRUPTED.json').exists()


def test_the_wrappers_are_removed_again(tmp_path):
    from explore import phase1_wave, unified_evolution
    before = (phase1_wave._author_wave, phase1_wave._execute_branch, unified_evolution._promote_learning)
    ctx, w, settled = context(tmp_path, Breaking(verdicts=PRACTICE))
    runner.PILOT_RUN(ctx, [2], ('original',))
    assert (phase1_wave._author_wave, phase1_wave._execute_branch, unified_evolution._promote_learning) == before

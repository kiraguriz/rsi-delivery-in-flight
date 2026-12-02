"""Offline: the B line's tasks and its new_only delivery. No request is sent."""
import json

import pytest

from rsiagent_return_v3.bootstrap import activate

activate()

from opus_live_round_v1_20261109.test_live_round import material  # noqa: E402
from rsiagent_return_v3.records import claim  # noqa: E402
from rsi_ours_v1_20261109 import protocol as ours  # noqa: E402
from rsi_ours_v1_20261109.board import Board  # noqa: E402
from rsi_bline_v1_20261114 import delivery, tasks  # noqa: E402


class Clock:
    def __init__(self, t=1000.):
        self.t = t

    def __call__(self):
        return self.t


def test_every_task_reads_with_its_own_limit_and_none_is_excluded():
    seen = {name: tasks.task(name)['agent_seconds'] for name in tasks.TASKS}
    assert seen == {'llm-inference-batching-scheduler': 1800, 'largest-eigenval': 900, 'tune-mjcf': 900,
                    'code-from-image': 1200, 'pytorch-model-cli': 900, 'sparql-university': 900,
                    'raman-fitting': 900, 'polyglot-c-py': 900, 'make-doom-for-mips': 900, 'path-tracing': 1800}
    assert not set(tasks.TASKS) & tasks.excluded()
    assert len(set(tasks.SHORT.values())) == len(tasks.SHORT)
    with pytest.raises(ValueError, match='Not a task'):
        tasks.task('fix-ocaml-gc')


def started(tmp_path, k, epoch, mode):
    row = dict(id=f'b01-nw-a{k}', group='b01-nw', arm='L', mode=mode)
    root = tmp_path / f'a{k}'
    claim(root / 'START.json', dict(epoch=epoch, row=row))
    return row, root


def test_new_only_hands_the_note_only_to_attempts_that_start_after_it(tmp_path):
    clock = Clock(1000.)
    board = Board('b01-nw', tmp_path / 'g', clock=clock)
    early_row, early_root = started(tmp_path, 1, 1000., 'new_only')
    early = delivery.ModeDelivery(early_row, early_root, board, 1000., early=False)
    assert early.inject('obs') == 'obs'
    clock.t = 1100.
    board.set(dict(material(group='b01-nw'), frozen_at=1090.))   # ready at 1100
    clock.t = 1110.
    assert early.inject('obs') == 'obs' and early.inject('obs') == 'obs'   # running before it: never gets it
    late_row, late_root = started(tmp_path, 5, 1120., 'new_only')
    late = delivery.ModeDelivery(late_row, late_root, board, 1120., early=False)
    clock.t = 1121.
    assert ours.DELIVERY_HEADER in late.inject('obs') and late.inject('obs') == 'obs'
    mode = ours.MODES['on_finish']
    assert delivery.audit(early_root, early_row, board, mode) == dict(note_delivered=False, early_items=[])
    assert delivery.audit(late_root, late_row, board, mode) == dict(note_delivered=True, early_items=[])


def test_on_finish_is_unchanged_and_new_only_rejects_a_note_given_mid_flight(tmp_path):
    clock = Clock(1000.)
    board = Board('b01-of', tmp_path / 'g', clock=clock)
    row, root = started(tmp_path, 1, 1000., 'on_finish')
    plain = delivery.ModeDelivery(row, root, board, 1000., early=False)
    assert plain.inject('obs') == 'obs'
    clock.t = 1100.
    board.set(dict(material(group='b01-of'), frozen_at=1090.))
    clock.t = 1110.
    assert ours.DELIVERY_HEADER in plain.inject('obs')        # on_finish: mid-flight, as before
    assert delivery.audit(root, row, board, ours.MODES['on_finish'])['note_delivered'] is True
    # the same record read as new_only breaks its rule
    as_new = dict(row, mode='new_only')
    with pytest.raises(RuntimeError, match='against the rule'):
        delivery.audit(root, as_new, board, ours.MODES['on_finish'])


def test_new_only_never_passes_early_items():
    with pytest.raises(ValueError, match='nothing on before'):
        delivery.ModeDelivery(dict(id='x', group='g', arm='L', mode='new_only'), '/tmp/none', None, 0., early=True)


def test_adopt_makes_nw_one_of_our_attempts_with_its_writer_and_no_exams():
    from rsi_ladder_v1_20261109 import campaign
    from rsi_ours_v1_20261109 import attempts as ours_attempts
    from rsi_bline_v1_20261114 import modes
    assert not ours.own('b01-nw-a3')                          # before: nw would run without the stop tool
    modes.adopt()
    modes.adopt()                                             # once
    assert ours.own('b01-nw-a3') and ours.own('b02-of-a8') and not ours.own('b01-none-e1')
    assert ours.WRITER.match('writer-b03-nw') and ours.WRITER.match('writer-b03-rd')
    assert ours.MODES['new_only'] == modes.NEW_ONLY and ours.MODES['on_finish'].refill == 'on_end'
    assert ours_attempts.Delivery is delivery.ModeDelivery and campaign.delivery is delivery
    assert campaign.run_block is modes.run_block and campaign.ours_part is modes.ours_part
    rows = ours.rows(1, 'new_only', 'tune-mjcf', 7)
    assert [r['id'] for r in rows][:2] == ['b01-nw-a1', 'b01-nw-a2'] and {r['mode'] for r in rows} == {'new_only'}
    assert {r['group'] for r in rows} == {'b01-nw'} and len(rows) == 8


def test_block_order_is_a_permutation_drawn_from_the_seed():
    from rsi_bline_v1_20261114 import modes
    seen = {modes.order(b, 11) for b in range(1, 13)}
    assert all(sorted(o) == sorted(modes.PARTS) for o in seen) and len(seen) > 2
    assert modes.order(3, 11) == modes.order(3, 11)


def test_the_pilot_protocol_runs_this_cell_not_its_stand_in(monkeypatch):
    from rsi_bline_v1_20261114 import bind
    c = bind()
    from rsi_ladder_v1_20261109 import protocol as pilot
    assert (c.CELL_ID, c.LEG, c.PARTS) == ('b1-low-eig', 1, ('round', 'on_finish', 'new_only'))
    assert pilot.CELL.task == 'largest-eigenval' and pilot.CELL.effort == 'low' and pilot.CELL.parts == c.PARTS
    assert pilot.RUN_ID == 'rsi-bline-low-eig1' == c.run_id() and pilot.CELL.run_id == pilot.RUN_ID
    assert pilot.OUTPUT == c.OUT_ROOT / 'rsi-bline-low-eig1' and pilot.TASKS == ('largest-eigenval',)
    assert pilot.task()['agent_seconds'] == 900 and pilot.task()['target_inputs'] == ()
    assert pilot.REVERSE == {'largest-eigenval': {'empty': 'true'}} and pilot.SEED == 2026111401
    assert pilot.BLOCK_WORST_SECONDS == 3 * (2 * (900 + 600) + 300)
    import rsi_ladder_v2_20261110 as v2
    from rsi_ladder_v2_20261110 import protocol as bound
    assert bound is c and v2.protocol is c


def test_pairs_and_whole_blocks_need_eight_scored_attempts_in_each_group():
    from rsi_bline_v1_20261114 import bind
    c = bind()
    good = dict(attempts={f'a{k}': 'completed' for k in range(1, 9)})
    lost = dict(attempts=dict(good['attempts'], a3='interrupted_unknown'))
    record = dict(parts=dict(round=good, on_finish=good, new_only=good))
    assert c.whole(record, {}) and c.pairs_of(record, {}) == ['ablation', 'in_flight']
    record = dict(parts=dict(round=good, on_finish=good, new_only=lost))
    assert not c.whole(record, {}) and c.pairs_of(record, {}) == ['ablation']
    groups = dict(on_finish=dict(writer=dict(state='unknown')))
    assert c.pairs_of(dict(parts=dict(round=good, on_finish=good, new_only=good)), groups) == []
    assert not c.enough(dict(ablation=list(range(7)), in_flight=list(range(8))))


def test_the_lock_lists_new_only_and_no_original():
    from rsi_bline_v1_20261114 import bind
    c = bind()
    lock = c.lock()
    assert 'new_only' in lock['ours']['modes'] and 'original' not in lock
    assert lock['cell']['task'] == 'largest-eigenval' and lock['block']['exams'].startswith('none')
    assert all(sorted(o) == sorted(c.PARTS) for o in lock['block']['order'])


def test_a_block_runs_its_three_groups_without_exams_and_new_only_keeps_its_rule(tmp_path):
    """The real group scheduling, delivery hook, audit, locks and gradings on rsi_ladder_v1's scripted world."""
    from rsi_bline_v1_20261114 import modes
    modes.adopt()
    from rsi_ladder_v1_20261109 import campaign, protocol as pilot
    from rsi_ladder_v1_20261109.test_ladder import Once, context, lines, read
    ctx, w, settled = context(tmp_path, Once())
    result = campaign.run(ctx, [1], modes.PARTS)
    root = ctx.runtime.root
    record = result['blocks'][0]
    assert record['order'] == list(modes.order(1, pilot.block_seed(1))) == list(record['parts'])
    for name in modes.PARTS:
        part, short = record['parts'][name], ours.MODES[name].short
        assert len(part['attempts']) == 8 and set(part['attempts'].values()) == {'completed'}
        assert 'exams' not in part and part['source'] and part['note']
        group = read(root / f'groups/b01-{short}/GROUP.json')
        assert group['mode']['name'] == name and group['note']['sha256'] == part['note']
    positions = sorted(x.name for x in (root / 'positions').iterdir())
    assert len(positions) == 24 and not [x for x in positions if '-e' in x.rsplit('-', 1)[-1]]
    kinds = [e['kind'] for e in lines(root / 'SCHEDULE.jsonl')]
    assert 'exams_start' not in kinds and kinds[0] == 'block_start' and kinds[-1] == 'block_end'
    ready = read(root / 'groups/b01-nw/GROUP.json')['note']['ready_epoch']
    got = {}
    for k in range(1, 9):
        start = read(root / f'positions/b01-nw-a{k}/START.json')['epoch']
        lock = read(root / f'position_locks/b01-nw-a{k}/PUBLIC_LOCK.json')
        assert lock['mode'] == 'new_only' and lock['note_delivered'] == (start >= ready)
        got[k] = lock['note_delivered']
    assert got[1] is False and got[8] is True     # before any source; after four ended and the note was written
    of = {k: read(root / f'position_locks/b01-of-a{k}/PUBLIC_LOCK.json')['note_delivered'] for k in range(1, 9)}
    assert sum(of.values()) >= sum(got.values())   # on_finish also reaches running attempts
    assert w.factory.held == 0 and not w.factory.active


def test_the_runner_is_v2s_with_v3s_sending_and_the_b_lines_pieces():
    from rsi_bline_v1_20261114 import runner, preflight, modes
    from rsi_ladder_v1_20261109 import campaign, preflight as pilot_preflight, runner as base
    from rsi_ladder_v1_20261109 import runtime as pilot_runtime
    from rsi_ladder_v2_20261110 import fixes, runner as v2
    assert pilot_preflight.run is preflight.run and pilot_runtime.create_clients is runner.create_clients
    assert base.verify_package is runner.verify_package and campaign.run is v2.run
    assert campaign.run_block is modes.run_block and runner.lock_path().name == 'LOCK.b1-low-eig.json'
    names = [f['package'] for f in fixes.of('b1-low-eig', 1)]
    assert runner.BLINE['package'] in names and runner.V3_SENDING['package'] in names
    assert 'luna_resend_v1_20261111' in names                 # v2's fixes run from leg 1 for a cell they do not name
    assert base.PACKAGES == v2.PACKAGES == runner.PACKAGES
    assert runner.PACKAGES[-3:] == ('rsi_bline_v1_20261114', 'writer_concrete_v2_20261115',
                                    'pressure_stale_wait_v1_20261115')  # 11/15: a point's writer check; stale wait
    import pressure_stale_wait_v1_20261115 as stale_wait
    assert stale_wait.adopted()
    import writer_concrete_v2_20261115 as wc
    assert wc.active() and runner.c.lock()['writer_check'] == wc.RULE
    assert 'rsi_ladder_v3_20261113' not in runner.PACKAGES


def test_the_preflight_grades_the_untouched_container_twice_and_stops_on_anything_but_zero(tmp_path):
    from types import SimpleNamespace
    from rsi_bline_v1_20261114 import bind, preflight
    bind()

    class VM:
        def run_script(self, interpreter, code, timeout=60):
            return SimpleNamespace(exit_code=0, stdout='')

    class Factory:
        docker = SimpleNamespace(call=lambda *a: SimpleNamespace(stdout=b'sha256:abc\n'))

        def create(self, image, *, role='actor', memory_volume=None):
            return VM()

        def close(self):
            pass
    runtime = SimpleNamespace(root=tmp_path / 'ok', factory=lambda position, task=None: Factory())
    graded = []

    def grade(vm, folder, lock, spec, reward=0):
        graded.append((folder.name, spec['task']))
        return dict(rewards=dict(reward=reward))
    assert preflight.run(runtime, grade) == {'largest-eigenval': 'sha256:abc'}
    assert graded == [('grading', 'largest-eigenval'), ('grading2', 'largest-eigenval')]
    rows = json.loads((tmp_path / 'ok/REVERSE_CHECK.json').read_text())['rows']
    assert rows[0]['candidate'] == 'empty' and rows[0]['rewards'] == [0, 0]
    runtime.root = tmp_path / 'bad'
    with pytest.raises(RuntimeError, match='no model request'):
        preflight.run(runtime, lambda vm, folder, lock, spec: grade(vm, folder, lock, spec, reward=1))


def blocks_for(cell, n, of=(100., 6), rd=(200., 3), nw=(150., 4)):
    out = []
    for k in range(1, n + 1):
        b = dict(cell=cell, block=k)
        for name, (seconds, successes) in (('on_finish', of), ('round', rd), ('new_only', nw)):
            b[name] = dict(seconds=seconds + k, successes=successes, tokens=seconds * 1000, tokens_upper=seconds * 1100)
        out.append(b)
    return out


def test_one_judgment_pools_every_cell_and_needs_24_pairs_per_family():
    from rsi_bline_v1_20261114 import bind
    c = bind()
    pooled = c.judge(blocks_for('b1-low-eig', 8) + blocks_for('b1-medium-eig', 8) + blocks_for('b1-low-mjcf', 8))
    for family in ('thesis', 'in_flight'):
        j = pooled[family]
        assert j['pairs'] == 24 and len(j['cells']) == 3 and j['reading'] == 'faster_and_more_successes'
        assert j['time']['passed'] and j['successes']['passed'] and 'passed' not in j['tokens_reported']
    assert pooled['thesis']['successes']['ours'] == 6 * 24 and pooled['thesis']['successes']['other'] == 3 * 24
    short = c.judge(blocks_for('b1-low-eig', 8) + blocks_for('b1-medium-eig', 8) + blocks_for('b1-low-mjcf', 7))
    assert short['thesis']['reading'] == 'incomplete' and not short['thesis']['time']['passed']
    # a group that does not count leaves its block out of the families that use it, and only those
    lost = blocks_for('b1-low-eig', 24)
    del lost[0]['new_only']
    judged = c.judge(lost)
    assert judged['thesis']['pairs'] == 24 and judged['in_flight']['pairs'] == 23
    assert judged['in_flight']['reading'] == 'incomplete'
    slower = c.judge(blocks_for('b1-low-eig', 24, of=(300., 3)))
    assert slower['thesis']['reading'] == 'neither'


def test_the_review_keeps_new_only_and_the_analysis_reads_its_three_groups(tmp_path):
    """The scripted world through v2's runner loop (it runs blocks until the cell has its pairs or reaches its last
    block), v2's review with nw in the position pattern, and the B line's analysis."""
    from rsi_bline_v1_20261114 import runner  # noqa: F401  (v2's runner: campaign.run runs the cell's blocks)
    from rsi_ladder_v1_20261109 import campaign
    from rsi_ladder_v1_20261109.test_ladder import Once, context
    from rsi_bline_v1_20261114 import analyze, review
    ctx, w, settled = context(tmp_path / 'run', Once())
    campaign.run(ctx, [1], analyze.c.PARTS)
    value = review.collect({1: ctx.runtime.root})
    assert [b['block'] for b in value['blocks']] == list(range(1, 9)) and len(value['rows']) == 8 * 24
    assert sorted({(r['part'], r['kind']) for r in value['rows']}) == [('nw', 'attempt'), ('of', 'attempt'),
                                                                        ('rd', 'attempt')]
    for b in value['blocks']:
        assert b['clean'] == dict(round=True, on_finish=True, new_only=True)
        assert b['whole'] and b['pairs'] == ['ablation', 'in_flight']
    assert review.summary(value)['cell_has_its_pairs'] and len(value['groups']) == 24
    rows = [dict(r, reward=1 if r['n'] > 4 else 0, reward2=None, **dict(analyze.v2.EMPTY, luna_tokens=1000))
            for r in value['rows']]
    found = analyze.entries(dict(value, cell_id='b1-low-eig'), rows, {})
    assert all(set(e) >= set(analyze.c.PARTS) and not e['left_out'] for e in found)
    assert all(e['new_only']['successes'] == 4 and e['new_only']['got_note'] == 4 for e in found)
    described = analyze.describe(found, rows)
    assert described['p']['attempts'] == sum(8 - e['round']['got_note'] for e in found)
    assert described['comparisons']['in_flight']['pairs'] == 8 and described['refilling']['blocks'] == 8
    assert analyze.c.judge(found)['thesis']['reading'] == 'incomplete'      # one cell's 8 pairs are not 24


def test_the_launcher_names_its_log_and_pid_after_the_cells_run():
    from rsi_bline_v1_20261114 import launch
    log, pid = launch.paths()
    assert log.name == 'launch-rsi-bline-low-eig1.log' and pid.name == 'RUNNER-rsi-bline-low-eig1.pid'
    assert log.parent == launch.c.OUT_ROOT


SCREEN_PROBE = """
from rsiagent_return_v3.bootstrap import activate
activate()
from rsi_bline_v1_20261114 import bind
c = bind()
from rsi_bline_v1_20261114 import modes
from rsi_ours_v1_20261109 import protocol as ours
modes.adopt()
rows = ours.rows(1, 'round', c.CELL['task'], c.pilot.block_seed(1))
lock = c.lock()
print(c.PARTS, c.GROUP_ATTEMPTS, c.BLOCKS_MAX, c.BLOCK_WORST_SECONDS, c.COMPARISONS, c.enough({}), len(rows),
      sorted({r['mode'] for r in rows}), lock['kind'], lock['ours']['attempts'], isinstance(lock['judgment'], str),
      c.run_id(), 'writer_check' in lock, __import__('opus_live_round_v1_20261109.writer').__dict__ and
      __import__('opus_live_round_v1_20261109.writer', fromlist=['x']).concrete.__module__, sep='|')
"""


def test_a_screen_cell_is_one_block_of_one_round_group_of_four_and_is_never_judged():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    out = {}
    for cell_id in ('s-max-sparql', 's-max-path'):
        done = subprocess.run([sys.executable, '-B', '-c', SCREEN_PROBE], env=dict(env, BLINE_CELL=cell_id),
                              capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))), check=True)
        out[cell_id] = done.stdout.strip().splitlines()[-1].split('|')
    sparql, path = out['s-max-sparql'], out['s-max-path']
    assert sparql[:6] == ["('round',)", '4', '1', str(900 + 600 + 300), '{}', 'False']
    assert sparql[6:] == ['4', "['round']", 'screen', '4', 'True', 'rsi-bline-max-sparql1', 'False',
                          'opus_live_round_v1_20261109.writer']   # screens kept the numbers-only check
    assert path[3] == str(1800 + 600 + 300) and path[-3] == 'rsi-bline-max-path1'


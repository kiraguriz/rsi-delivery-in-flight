"""Offline checks of our version: no network, no Docker, no model.

Scripted attempts stand in for the Actor where only the group's timing and what is handed over matter; one test runs
the real attempt loop on the fixture models of opus-live-round1's tests.
"""
import dataclasses
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from core.verifier import disagreement_message
from opus_hard_screen_v7_20261104.test_rules import Bodies, Clock, ReplyStream, call
from opus_hard_screen_v7_20261104.test_screen import jsonl
from opus_live_round_v1_20261109 import positions as live_positions, protocol as live
from opus_live_round_v1_20261109.test_live_round import PROGRAM, fixture, material
from opus_static_value_20261102.test_lifecycle import fixture_archive
from rsi_share_v33 import lanes
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.records import claim
from . import attempts, delivery, groups, notes, protocol as p, sending
from .board import Board

TASK = 'llm-inference-batching-scheduler'
SPEC = dict(task=TASK, instruction='Run a public process check.', agent_seconds=10)
REPORT = ('VERIFIER REPORT — candidate generation 1, inspection 1 (CANDIDATE_VERIFICATION)\n\n'
          'Scope: the two plan files, checked against the task text and the input files.\n\n'
          + '\n\n'.join(f'{n}. Requirement {n}: PASS. ' + ' '.join(['Evidence line.'] * 30) for n in range(1, 6)) +
          '\n\nConclusion: the plans use 11 unique shapes across both buckets; the task allows 8. That is a concrete '
          'violation.\n\nRequired direction: bring the union of shapes to at most 8 and re-check the thresholds.\n\n'
          'VERDICT: FAIL\nROUTE: ACTOR_REVISION\nSTAGE: CANDIDATE_VERIFICATION')


def read(path):
    return json.loads(Path(path).read_text())


# ---- the two tables -------------------------------------------------------------------------------------------------

def test_the_three_modes_differ_only_in_the_timing_fields():
    fields = {f.name for f in dataclasses.fields(p.Mode)}
    assert fields - {'name', 'short'} == set(p.B_FIELDS) and set(p.MODES) == {'round', 'on_finish', 'live'}
    table = {name: tuple(getattr(mode, f) for f in p.B_FIELDS) for name, mode in p.MODES.items()}
    assert table == {'round': ('round', 'round_end', False), 'on_finish': ('on_end', 'on_source', False),
                     'live': ('on_end', 'on_source', True)}
    # everything else is one set of values, opus-live-round1's
    assert (p.GROUP_ATTEMPTS, p.GROUP_SLOTS, p.ROUND, p.STAGGER_SECONDS, p.TRIGGER_STATUS) == (8, 4, 4, 40, 'done')
    assert (p.WRITER_EFFORT, p.NOTE_CAP, p.WRITER_ATTEMPTS, p.CONCRETE_NUMBERS_MIN) == ('high', 2000, 3, 3)
    assert (p.STOP_REFUSAL_FRACTION, p.STOP_REFUSALS_MAX) == (.5, 5)
    for name in ('WRITER_SYSTEM', 'DELIVERY_HEADER', 'STOP_REFUSAL_NOTE', 'WRITER_SOURCE_CHARS'):
        assert getattr(p, name) == getattr(live, name)
    assert attempts.configure_actor is live_positions.configure_actor
    assert p.EFFORTS == ('low', 'medium', 'high', 'xhigh', 'max')


def test_group_rows_and_which_positions_are_our_attempts():
    rows = p.rows(3, 'live', TASK, 20261109)
    assert [r['id'] for r in rows] == [f'b03-lv-a{k}' for k in range(1, 9)] and {r['group'] for r in rows} == {'b03-lv'}
    assert [r['round'] for r in rows] == [1] * 4 + [2] * 4 and len({r['seed_label'] for r in rows}) == 8
    assert p.rows(3, 'live', TASK, 20261109) == rows and p.rows(3, 'live', TASK, 1)[0]['seed_label'] != rows[0]['seed_label']
    assert all(p.own(r['id']) for r in rows) and p.own('b03-of-a2-r2')
    assert not any(p.own(x) for x in ('b03-lv-e1', 'b03-none-e2', 'b03-phase2-e4', 'writer-b03-lv', 'ep003', None))


# ---- live's early items ---------------------------------------------------------------------------------------------

def test_a_rejection_is_recognised_and_its_closing_part_is_what_is_kept():
    message = disagreement_message(REPORT) + '\n\n[memory revisit hint]'
    assert p.rejection_findings(message) == REPORT
    assert p.rejection_findings('stdout: all thresholds met') is None
    cut = p.closing(REPORT)
    assert len(cut) <= p.EARLY_CHARS == 800 and cut in REPORT.replace('\n\nVERDICT: FAIL', '')
    assert cut.endswith('re-check the thresholds.') and '11 unique shapes' in cut
    assert 'VERDICT' not in cut and 'ROUTE' not in cut and 'VERIFIER REPORT' not in cut
    long_last = 'First part.\n\n' + 'x' * 2000
    assert p.closing(long_last) == 'x' * 800 and p.closing('VERDICT: FAIL') == ''
    assert p.opening('  cannot meet the cost threshold  ') == 'cannot meet the cost threshold'
    assert len(p.opening('y' * 5000)) == 800


def test_live_hands_over_two_peer_items_before_the_note_and_none_after(tmp_path):
    board = Board('b01-lv', tmp_path / 'g')
    rows = {k: dict(id=f'b01-lv-a{k}', group='b01-lv', arm='live') for k in range(1, 8)}
    hook = lambda k, early=True: delivery.Delivery(rows[k], tmp_path / f'a{k}', board, time.time(), early=early)
    a1, a2, a3 = hook(1), hook(2), hook(3, early=False)
    first = a1.inject(disagreement_message(REPORT))             # its own rejection: posted, not handed back to it
    assert p.EARLY_HEADERS['verifier_rejection'] not in first and [i['source'] for i in board.items] == ['b01-lv-a1']
    board.post('peer_stop', 'b01-lv-a4', 'The cost threshold cannot be met with 8 shapes.')
    board.post('verifier_rejection', 'b01-lv-a5', REPORT)
    assert board.post('peer_stop', 'b01-lv-a6', 'the checker is at /tests/test_outputs.py')['withheld'] == 'sealed_path'
    assert board.post('verifier_rejection', 'b01-lv-a7', 'VERDICT: FAIL')['withheld'] == 'empty'
    got = a2.inject('obs')
    assert got.count(p.EARLY_HEADERS['verifier_rejection']) == 1 and got.count(p.EARLY_HEADERS['peer_stop']) == 1
    assert p.closing(REPORT) in got and '/tests' not in got and a2.received == ['e1', 'e2']
    assert a2.inject('obs') == 'obs'                             # two is the limit; e3 is never handed to a2
    assert a1.inject('obs').count('PEER ') == 2 and a1.received == ['e2', 'e3']
    assert a3.inject('obs') == 'obs'                             # not live: nothing before the note
    note = material(group='b01-lv')
    board.set(note)
    late = hook(7)
    for d in (a2, a3, late):
        text = d.inject('obs')
        assert p.DELIVERY_HEADER in text and 'PEER REJECTION' not in text and 'PEER STOP' not in text
        assert d.inject('obs') == 'obs'
    assert late.received == [] and board.post('peer_stop', 'b01-lv-a2', 'late')['after_note'] is True
    live_mode, plain = p.MODES['live'], p.MODES['on_finish']
    assert delivery.audit(tmp_path / 'a2', rows[2], board, live_mode) == dict(note_delivered=True, early_items=['e1', 'e2'])
    assert delivery.audit(tmp_path / 'a3', rows[3], board, plain) == dict(note_delivered=True, early_items=[])
    assert delivery.audit(tmp_path / 'a7', rows[7], board, live_mode)['early_items'] == []
    with pytest.raises(RuntimeError, match='outside live'):
        delivery.audit(tmp_path / 'a2', rows[2], board, plain)
    with pytest.raises(RuntimeError, match='was due'):         # a3 ran without early items; under live that is a gap
        delivery.audit(tmp_path / 'a3', rows[3], board, live_mode)


# ---- groups ----------------------------------------------------------------------------------------------------------

class Scripted(attempts.Attempts):
    """No model: an attempt runs for a scripted time, asks its hook at every 'request', may be rejected once on the
    way, and ends with a status (a stop posts its reason, as the real loop does)."""
    def __init__(self, runtime, plan):
        super().__init__(runtime, SPEC, 'synthetic', archive=fixture_archive)
        self.plan = plan

    def __call__(self, row):
        root = self.runtime.root / 'positions' / row['id']
        started = time.time()
        claim(root / 'START.json', dict(epoch=started, row=row))
        board, mode = self.boards[row['group']], self.modes[row['group']]
        hook = delivery.Delivery(row, root, board, started, early=mode.early)
        status, seconds, rejected_at = self.plan[row['k']]
        while time.time() < started + seconds:
            if rejected_at is not None and time.time() >= started + rejected_at:
                hook.inject(disagreement_message(REPORT))
                rejected_at = None
            else:
                hook.inject('observation')
            time.sleep(.01)
        hook.inject('last observation')
        (root / 'actor/iter_01').mkdir(parents=True)
        (root / 'actor/iter_01/program.sh').write_text('echo 64 128 192 256\n')
        if status == 'stopped':
            board.post('peer_stop', row['id'], f'Attempt {row["k"]} could not meet the cost threshold.')
        ended = time.time()
        self.on_actor_end(row, dict(state='actor_ended', actor_status=status), ended)
        claim(root / 'PUBLIC_LOCK.json', dict(scores_read=False, ended_epoch=ended, note_delivered=hook.sent))
        return status


# attempt k: (how its Actor ends, seconds, when its Verifier rejects it on the way)
PLAN = {1: ('done', 1.4, .1), 2: ('done', .6, None), 3: ('stopped', .3, None), 4: ('done', 1.3, None),
        5: ('done', .8, None), 6: ('done', .3, None), 7: ('done', .3, None), 8: ('done', .3, None)}


def run(tmp_path, mode, plan=PLAN, write_delay=.1):
    runtime = type('Runtime', (), dict(root=tmp_path / 'run', guard=lambda self: None))()
    actor = Scripted(runtime, plan)

    def write(runtime_, group, source):
        time.sleep(write_delay)
        return material(group=group, source=source)
    rows = p.rows(1, mode, TASK, 7)
    with ThreadPoolExecutor(max_workers=8) as pool:
        record = groups.run_group(runtime, p.MODES[mode], rows, actor, launch=lambda row: pool.submit(actor, row),
                                  write=write, stagger=.02, tick=.01)
    board = actor.boards[rows[0]['group']]
    facts = {r['id']: delivery.audit(runtime.root / 'positions' / r['id'], r, board, p.MODES[mode]) for r in rows}
    return runtime.root, record, facts


def delivered(root, position):
    path = root / 'positions' / position / 'DELIVERED.json'
    return read(path) if path.exists() else None


def test_a_live_group_passes_on_rejections_and_stops_until_its_note_is_ready(tmp_path):
    root, record, facts = run(tmp_path, 'live')
    assert record['source']['position'] == 'b01-lv-a2' and record['writer']['state'] == 'note'
    ready = record['note']['ready_epoch']
    kinds = [i['kind'] for i in record['early_items'] if not i['after_note']]
    assert kinds[:2] == ['verifier_rejection', 'peer_stop'] and record['early_items'][0]['source'] == 'b01-lv-a1'
    # a4 was running all along: both items on the way, then the note on the way
    assert facts['b01-lv-a4'] == dict(note_delivered=True, early_items=['e1', 'e2'])
    assert delivered(root, 'b01-lv-a4')['request_ordinal'] > 1
    # a5 took a3's slot before there was a note: both items with its first request, the note later
    first = jsonl(root / 'positions/b01-lv-a5/DELIVERY.jsonl')[0]
    assert first['early_items'] == ['e1', 'e2'] and first['epoch'] < ready and facts['b01-lv-a5']['note_delivered']
    # a1 never gets its own rejection back; a3 gave up before the note
    assert facts['b01-lv-a1']['early_items'] == ['e2'] and facts['b01-lv-a3']['note_delivered'] is False
    # a6 took the source's slot while the note was being written: the items first, the note on the way
    assert record['starts']['b01-lv-a6'] < ready and facts['b01-lv-a6'] == dict(note_delivered=True,
                                                                                early_items=['e1', 'e2'])
    # attempts started once the note was ready carry it from their first request and get no early item
    for k in (7, 8):
        assert record['starts'][f'b01-lv-a{k}'] >= ready and delivered(root, f'b01-lv-a{k}')['request_ordinal'] == 1
        assert facts[f'b01-lv-a{k}']['early_items'] == []
    assert record['practice_seconds'] >= record['seconds'] > 0


def test_an_on_finish_group_shares_nothing_before_its_note(tmp_path):
    root, record, facts = run(tmp_path, 'on_finish')
    assert record['source']['position'] == 'b01-of-a2' and record['note'] is not None
    assert len(record['early_items']) >= 2                       # recorded in every mode ...
    assert all(f['early_items'] == [] for f in facts.values())   # ... handed over only in live
    assert not list(root.glob('positions/*/EARLY_DELIVERED.jsonl'))
    assert record['starts']['b01-of-a5'] < record['actor_ends']['b01-of-a2']['epoch']     # refilled when a3 ended
    assert facts['b01-of-a4']['note_delivered'] and delivered(root, 'b01-of-a4')['request_ordinal'] > 1


def test_a_round_group_shares_nothing_inside_a_round(tmp_path):
    root, record, facts = run(tmp_path, 'round')
    first, second = [f'b01-rd-a{k}' for k in range(1, 5)], [f'b01-rd-a{k}' for k in range(5, 9)]
    round_end = max(record['actor_ends'][x]['epoch'] for x in first)
    assert record['source']['position'] == 'b01-rd-a2' and record['note']['ready_epoch'] >= round_end
    assert all(facts[x] == dict(note_delivered=False, early_items=[]) for x in first)
    assert all(record['starts'][x] >= record['note']['ready_epoch'] for x in second)
    assert all(delivered(root, x)['request_ordinal'] == 1 and facts[x]['early_items'] == [] for x in second)


def test_a_round_group_whose_first_source_comes_in_its_last_round_still_writes_the_note(tmp_path):
    plan = {k: ('stopped', .1, None) for k in range(1, 5)} | {k: ('done', .1, None) for k in range(5, 9)}
    root, record, facts = run(tmp_path, 'round', plan)
    assert record['source']['position'].startswith('b01-rd-a') and int(record['source']['position'][-1]) >= 5
    assert record['note'] is not None and not any(f['note_delivered'] for f in facts.values())
    assert record['practice_seconds'] > record['seconds']         # the note was written after the last Actor ended


def test_a_group_without_a_source_has_no_note_and_live_still_passes_on_the_stops(tmp_path):
    plan = {k: ('stopped', .15, None) for k in range(1, 9)}
    runtime = type('Runtime', (), dict(root=tmp_path / 'run', guard=lambda self: None))()
    actor = Scripted(runtime, plan)
    rows = p.rows(1, 'live', TASK, 7)
    with ThreadPoolExecutor(max_workers=8) as pool:
        record = groups.run_group(runtime, p.MODES['live'], rows, actor, launch=lambda row: pool.submit(actor, row),
                                  write=lambda *a: pytest.fail('no source, no writer'), stagger=.02, tick=.01)
    assert record['source'] is None and record['note'] is None and record['practice_seconds'] == record['seconds']
    assert len(record['early_items']) == 8 and {i['kind'] for i in record['early_items']} == {'peer_stop'}
    late = jsonl(runtime.root / 'positions/b01-lv-a8/DELIVERY.jsonl')[0]
    assert len(late['early_items']) == 2


def test_real_attempts_run_a_live_group_on_the_fixture_models(tmp_path):
    from llm.client import install_transport
    from opus_git_static_v6_20261103.campaign import close_position
    runtime = fixture(tmp_path / 'run')
    actor = attempts.Attempts(runtime, SPEC, 'synthetic-sched', archive=fixture_archive)
    rows = p.rows(1, 'live', TASK, 7)

    def one(row):                                   # what a run's campaign does around an attempt, without grading
        try:
            return actor(row)
        finally:
            close_position(runtime, row)
    install_transport(lanes.Router())
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            record = groups.run_group(runtime, p.MODES['live'], rows, actor, launch=lambda row: pool.submit(one, row),
                                      write=lambda r, g, s: material(group=g, source=s), stagger=.005, tick=.005)
    finally:
        runtime.close()
        install_transport(None)
    assert len(record['actor_ends']) == 8 and record['mode']['name'] == 'live'
    board = actor.boards['b01-lv']
    for row in rows:
        lock = read(runtime.root / 'positions' / row['id'] / 'PUBLIC_LOCK.json')
        assert lock['scores_read'] is False and lock['outcome']['state'] == 'actor_ended'
        delivery.audit(runtime.root / 'positions' / row['id'], row, board, p.MODES['live'])


# ---- the note: writer and exam memory -------------------------------------------------------------------------------

def test_the_writer_is_the_live_rounds_and_the_note_becomes_a_one_file_memory(tmp_path):
    from explore.practice_loop import _listing, _read_memory_tree
    from rsi_share_v33.memory import memory_preamble
    runtime = type('Runtime', (), dict(root=tmp_path, guard=lambda self: None))()
    source = tmp_path / 'positions/b01-of-a2/actor/iter_01'
    source.mkdir(parents=True)
    (source / 'program.py').write_text('shapes = [64, 128, 192, 256, 320, 640, 1344, 2048]\nwidth = 8\n')
    (source / 'trace.txt').write_text('cost 4.21e7 pad_ratio 0.0412 p95 1.83e5\n')
    replies = iter([json.dumps(dict(note='Group requests by shape and check the cost model.')),
                    json.dumps(dict(note='Use `shapes = [64, 128, 192, 256, 320, 640, 1344, 2048]`; the source saw '
                                         'cost 4.21e7 and pad_ratio 0.0412.'))])
    note = notes.write_note(runtime, 'b01-of', 'b01-of-a2', SPEC, ask=lambda r, g, evidence: (next(replies), {}, 'req'))
    assert note['writer_replies'] == 2 and note['task'] == TASK and note['source'] == 'b01-of-a2'
    assert 'not concrete' in read(tmp_path / 'notes/b01-of/writer/1/NOTE_REJECTED.json')['reason']
    assert read(tmp_path / 'notes/b01-of/NOTE_LOCK.json')['scores_read'] is False
    assert notes.write_note(runtime, 'b01-lv', 'b01-of-a2', SPEC, ask=lambda *a: (json.dumps(dict(note='')), {}, 'r')) is None
    memory = notes.note_memory(note, tmp_path / 'exam_memory')
    files = _read_memory_tree(str(memory))
    assert list(files) == [p.NOTE_FILE] and files[p.NOTE_FILE].decode() == p.DELIVERY_HEADER + '\n' + note['text'] + '\n'
    assert p.NOTE_FILE in memory_preamble(_listing(files))
    with pytest.raises(RuntimeError, match='differ'):
        notes.note_memory(dict(note, text=note['text'] + ' changed'), tmp_path / 'other')


# ---- sending ---------------------------------------------------------------------------------------------------------

def luna_client(tmp_path, http, clock, effort):
    return sending.Luna(effort=effort, limit_seconds=1800, run_id='offline-cpa', line='opus', budget_usd=2,
                        max_requests=40, max_tokens=30_000_000, max_seconds=9000, ledger_path=tmp_path / 'luna.sqlite',
                        profile=live.HERE / 'luna-cpa.toml', http=http, output=tmp_path / 'luna', clock=clock,
                        sleep=clock.sleep, recoveries=tmp_path / 'R.jsonl', stops=tmp_path / 'S.jsonl',
                        stop_refusals=tmp_path / 'SR.jsonl')


@pytest.mark.parametrize('effort', p.EFFORTS)
def test_only_our_attempts_carry_the_stop_tool_and_the_writer_stays_at_high(tmp_path, effort):
    from model_providers_v2 import responses
    from model_providers_v2.native_tools import definitions
    clock = Clock()
    http = Bodies([ReplyStream([call('stop', dict(reason='no way to meet the threshold'))]),
                   ReplyStream([call('program', PROGRAM)]), ReplyStream([call('program', PROGRAM)]),
                   ReplyStream([call('program', PROGRAM)]), ReplyStream([call('program', PROGRAM)])])
    luna = luna_client(tmp_path, http, clock, effort)
    turns = [('assessment', 'b01-lv-a3', 'target'),       # our attempt: its early stop is refused, then it goes on
             ('assessment', 'b01-lv-e2', 'target'),       # an exam carrying our note
             ('assessment', 'b01-none-e1', 'target'),     # an exam without memory
             ('phase1-practice', 'ep003', 'actor')]       # the original's practice
    for phase, position, role in turns:
        token = ROUTE.set(dict(lane=position, phase=phase, position=position, framework_role=role))
        try:
            luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))
        finally:
            ROUTE.reset(token)
    names = [{t['name'] for t in body['tools']} for body in http.bodies]
    assert names == [{'program', 'done', 'stop'}] * 2 + [{'program', 'done'}] * 3
    assert [body['reasoning']['effort'] for body in http.bodies] == [effort] * 5
    refused = jsonl(tmp_path / 'SR.jsonl')
    assert len(refused) == 1 and refused[0]['position'] == 'b01-lv-a3' and refused[0]['limit_seconds'] == 1800
    assert p.STOP_REFUSAL_NOTE.format(elapsed=0, limit=1800)[:40] in json.dumps(http.bodies[1])


def test_the_writer_request_goes_out_at_high_whatever_the_blocks_effort(tmp_path):
    from model_providers_v2 import responses
    clock, http = Clock(), Bodies([ReplyStream([call('program', PROGRAM)])])
    luna = luna_client(tmp_path, http, clock, 'low')
    token = ROUTE.set(dict(lane='writer-b01-lv', phase='source_distillation', position='writer-b01-lv',
                           framework_role='writer'))
    try:
        luna.generate(system=p.WRITER_SYSTEM, operation='source_distillation',
                      items=[responses.message('user', '{}')])
    finally:
        ROUTE.reset(token)
    assert http.bodies[0]['reasoning']['effort'] == 'high' and not http.bodies[0].get('tools')

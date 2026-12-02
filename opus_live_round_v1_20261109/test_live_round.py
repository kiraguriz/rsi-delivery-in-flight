import hashlib
import json
import math
import threading
import time
from pathlib import Path
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, campaign, persist, review, runner, writer, positions as pos, runtime as new_runtime
from opus_hard_screen_v7_20261104.test_screen import ScreenFixtureRuntime, jsonl
from opus_hard_screen_v7_20261104.test_rules import Bodies, Clock, ReplyStream, call
from opus_static_value_20261102.test_lifecycle import fixture_archive
from rsi_share_v33 import lanes
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.records import claim
from llm.client import install_transport
from model_providers_v2 import responses
from model_providers_v2.native_tools import definitions

TASKS = {p.TASK: dict(instruction='Run a public process check.', actor_seconds=10)}
IMAGES = {p.TASK: 'synthetic-sched'}
PROGRAM = dict(language='bash', code='true', timeout_s=30, why='check', interpreter='bash', expect='x')


def material(text='Use shapes 64 128 192 256 and check with CostModel.', group='g', source='s'):
    return dict(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), frozen_at=time.time(), writer_replies=1,
                source=source, group=group)


def fixture(root):
    rt = ScreenFixtureRuntime(root)
    rt.deadline = time.time()+p.WORK_SECONDS
    rt.resources.__class__ = new_runtime.Resources
    rt.verifier = threading.BoundedSemaphore(6)
    return rt


def test_twenty_blocks_of_two_groups_of_eight():
    rows = p.positions()
    assert len(rows) == 320 and len({r['id'] for r in rows}) == 320 and len({r['seed_label'] for r in rows}) == 320
    for i in range(1, p.BLOCKS+1):
        block = [r for r in rows if r['block'] == i]
        assert [r['arm'] for r in block] == [a for a in p.ORDERS[(i-1) % 2] for _ in range(8)]
        assert sorted(r['k'] for r in block if r['arm'] == 'L') == list(range(1, 9))
    assert p.split('lr-b7-R-a5-r2') == (p.TASK, 7, 'R') and p.split('sched-b7-D0') == (None, None, None)
    assert p.row_of(3, 'R', 6)['round'] == 2 and p.row_of(3, 'L', 2)['group'] == 'lr-b3-L'
    assert p.effort_of('lr-b1-L-a1') == 'medium' and p.effort_of('writer-lr-b1-R') == 'high'
    assert p.effort_of('writer-mjcf') is None and p.limit_of('lr-b2-R-a8') == 1800 and p.limit_of('writer-lr-b2-R') is None


def test_the_lock_and_ceilings():
    assert p.read(p.HERE/'LOCK.json') == json.loads(json.dumps(p.lock()))
    assert 'ceiling_usd = 100000.0' in (p.HERE/'luna-cpa.toml').read_text()
    from opus_sched_concrete_v1_20261107 import protocol as concrete
    assert (p.WRITER_SYSTEM, p.NOTE_CAP, p.WRITER_ATTEMPTS, p.CONCRETE_NUMBERS_MIN, p.DELIVERY_HEADER) == (
        concrete.WRITER_SYSTEM, concrete.NOTE_CAP, concrete.WRITER_ATTEMPTS, concrete.CONCRETE_NUMBERS_MIN, concrete.DELIVERY_HEADER)


def test_exact_signed_rank_and_the_judgment():
    assert p.signed_rank_p([1.]*10) == pytest.approx(1/1024)
    assert p.signed_rank_p([-1.]*10) == pytest.approx(1.)
    assert p.signed_rank_p([3., -1., 2.]) == pytest.approx(2/8)        # W+ = 5 of {0..6}: sums 5 and 6
    assert p.signed_rank_p([1., 1., -1.]) == pytest.approx(4/8)        # mid-ranks 2,2,2: W+ >= 4 in 4 of 8
    def blocks(n, l_sec, r_sec, l_tok, r_tok, l_ok=8, r_ok=7):
        return [dict(L=dict(seconds=l_sec*(1+i/100), tokens=l_tok*(1+i/50), successes=l_ok),
                     R=dict(seconds=r_sec, tokens=r_tok, successes=r_ok)) for i in range(n)]
    assert p.judge(blocks(20, 700, 1500, 2e6, 3e6))['reading'] == 'faster_and_cheaper'
    out = p.judge(blocks(20, 700, 1500, 3e6, 3e6))
    assert out['reading'] == 'faster_only' and out['comparisons']['tokens']['verdict'] == 'not_passed'
    assert p.judge(blocks(20, 700, 1500, 2e6, 3e6, l_ok=6))['reading'] == 'fewer_successes'
    assert p.judge(blocks(15, 700, 1500, 2e6, 3e6))['reading'] == 'incomplete'
    assert math.isclose(p.judge(blocks(16, 750, 1500, 2e6, 3e6))['comparisons']['time']['median_ratio_l_over_r'], .5, rel_tol=.1)


def test_the_board_sends_the_note_on_the_first_request_after_it_is_ready(tmp_path):
    row = p.row_of(1, 'L', 3)
    board = pos.Board(row['group'], tmp_path/'g')
    d = pos.LiveDelivery(row, tmp_path, board, started=time.time())
    first = d.inject('obs1')
    note = material(group=row['group'])
    board.set(note)
    second, third = d.inject('obs2'), d.inject('obs3')
    assert p.DELIVERY_HEADER not in first and p.DELIVERY_HEADER in second and p.DELIVERY_HEADER not in third
    entries = jsonl(tmp_path/'DELIVERY.jsonl')
    assert [e['visible_note_hashes'] for e in entries] == [[], [note['sha256']], [note['sha256']]]
    assert p.read(tmp_path/'DELIVERED.json')['request_ordinal'] == 2
    with pytest.raises(RuntimeError, match='one note'):
        board.set(note)


class Scripted(pos.NotePositions):
    """No model: each attempt runs for a scripted time, asks the board at every 'request', then ends with a status."""
    def __init__(self, runtime, plan):
        super().__init__(runtime, TASKS, IMAGES, archive=fixture_archive)
        self.plan = plan

    def __call__(self, row):
        root = self.runtime.root/'positions'/row['id']; started = time.time()
        claim(root/'START.json', dict(epoch=started, row=row))
        d = pos.LiveDelivery(row, root, self.boards[row['group']], started)
        status, seconds = self.plan[row['k']]
        while time.time() < started+seconds:
            d.inject('observation'); time.sleep(.01)
        d.inject('last observation')
        (root/'actor/iter_01').mkdir(parents=True)
        (root/'actor/iter_01/program.sh').write_text('echo 64 128 192 256\n')
        claim(root/'candidate/BEFORE_GRADING.json', dict(synthetic=True))
        ended = time.time()
        self.on_actor_end(row, dict(state='actor_ended', actor_status=status), ended)
        claim(root/'PUBLIC_LOCK.json', dict(scores_read=False, public_artifacts={}, active_seconds=ended-started,
                                            ended_epoch=ended, note_delivered=d.sent))
        return status


PLAN = {1: ('stopped', .3), 2: ('done', .5), 3: ('stopped', 1.2), 4: ('done', 1.5),
        5: ('done', .4), 6: ('done', .4), 7: ('done', .4), 8: ('done', .4)}


def run_block(tmp_path, block, monkeypatch, write_delay=.05):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-live-round1')
    actor = Scripted(rt, PLAN)
    graded = []
    def grade(runtime, row, positions):
        claim(runtime.root/'positions'/row['id']/'RESULT.json', dict(reward=1)); graded.append(row['id'])
    def write(runtime, group, source):
        time.sleep(write_delay)
        return material(group=group, source=source)
    try:
        result = campaign.run(rt, images=IMAGES, actor=actor, rows=p.block_rows(block), grade=grade, write=write,
                              stagger=.02, tick=.01, block_worst=60)
    finally:
        rt.close()
    return rt, result, graded


def delivered(rt, row_id):
    path = rt.root/'positions'/row_id/'DELIVERED.json'
    return p.read(path) if path.exists() else None


def test_live_groups_refill_at_once_and_reach_running_attempts(tmp_path, monkeypatch):
    rt, result, graded = run_block(tmp_path, 1, monkeypatch)
    assert campaign.accounted(result) and len(graded) == 16
    g = p.read(rt.root/'groups/lr-b1-L/GROUP.json')
    assert g['source']['position'] == 'lr-b1-L-a2' and g['writer']['state'] == 'note'
    ready = g['note']['ready_epoch']
    starts = g['starts']
    assert starts['lr-b1-L-a5'] < g['actor_ends']['lr-b1-L-a2']['epoch']      # refilled when a1 ended, not at a round's end
    for k in range(1, 9):
        rid = f'lr-b1-L-a{k}'
        d = delivered(rt, rid)
        end = g['actor_ends'][rid]['epoch']
        if starts[rid] >= ready:
            assert d and d['request_ordinal'] == 1
        elif end > ready+.05:
            assert d and d['request_ordinal'] > 1                               # reached while running
        if d is None:
            assert end < ready+.05
    assert delivered(rt, 'lr-b1-L-a3') and delivered(rt, 'lr-b1-L-a4')


def test_round_end_groups_wait_for_the_whole_round(tmp_path, monkeypatch):
    rt, result, graded = run_block(tmp_path, 2, monkeypatch)
    assert campaign.accounted(result)
    g = p.read(rt.root/'groups/lr-b2-R/GROUP.json')
    first = [f'lr-b2-R-a{k}' for k in range(1, 5)]
    second = [f'lr-b2-R-a{k}' for k in range(5, 9)]
    round_end = max(g['actor_ends'][r]['epoch'] for r in first)
    assert g['source']['position'] == 'lr-b2-R-a2' and g['note']['ready_epoch'] >= round_end
    assert all(g['starts'][r] >= g['note']['ready_epoch'] for r in second)
    assert all(delivered(rt, r) is None for r in first)
    assert all(delivered(rt, r)['request_ordinal'] == 1 for r in second)
    order = [json.loads(x)['group'] for x in (rt.root/'SCHEDULE.jsonl').read_text().splitlines()
             if json.loads(x)['kind'] == 'group_start']
    assert order == ['lr-b2-R', 'lr-b2-L']


def test_no_source_means_no_note(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-live-round1')
    actor = Scripted(rt, {k: ('stopped', .05) for k in range(1, 9)})
    try:
        result = campaign.run(rt, images=IMAGES, actor=actor, rows=p.block_rows(1), grade=lambda *a: None,
                              write=lambda *a: pytest.fail('no source, no writer'), stagger=.01, tick=.01, block_worst=60)
    finally:
        rt.close()
    assert campaign.accounted(result)
    for arm in p.ARMS:
        g = p.read(rt.root/f'groups/lr-b1-{arm}/GROUP.json')
        assert g['source'] is None and g['note'] is None


def test_a_block_that_does_not_fit_the_clock_does_not_start(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-live-round1')
    rt.deadline = time.time()+p.FINAL_MARGIN_SECONDS+100
    try:
        result = campaign.run(rt, images=IMAGES, actor=Scripted(rt, PLAN), rows=p.block_rows(1), grade=lambda *a: None,
                              stagger=.01, tick=.01, block_worst=600)
    finally:
        rt.close()
    assert result['blocks_not_started'] == [1] and len(result['not_started']) == 16 and not campaign.accounted(result)


def test_real_positions_run_a_block_on_the_fixture_models(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-live-round1')
    def grade(runtime, row, positions):
        claim(runtime.root/'positions'/row['id']/'RESULT.json', dict(reward=1))
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=pos.NotePositions(rt, TASKS, IMAGES, archive=fixture_archive),
                              rows=p.block_rows(1), grade=grade, write=lambda r, g, s: material(group=g, source=s),
                              stagger=.005, tick=.005, block_worst=60)
    finally:
        rt.close(); install_transport(None)
    assert campaign.accounted(result) and len(result['completed']) == 16
    assert all((rt.root/f'groups/lr-b1-{a}/GROUP.json').exists() for a in p.ARMS)


def test_the_writer_asks_again_for_an_abstract_note_and_locks_a_concrete_one(tmp_path):
    rt = type('R', (), dict(root=tmp_path, guard=lambda self: None))()
    source = tmp_path/'positions/lr-b1-L-a2/actor/iter_01'
    source.mkdir(parents=True)
    (source/'program.py').write_text('shapes = [64, 128, 192, 256, 320, 640, 1344, 2048]\nwidth = 8\n')
    (source/'trace.txt').write_text('cost 4.21e7 pad_ratio 0.0412 p95 1.83e5\n')
    abstract = json.dumps(dict(note='Group requests by shape and check the cost model.'))
    concrete = json.dumps(dict(note='Use `shapes = [64, 128, 192, 256, 320, 640, 1344, 2048]`; the source saw cost 4.21e7 '
                                    'and pad_ratio 0.0412.'))
    replies = iter([abstract, concrete])
    note = writer.write_note(rt, 'lr-b1-L', 'lr-b1-L-a2', ask=lambda runtime, group, evidence: (next(replies), {}, 'req'))
    lock = p.read(tmp_path/'notes/lr-b1-L/NOTE_LOCK.json')
    assert 'not concrete' in p.read(tmp_path/'notes/lr-b1-L/writer/1/NOTE_REJECTED.json')['reason']
    assert note['writer_replies'] == 2 and note['source'] == 'lr-b1-L-a2' and lock['markers']
    assert writer.write_note(rt, 'lr-b1-R', 'lr-b1-L-a2', ask=lambda *a: (json.dumps(dict(note='')), {}, 'r')) is None


def test_position_requests_run_at_medium_and_stops_are_refused_before_900_s(tmp_path):
    clock, http = Clock(), Bodies([ReplyStream([call('stop', dict(reason='r'))]), ReplyStream([call('program', PROGRAM)])])
    token = ROUTE.set(dict(lane='lr-b1-L-a1', phase='assessment', position='lr-b1-L-a1', framework_role='target'))
    try:
        luna = persist.Luna(run_id='offline-cpa', line='opus', budget_usd=2, max_requests=40, max_tokens=30_000_000,
                            max_seconds=9000, ledger_path=tmp_path/'luna.sqlite', profile=p.HERE/'luna-cpa.toml', http=http,
                            output=tmp_path/'luna', clock=clock, sleep=clock.sleep, recoveries=tmp_path/'R.jsonl',
                            stops=tmp_path/'S.jsonl', stop_refusals=tmp_path/'SR.jsonl')
        luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))
    finally:
        ROUTE.reset(token)
    assert http.bodies[0]['reasoning']['effort'] == 'medium' and jsonl(tmp_path/'SR.jsonl')[0]['limit_seconds'] == 1800


def test_the_review_names_no_score_file_and_the_launch_needs_this_family():
    text = Path(review.__file__).read_text()
    assert 'RESULT.json' not in text and 'SCORE.json' not in text and "'grading'" not in text
    auth = dict(approved_by_user=True, run_family='opus-live-round', user_approval_text='x')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    with pytest.raises(RuntimeError, match='No approval'):
        runner.validate_approval(dict(auth, run_family='opus-mjcf-timing'), clean)


def test_review_then_analysis_on_two_scripted_blocks(tmp_path, monkeypatch):
    from . import analyze
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path); monkeypatch.setattr(p, 'OUTPUT', tmp_path/'opus-live-round1')
    monkeypatch.setattr(p, 'BLOCKS', 2); monkeypatch.setattr(p, 'BLOCKS_MIN', 2)
    rt = fixture(tmp_path/'opus-live-round1')
    def grade(runtime, row, positions):
        claim(runtime.root/'positions'/row['id']/'RESULT.json', dict(reward=int(row['k'] != 1)))
    try:
        result = campaign.run(rt, images=IMAGES, actor=Scripted(rt, PLAN), rows=p.block_rows(1)+p.block_rows(2),
                              grade=grade, write=lambda r, g, s: material(group=g, source=s), stagger=.01, tick=.01,
                              block_worst=60)
    finally:
        rt.close()
    assert campaign.accounted(result)
    claim(p.OUTPUT/'TERMINAL.json', dict(synthetic=True))
    locked = review.lock('synthetic review')
    assert locked['summary']['L']['groups'] == 2 and locked['summary']['R']['delivered_mid_run'] == 0
    calls = {'luna': [dict(position=r['id'], state='known', tokens=1000*(9-r['k']) if r['arm'] == 'R' else 1000, usd=.001,
                           reserved=0) for r in p.positions()]+[dict(position='writer-lr-b1-L', state='known', tokens=500,
                                                                    usd=.001, reserved=0)],
             'haiku': []}
    monkeypatch.setattr(analyze, 'ledger', lambda attempts: calls)
    out = analyze.analyze()
    assert len(out['blocks']) == 2 and not out['left_out']
    assert out['blocks'][0]['L']['successes'] == 7 and out['blocks'][0]['L']['writer_tokens'] == 500
    assert out['primary']['reading'] in p.READINGS and out['per_arm']['R']['got_note_at_start'] == '8/8'

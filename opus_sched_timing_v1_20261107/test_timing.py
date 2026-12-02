import json
import threading
import time
from pathlib import Path
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, campaign, persist, review, runner, notes, shapes, positions as arm_positions, runtime as new_runtime
from opus_hard_screen_v7_20261104.test_screen import ScreenFixtureRuntime, jsonl
from opus_hard_screen_v7_20261104.test_rules import Bodies, Clock, ReplyStream, call
from opus_static_value_20261102.test_lifecycle import fixture_archive
from rsi_share_v33 import lanes
from rsi_share_v33.client import ROUTE
from llm.client import install_transport
from model_providers_v2 import responses
from model_providers_v2.native_tools import definitions

TASKS = {p.SCHED: dict(instruction='Run a public process check.', actor_seconds=10)}
IMAGES = {p.SCHED: 'synthetic-sched'}
PROGRAM = dict(language='bash', code='true', timeout_s=30, why='check', interpreter='bash', expect='x')


def material(text='shapes 64, 128, 192, 256, 320, 640, 1344, 2048'):
    import hashlib
    return dict(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), frozen_at=time.time()-1)


NOTE = material()
MATERIALS = {(p.SCHED, a): NOTE for a in p.DELAYS}


def fixture(root):
    rt = ScreenFixtureRuntime(root)
    rt.deadline = time.time()+p.WORK_SECONDS
    rt.resources.__class__ = new_runtime.Resources
    rt.verifier = threading.BoundedSemaphore(6)
    return rt


# ---- plan and rules ----------------------------------------------------------------------------------------------------

def test_forty_blocks_of_four_arms_in_rotating_orders():
    rows = p.positions()
    assert len(rows) == 160 and len({r['id'] for r in rows}) == 160 and len({r['seed_label'] for r in rows}) == 160
    for i in range(1, p.BLOCKS+1):
        assert sorted(r['arm'] for r in rows if r['block'] == i) == sorted(p.ARMS)
    firsts = [rows[4*i]['arm'] for i in range(p.BLOCKS)]
    assert all(firsts.count(a) == p.BLOCKS//4 for a in p.ARMS)
    assert p.split('sched-b40-D600-r2') == (p.SCHED, 40, 'D600') and p.split('sched-p1-M') == (None, None, None)
    assert p.effort_of('sched-b3-N') == 'medium' and p.effort_of('writer-sched') is None and p.limit_of('sched-b1-D0') == 1800


def test_the_lock_and_the_locked_note():
    assert p.read(p.HERE/'LOCK.json') == json.loads(json.dumps(p.lock()))
    assert p.sha(p.NOTE_RUN/'notes/sched/NOTE.json') == p.NOTE_FILE_SHA256
    note = p.read(p.NOTE_RUN/'notes/sched/NOTE.json')
    assert note['sha256'] == p.NOTE_TEXT_SHA256 and shapes.present(shapes.MARKER, note['text'])
    assert 'ceiling_usd = 100000.0' in (p.HERE/'luna-cpa.toml').read_text()


def test_holm_and_the_readings():
    late = [(1, 0)]*9+[(1, 1)]*12+[(0, 0)]*9
    cost = [(1, 0)]*9+[(1, 1)]*21
    out = p.judge(dict(late_still_helps=late, lateness_costs=cost))
    assert out['reading'] == 'late_helps_but_costs'
    flat = [(1, 1)]*25+[(1, 0)]+[(0, 1)]+[(0, 0)]*3
    assert p.judge(dict(late_still_helps=late, lateness_costs=flat))['reading'] == 'late_nearly_as_good'
    assert p.judge(dict(late_still_helps=flat, lateness_costs=cost))['reading'] == 'late_loses_most'
    # Holm: the smaller p must pass at 0.025; one at 0.04 alone does not pass
    weak = [(1, 0)]*5+[(1, 1)]*25
    assert round(p.sign_p(5, 0), 4) == .0312 and p.judge(dict(late_still_helps=weak, lateness_costs=weak))['reading'] == 'unclear'
    assert p.judge(dict(late_still_helps=late[:20], lateness_costs=cost))['reading'] == 'incomplete'
    no_room = [(1, 1)]*27+[(1, 0)]*3
    assert p.judge(dict(late_still_helps=no_room, lateness_costs=cost))['comparisons']['late_still_helps']['verdict'] == 'no_room'


def test_a_later_attempt_replaces_only_cut_off_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path); monkeypatch.setattr(p, 'ATTEMPT', 2)
    root = tmp_path/'opus-sched-timing1/positions'
    for name, files in (('sched-b1-D0', ('RESULT.json',)), ('sched-b1-D300', ()), ('sched-b1-N', ('INTERRUPTED_UNKNOWN.json',))):
        (root/name).mkdir(parents=True)
        for f in ('START.json',)+files:
            (root/name/f).write_text('{}')
    rows = {r['id'] for r in p.remaining()}
    assert 'sched-b1-D300-r2' in rows and not {'sched-b1-D0', 'sched-b1-D300', 'sched-b1-N'} & rows and len(rows) == 160-3+1


# ---- timed delivery ----------------------------------------------------------------------------------------------------

class Ticks:
    def __init__(self, *values): self.values = list(values)
    def __call__(self): return self.values.pop(0)


@pytest.mark.parametrize('arm,ticks,sent_at', [('D0', (100., 150.), 1), ('D300', (100., 350., 420., 500.), 3),
                                               ('D600', (100., 650.), None), ('N', (100., 900.), None)])
def test_the_note_goes_on_the_first_request_at_or_after_its_delay(tmp_path, arm, ticks, sent_at):
    note = dict(NOTE, frozen_at=0.) if arm in p.DELAYS else None     # the fake clock starts at 100 s
    d = arm_positions.TimedDelivery(p.row_of(1, arm), tmp_path, note, started=100., clock=Ticks(*ticks))
    out = [d.inject(f'obs{i}') for i in range(len(ticks))]
    for i, text in enumerate(out, 1):
        assert (p.DELIVERY_HEADER in text) == (i == sent_at)
    entries = jsonl(tmp_path/'DELIVERY.jsonl')
    assert [e['first_injection'] for e in entries] == [i == sent_at for i in range(1, len(ticks)+1)]
    assert (tmp_path/'DELIVERED.json').exists() == (sent_at is not None)


def test_the_lock_accepts_a_late_delivery_and_rejects_an_early_one(tmp_path):
    actor = type('A', (), dict(materials=MATERIALS))()
    rt = type('R', (), dict(root=tmp_path))()
    def make(name, entries, delivered):
        root = tmp_path/'positions'/name
        root.mkdir(parents=True)
        (root/'PUBLIC_LOCK.json').write_text(json.dumps(dict(scores_read=False, public_artifacts={})))
        (root/'DELIVERY.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in entries))
        (root/'candidate').mkdir(); (root/'candidate/BEFORE_GRADING.json').write_text('{}')
        if delivered: (root/'DELIVERED.json').write_text('{}')
    h = NOTE['sha256']
    make('sched-b1-D300', [dict(elapsed_seconds=10, visible_note_hashes=[], first_injection=False),
                           dict(elapsed_seconds=310, visible_note_hashes=[h], first_injection=True),
                           dict(elapsed_seconds=330, visible_note_hashes=[h], first_injection=False)], True)
    import opus_sched_timing_v1_20261107.campaign as c
    original = c.unresolved
    c.unresolved = lambda runtime: []
    try:
        assert c.lock_position(rt, p.row_of(1, 'D300'), actor)['note_delivered'] is True
        make('sched-b2-D300', [dict(elapsed_seconds=200, visible_note_hashes=[h], first_injection=True)], True)
        with pytest.raises(RuntimeError, match='not delivered consistently'):
            c.lock_position(rt, p.row_of(2, 'D300'), actor)
        make('sched-b3-D600', [dict(elapsed_seconds=10, visible_note_hashes=[], first_injection=False)], False)
        assert c.lock_position(rt, p.row_of(3, 'D600'), actor)['note_delivered'] is False
        make('sched-b4-D600', [dict(elapsed_seconds=700, visible_note_hashes=[], first_injection=False)], False)
        with pytest.raises(RuntimeError, match='not delivered consistently'):
            c.lock_position(rt, p.row_of(4, 'D600'), actor)
    finally:
        c.unresolved = original


def test_position_requests_run_at_medium(tmp_path):
    clock, http = Clock(), Bodies([ReplyStream([call('program', PROGRAM)])])
    token = ROUTE.set(dict(lane='sched-b1-D300', phase='assessment', position='sched-b1-D300', framework_role='target'))
    try:
        luna = persist.Luna(run_id='offline-cpa', line='opus', budget_usd=2, max_requests=40, max_tokens=30_000_000,
                            max_seconds=9000, ledger_path=tmp_path/'luna.sqlite', profile=p.HERE/'luna-cpa.toml', http=http,
                            output=tmp_path/'luna', clock=clock, sleep=clock.sleep, recoveries=tmp_path/'R.jsonl',
                            stops=tmp_path/'S.jsonl', stop_refusals=tmp_path/'SR.jsonl')
        luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))
    finally:
        ROUTE.reset(token)
    assert http.bodies[0]['reasoning']['effort'] == 'medium'


# ---- campaign, note copy, review -----------------------------------------------------------------------------------------

def test_four_run_at_once_and_every_position_is_accounted(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-sched-timing1')
    def grade(runtime, row, actor):
        (runtime.root/'positions'/row['id']/'RESULT.json').write_text(json.dumps(dict(reward=1)))
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=arm_positions.NotePositions(rt, TASKS, IMAGES, MATERIALS, archive=fixture_archive),
                              rows=p.positions()[:16], grade=grade, stagger=.005, tick=.005)
    finally:
        rt.close(); install_transport(None)
    assert campaign.accounted(result) and len(result['completed']) == 16


def test_the_note_is_copied_byte_for_byte(tmp_path):
    rt = type('R', (), dict(root=tmp_path))()
    note = notes.copy_note(rt)
    assert p.sha(tmp_path/'notes/sched/NOTE.json') == p.NOTE_FILE_SHA256 and note['sha256'] == p.NOTE_TEXT_SHA256
    assert p.read(tmp_path/'NOTES_LOCKED.json')['writer_requests'] == 0


def test_shapes_count_only_in_programs_written_after_delivery(tmp_path):
    folder = tmp_path/'sched-b1-D300'
    for n, (epoch, code) in enumerate([(10., 'print(1)'), (400., 'R=[64,128,192,256,320,640,1344,2048]')], 1):
        (folder/'actor'/f'iter_{n:02d}').mkdir(parents=True)
        (folder/'actor'/f'iter_{n:02d}'/'program.py').write_text(code)
        with (folder/'DECISIONS.jsonl').open('a') as f:
            f.write(json.dumps(dict(kind='program', number=n, epoch=epoch))+'\n')
    assert shapes.uses_marker(folder, 300.) is True and shapes.uses_marker(folder, 500.) is False


def test_the_review_names_no_score_file_and_the_launch_needs_this_family():
    text = Path(review.__file__).read_text()+Path(shapes.__file__).read_text()
    assert 'RESULT.json' not in text and 'SCORE.json' not in text and "'grading'" not in text
    auth = dict(approved_by_user=True, run_family='opus-sched-timing', user_approval_text='x')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    with pytest.raises(RuntimeError, match='No approval'):
        runner.validate_approval(dict(auth, run_family='opus-sched-concrete'), clean)

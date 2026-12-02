import json
import threading
import time
from pathlib import Path
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, campaign, persist, review, runner, preflight, writer, positions as arm_positions, runtime as new_runtime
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


def material(text):
    import hashlib
    return dict(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), frozen_at=time.time()-1)


MATERIALS = {(p.SCHED, 'M'): material('shared shapes 64,128,192,256,320,640,1344,2048; widths 4 and 8')}


def fixture(root):
    rt = ScreenFixtureRuntime(root)
    rt.deadline = time.time()+p.WORK_SECONDS
    rt.resources.__class__ = new_runtime.Resources
    rt.verifier = threading.BoundedSemaphore(6)
    return rt


# ---- plan and rule -----------------------------------------------------------------------------------------------------

def test_twenty_four_pairs_alternating_first_arm_with_unique_ids_and_seeds():
    rows = p.positions()
    assert len(rows) == 48 and len({r['id'] for r in rows}) == 48 and len({r['seed_label'] for r in rows}) == 48
    assert {r['arm'] for r in rows} == {'N', 'M'} and {r['effort'] for r in rows} == {'medium'}
    assert [r['arm'] for r in rows[:4]] == ['N', 'M', 'M', 'N']


def test_efforts_limits_and_ceilings():
    assert p.split('sched-p24-M') == (p.SCHED, 24, 'M') and p.split('sched-p1-E') == (None, None, None)
    assert p.effort_of('sched-p3-N') == 'medium' and p.effort_of('writer-sched') == 'high' and p.effort_of('writer-mjcf') is None
    assert p.limit_of('sched-p3-N') == 1800 and p.limit_of('writer-sched') is None
    assert 'ceiling_usd = 100000.0' in (p.HERE/'luna-cpa.toml').read_text()
    assert 'ceiling_usd = 100.0' in (p.HERE/'haiku-5-5.toml').read_text()


def test_the_lock_and_sources_match():
    assert p.read(p.HERE/'LOCK.json') == json.loads(json.dumps(p.lock()))
    pinned = p.read(p.HERE/'SOURCES.json')
    assert pinned == json.loads(json.dumps(writer.pin_sources()))
    assert pinned['actor_status'] == 'done' and len(pinned['baseline_attempts']) == 23
    assert not any('opus-medium-note1/positions/sched-p' in a and a.endswith('-M') for a in pinned['baseline_attempts'])


def test_the_judgment():
    assert p.judge([(0, 1)]*8+[(1, 0)]*1+[(0, 0)]*6+[(1, 1)]*5)['verdict'] == 'pass'
    assert p.judge([(0, 1)]*7+[(1, 0)]*2+[(0, 0)]*6+[(1, 1)]*5)['verdict'] == 'fail'
    assert p.judge([(0, 1)]*6+[(1, 1)]*11)['verdict'] == 'incomplete'
    assert p.judge([(0, 1)]*4+[(1, 1)]*16)['verdict'] == 'no_room'
    assert p.judge([(1, 0)]*6+[(0, 0)]*14)['verdict'] == 'worse'
    assert round(p.power(24, .375, .733), 2) == .72 and round(p.power(24, .375, .85), 2) == .94


def test_a_later_attempt_replaces_only_cut_off_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path); monkeypatch.setattr(p, 'ATTEMPT', 2)
    root = tmp_path/'opus-sched-concrete1/positions'
    for name, files in (('sched-p1-N', ('RESULT.json',)), ('sched-p1-M', ()), ('sched-p2-M', ('INTERRUPTED_UNKNOWN.json',))):
        (root/name).mkdir(parents=True)
        for f in ('START.json',)+files:
            (root/name/f).write_text('{}')
    rows = {r['id'] for r in p.remaining()}
    assert 'sched-p1-M-r2' in rows and not {'sched-p1-N', 'sched-p1-M', 'sched-p2-M'} & rows and len(rows) == 48-3+1


# ---- client and delivery -------------------------------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path):
    made = []

    def make(replies, position):
        clock, http = Clock(), Bodies(replies)
        luna = persist.Luna(run_id='offline-cpa', line='opus', budget_usd=2, max_requests=40, max_tokens=30_000_000,
                            max_seconds=9000, ledger_path=tmp_path/'luna.sqlite', profile=p.HERE/'luna-cpa.toml', http=http,
                            output=tmp_path/'luna', clock=clock, sleep=clock.sleep, recoveries=tmp_path/'R.jsonl',
                            stops=tmp_path/'S.jsonl', stop_refusals=tmp_path/'SR.jsonl')
        made.append(ROUTE.set(dict(lane=position, phase='assessment', position=position, framework_role='target')))
        return luna, http, clock
    yield make
    for token in reversed(made):
        ROUTE.reset(token)


def test_position_requests_run_at_medium_and_early_stops_are_refused(client, tmp_path):
    luna, http, _ = client([ReplyStream([call('stop', dict(reason='r'))]), ReplyStream([call('program', PROGRAM)])], 'sched-p2-M')
    luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))
    assert http.bodies[0]['reasoning']['effort'] == 'medium' and len(http.bodies) == 2
    assert jsonl(tmp_path/'SR.jsonl')[0]['limit_seconds'] == 1800


def test_m_gets_the_note_once_and_n_nothing(tmp_path):
    m = arm_positions.ArmDelivery(p.row_of(1, 'M'), tmp_path/'m', MATERIALS[(p.SCHED, 'M')])
    assert m.inject('task') == 'task\n\n'+p.DELIVERY_HEADER+'\n'+MATERIALS[(p.SCHED, 'M')]['text'] and m.inject('next') == 'next'
    n = arm_positions.ArmDelivery(p.row_of(1, 'N'), tmp_path/'n', None)
    assert n.inject('task') == 'task'
    with pytest.raises(ValueError, match='Arms are N and M'):
        arm_positions.NotePositions(None, {}, {}, {})(p.row_of(1, 'E'))


# ---- campaign and grading ----------------------------------------------------------------------------------------------

def test_four_run_at_once_and_every_position_is_accounted(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-sched-concrete1')
    state = dict(active=0, peak=0); guard = threading.Lock()

    class Tracked(arm_positions.NotePositions):
        def __call__(self, row):
            with guard:
                state['active'] += 1; state['peak'] = max(state['peak'], state['active'])
            try:
                time.sleep(.03)
                return super().__call__(row)
            finally:
                with guard:
                    state['active'] -= 1

    def grade(runtime, row, actor):
        (runtime.root/'positions'/row['id']/'RESULT.json').write_text(json.dumps(dict(reward=1)))
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=Tracked(rt, TASKS, IMAGES, MATERIALS, archive=fixture_archive),
                              rows=p.positions(), grade=grade, stagger=.005, tick=.005)
    finally:
        rt.close(); install_transport(None)
    assert state['peak'] == 4 and campaign.accounted(result) and len(result['completed']) == 48


def test_the_second_grading_runs_with_nothing_removed_under_the_one_lock(tmp_path, monkeypatch):
    rt = fixture(tmp_path)
    row = p.row_of(1, 'N')
    (tmp_path/'position_locks'/row['id']).mkdir(parents=True)
    (tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json').write_text(json.dumps(dict(scores_read=False)))
    (tmp_path/'positions'/row['id']).mkdir(parents=True)
    (tmp_path/'positions'/row['id']/'PUBLIC_LOCK.json').write_text('{}')
    calls = []

    class VM:
        def run_script(self, *a, **k):
            calls.append('script')
    actor = type('A', (), dict(vms={row['id']: VM()}))()
    def grade(vm, root, lock, spec):
        assert campaign.GRADE_LOCK.locked()
        calls.append(Path(root).name)
        return dict(rewards=dict(reward=0))
    monkeypatch.setattr(campaign.tb2, 'grade', grade)
    assert campaign.native_grade(rt, row, actor) == 0
    assert calls == ['grading', 'grading2']
    assert p.read(tmp_path/'positions'/row['id']/'RESULT2.json')['reward'] == 0
    rt.close()


def test_the_reverse_check_needs_both_gradings_of_every_candidate_at_zero(tmp_path):
    class Factory:
        def __init__(self): self.closed = False
        def create(self, image, role): return type('V', (), dict(run_script=lambda self, *a, **k: type('O', (), dict(exit_code=0))()))()
        def close(self): self.closed = True
    rt = type('R', (), dict(root=tmp_path, factory=lambda self, name, task=None: Factory()))()
    seen = []
    def good(vm, root, lock, spec):
        seen.append(Path(root).name); return dict(rewards=dict(reward=0))
    rows = preflight.reverse_check(rt, IMAGES, good)
    assert len(rows) == 2 and all(r['rewards'] == [0, 0] for r in rows) and seen.count('grading2') == 2
    def second_fails(vm, root, lock, spec):
        if Path(root).name == 'grading2':
            raise RuntimeError('Failed to download verifier directory')
        return dict(rewards=dict(reward=0))
    (tmp_path/'REVERSE_CHECK.json').unlink()
    for f in (tmp_path/'reverse').rglob('*.json'): f.unlink()
    with pytest.raises(RuntimeError, match='did not give 0'):
        preflight.reverse_check(rt, IMAGES, second_fails)


# ---- writer and review ---------------------------------------------------------------------------------------------------

def test_an_abstract_note_is_sent_back_and_a_concrete_one_locked(tmp_path):
    rt = type('R', (), dict(root=tmp_path, guard=lambda self: None))()
    abstract = json.dumps(dict(note='Group requests by prompt-size representatives and generation-length bands.'))
    concrete = json.dumps(dict(note='Shared seq shapes (64, 128, 192, 256, 320, 640, 1344, 2048); generation width 4 for bucket 1 '
                                    'and 8 for bucket 2; check with CostModel(64).plan_metrics. Finer widths raised sequential time.'))
    replies = iter([abstract, concrete])
    note = writer.write_note(rt, ask=lambda runtime, evidence: (next(replies), {}, 'req'))
    lock = p.read(tmp_path/'notes/sched/NOTE_LOCK.json')
    assert 'not concrete' in p.read(tmp_path/'notes/sched/writer/1/NOTE_REJECTED.json')['reason']
    assert lock['writer_replies'] == 2 and len(lock['source_numbers_in_note']) >= p.CONCRETE_NUMBERS_MIN and note['concrete']
    assert lock['markers'] and lock['note_sha256'] == note['sha256']


def test_the_review_names_no_score_file_and_the_launch_needs_this_family():
    text = Path(review.__file__).read_text()
    assert 'RESULT.json' not in text and 'SCORE.json' not in text and "'grading'" not in text
    auth = dict(approved_by_user=True, run_family='opus-sched-concrete', user_approval_text='x')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    with pytest.raises(RuntimeError, match='open request'):
        runner.validate_approval(auth, dict(clean, luna=dict(own_calls=0, unresolved=[dict(id='r')])))
    with pytest.raises(RuntimeError, match='No approval'):
        runner.validate_approval(dict(auth, run_family='opus-medium-note'), clean)

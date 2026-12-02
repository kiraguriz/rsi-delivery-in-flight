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

TASKS = {t: dict(instruction='Run a public process check for '+t+'.', actor_seconds=10) for t in p.TASKS}
IMAGES = {t: 'synthetic-'+t for t in p.TASKS}
PROGRAM = dict(language='bash', code='true', timeout_s=30, why='check', interpreter='bash', expect='x')


def material(text):
    import hashlib
    return dict(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), frozen_at=time.time()-1)


MATERIALS = {(p.SCHED, 'M'): material('sched note'), (p.MJCF, 'M'): material('mjcf note'), (p.SCHED, 'E'): material(p.ENCOURAGEMENT)}


def fixture(root):
    rt = ScreenFixtureRuntime(root)
    rt.deadline = time.time()+p.WORK_SECONDS
    rt.resources.__class__ = new_runtime.Resources
    rt.verifier = threading.BoundedSemaphore(6)
    return rt


# ---- plan and rules ----------------------------------------------------------------------------------------------------

def test_stage_one_has_eight_scheduler_triplets_and_eight_mjcf_pairs_and_stage_two_eight_scheduler_pairs():
    one, two = p.stage1(), p.stage2()
    assert len(one) == 40 and len(two) == 16 and len({r['id'] for r in one+two}) == 56
    assert len({r['seed_label'] for r in one+two}) == 56 and {r['effort'] for r in one+two} == {'medium'}
    assert sorted(r['arm'] for r in one if r['task'] == p.SCHED) == ['E']*8+['M']*8+['N']*8
    assert sorted(r['arm'] for r in one if r['task'] == p.MJCF) == ['M']*8+['N']*8
    assert {r['arm'] for r in two} == {'N', 'M'} and {r['task'] for r in two} == {p.SCHED} and {r['pair'] for r in two} == set(range(9, 17))
    firsts = [r['arm'] for r in one if r['task'] == p.SCHED][::3]
    assert firsts.count('N') >= 2 and firsts.count('M') >= 2 and firsts.count('E') >= 2


def test_ids_split_back_and_efforts_are_medium_for_positions_and_high_only_for_the_writers():
    assert p.split('sched-p3-E') == (p.SCHED, 3, 'E') and p.split('mjcf-p12-M-r2') == (p.MJCF, 12, 'M')
    assert p.split('tune-mjcf-medium-1') == (None, None, None)
    assert p.effort_of('mjcf-p1-N') == 'medium' and p.effort_of('effort-gate-medium') == 'medium'
    assert p.effort_of('writer-sched') == 'high' and p.effort_of('writer-mjcf') == 'high'
    assert p.effort_of('writer-other') is None and p.effort_of(None) is None and p.effort_of('technical-native') is None
    assert p.limit_of('sched-p1-N') == 1800 and p.limit_of('mjcf-p1-N') == 900 and p.limit_of('writer-sched') is None


def test_luna_has_no_ceiling_and_haiku_keeps_its_own():
    assert 'ceiling_usd = 100000.0' in (p.HERE/'luna-cpa.toml').read_text()
    assert 'ceiling_usd = 100.0' in (p.HERE/'haiku-5-5.toml').read_text()


def test_tasks_are_outside_the_shared_exclusions():
    excluded = p.read(p.ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json')
    assert not (set(excluded['security']['tasks']) | set(excluded['bio']['tasks'])) & set(p.TASKS)


def test_the_lock_matches_the_protocol_and_the_sources_match_the_public_records():
    assert p.read(p.HERE/'LOCK.json') == json.loads(json.dumps(p.lock()))
    assert p.read(p.HERE/'SOURCES.json') == json.loads(json.dumps(writer.pin_sources()))
    for name in p.TASKS:
        assert p.read(p.HERE/'SOURCES.json')[name]['actor_status'] == 'done'
        assert len(p.read(p.HERE/'SOURCES.json')[name]['baseline_attempts']) == 7


@pytest.mark.parametrize('rewards,decision', [([1]*8, 'not_medium'), ([0]*8, 'not_medium'), ([1, 0]+[0]*6, 'continue'),
    ([1]*7+[0], 'continue'), ([None, None, None, 1, 0, 0, 0, 0], 'incomplete'), ([None, None, 1, 1, 1, 1, 1, 1], 'not_medium'),
    ([None, None, 1, 0, 1, 1, 1, 1], 'continue')])
def test_the_gate(rewards, decision):
    assert p.gate_decision(rewards)['decision'] == decision


def test_scheduler_judgment():
    pairs = [(0, 1)]*6+[(0, 0)]*6+[(1, 1)]*4
    assert p.judge_sched(pairs)['verdict'] == 'pass'
    assert p.judge_sched([(0, 1)]*4+[(1, 1)]*12)['verdict'] == 'no_room'
    assert p.judge_sched([(0, 1)]*6+[(0, 0)]*5)['verdict'] == 'incomplete'
    assert p.judge_sched([(1, 0)]*6+[(0, 0)]*10)['verdict'] == 'worse'
    assert p.judge_sched([(0, 1)]*4+[(1, 0)]*2+[(0, 0)]*10)['verdict'] == 'fail'


def test_mjcf_judgment_uses_the_limit_for_a_missing_check_and_every_condition():
    def pair(n, m, nr=1, mr=1):
        return dict(n_check=n, m_check=m, n_reward=nr, m_reward=mr)
    good = [pair(440, 150)]*6+[pair(None, 200), pair(300, 350)]
    out = p.judge_mjcf(good, 900)
    assert out['verdict'] == 'pass' and out['m_earlier'] == 7 and out['ratio'] <= .5
    assert p.judge_mjcf([pair(440, 150)]*5, 900)['verdict'] == 'incomplete'
    assert p.judge_mjcf([pair(440, 300)]*8, 900)['verdict'] == 'fail'
    assert p.judge_mjcf([pair(440, 150, 1, 0)]*2+[pair(440, 150)]*6, 900)['conditions']['success'] is False
    assert p.judge_mjcf([pair(440, 150, 1, 0)]+[pair(440, 150)]*7, 900)['conditions']['success'] is True


def test_e_is_read_only_after_a_scheduler_pass():
    t = [(0, 1, 1)]*5+[(0, 0, 0)]*3
    assert p.judge_e(t, 'fail')['reading'] == 'not_read'
    assert p.judge_e(t, 'pass')['reading'] == 'persistence'
    assert p.judge_e([(0, 1, 0)]*5+[(0, 0, 0)]*3, 'pass')['reading'] == 'content'
    assert p.judge_e([(0, 1, 0)]*2+[(0, 1, 1)]*3+[(0, 0, 0)]*3, 'pass')['reading'] == 'unclear'


def test_a_later_attempt_replaces_only_cut_off_positions_and_adds_stage_two_after_a_continue_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path); monkeypatch.setattr(p, 'ATTEMPT', 2)
    root = tmp_path/'opus-medium-note1'
    def position(name, *files):
        (root/'positions'/name).mkdir(parents=True)
        for f in ('START.json',)+files:
            (root/'positions'/name/f).write_text('{}')
    position('sched-p1-N', 'RESULT.json'); position('sched-p1-M'); position('sched-p1-E', 'INTERRUPTED_UNKNOWN.json')
    rows = {r['id'] for r in p.remaining()}
    assert 'sched-p1-N' not in rows and 'sched-p1-E' not in rows and 'sched-p1-M' not in rows and 'sched-p1-M-r2' in rows
    assert len(rows) == 40-3+1 and not any(p.split(r)[1] > 8 for r in rows)
    (root/'GATE.json').write_text(json.dumps(dict(decision='continue')))
    assert len(p.remaining()) == 40-3+1+16


# ---- clients -----------------------------------------------------------------------------------------------------------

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


def turn(luna):
    return luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))


@pytest.mark.parametrize('position,effort', [('sched-p1-E', 'medium'), ('mjcf-p4-M', 'medium')])
def test_each_position_request_runs_at_medium(client, position, effort):
    luna, http, _ = client([ReplyStream([call('program', PROGRAM)])], position)
    turn(luna)
    assert http.bodies[0]['reasoning'] == dict(effort=effort, context='all_turns')


def test_an_early_stop_is_refused_at_half_the_tasks_limit(client, tmp_path):
    luna, http, _ = client([ReplyStream([call('stop', dict(reason='r'))]), ReplyStream([call('program', PROGRAM)])], 'sched-p2-N')
    turn(luna)
    assert len(http.bodies) == 2 and jsonl(tmp_path/'SR.jsonl')[0]['limit_seconds'] == 1800


# ---- delivery ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('arm,expected', [('N', None), ('M', 'sched note'), ('E', p.ENCOURAGEMENT)])
def test_each_arm_gets_only_its_material_and_only_on_the_first_request(tmp_path, arm, expected):
    row = p.row_of(p.SCHED, 1, arm, 1)
    d = arm_positions.ArmDelivery(row, tmp_path, MATERIALS.get((p.SCHED, arm)) if arm != 'N' else None)
    first, second = d.inject('task'), d.inject('next')
    if expected is None:
        assert first == 'task'
    else:
        assert first == 'task\n\n'+p.DELIVERY_HEADER+'\n'+expected
    assert second == 'next'
    with pytest.raises(ValueError):
        arm_positions.ArmDelivery(row, tmp_path, None if arm != 'N' else MATERIALS[(p.SCHED, 'M')])


# ---- the campaign on the fixture ---------------------------------------------------------------------------------------

def run_campaign(rt, rows, rewards=lambda row: 1, **kw):
    state = dict(active=0, peak=0)
    guard = threading.Lock()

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
        (runtime.root/'positions'/row['id']/'RESULT.json').write_text(json.dumps(dict(reward=rewards(row))))
    install_transport(lanes.Router())
    try:
        actor = Tracked(rt, TASKS, IMAGES, MATERIALS, archive=fixture_archive)
        return campaign.run(rt, images=IMAGES, actor=actor, rows=rows, grade=grade, stagger=.005, tick=.005, **kw), state
    finally:
        rt.close(); install_transport(None)


def test_stage_one_runs_four_at_once_and_a_continue_gate_adds_stage_two(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-medium-note1')
    rewards = lambda row: 0 if row['task'] == p.SCHED and row['arm'] == 'N' and row['pair'] in (1, 2) else 1
    result, state = run_campaign(rt, p.stage1(), rewards)
    assert state['peak'] == 4 and campaign.accounted(result)
    assert result['gate']['decision'] == 'continue' and len(result['rows']) == 56 and len(result['completed']) == 56
    assert p.read(tmp_path/'opus-medium-note1/GATE.json')['successes'] == 6


def test_a_not_medium_gate_adds_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path)
    rt = fixture(tmp_path/'opus-medium-note1')
    result, _ = run_campaign(rt, p.stage1())
    assert result['gate']['decision'] == 'not_medium' and len(result['rows']) == 40 and campaign.accounted(result)


def test_the_lock_checks_the_arm_material(tmp_path):
    root = tmp_path/'positions'/'mjcf-p1-M'
    root.mkdir(parents=True)
    (root/'PUBLIC_LOCK.json').write_text(json.dumps(dict(scores_read=False, public_artifacts={})))
    (root/'DELIVERY.jsonl').write_text(json.dumps(dict(visible_note_hashes=[], first_injection=False))+'\n')
    rt = type('R', (), dict(root=tmp_path))()
    actor = type('A', (), dict(materials=MATERIALS))()
    with pytest.raises(RuntimeError, match='not delivered'):
        campaign.lock_position(rt, p.row_of(p.MJCF, 1, 'M', 1), actor)


def test_grading_twice_under_one_lock_and_a_failed_second_grading_is_only_recorded(tmp_path, monkeypatch):
    rt = fixture(tmp_path)
    row = p.row_of(p.MJCF, 1, 'N', 1)
    (tmp_path/'position_locks'/row['id']).mkdir(parents=True)
    (tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json').write_text(json.dumps(dict(scores_read=False)))
    (tmp_path/'positions'/row['id']).mkdir(parents=True)
    (tmp_path/'positions'/row['id']/'PUBLIC_LOCK.json').write_text('{}')
    calls = []

    class VM:
        def run_script(self, *a, **k):
            calls.append('clean')
    actor = type('A', (), dict(vms={row['id']: VM()}))()
    def grade(vm, root, lock, spec):
        calls.append(Path(root).name)
        if Path(root).name == 'grading2':
            raise RuntimeError('second failed')
        assert campaign.GRADE_LOCK.locked()
        return dict(rewards=dict(reward=1))
    monkeypatch.setattr(campaign.tb2, 'grade', grade)
    assert campaign.native_grade(rt, row, actor) == 1
    assert calls == ['grading', 'clean', 'grading2']
    assert p.read(tmp_path/'positions'/row['id']/'RESULT.json')['reward'] == 1
    assert (tmp_path/'positions'/row['id']/'GRADE2_FAILED.json').exists()
    rt.close()


# ---- reverse check, writer, review ---------------------------------------------------------------------------------------

def test_the_reverse_check_stops_on_a_wrong_candidate_that_scores(tmp_path, monkeypatch):
    seen = []
    def one(runtime, name, label, command, image, grade):
        seen.append((name, label))
        return dict(passed=not (name == p.MJCF and label == 'reference_copy'))
    monkeypatch.setattr(preflight, 'reverse_one', one)
    rt = type('R', (), dict(root=tmp_path))()
    with pytest.raises(RuntimeError, match='did not give 0'):
        preflight.reverse_check(rt, IMAGES)
    assert len(seen) == 4 and p.read(tmp_path/'REVERSE_CHECK.json')['passed'] is False


def test_the_writer_locks_a_note_with_markers_and_answer_reuse(tmp_path):
    rt = type('R', (), dict(root=tmp_path, guard=lambda self: None))()
    replies = iter(['not json', json.dumps(dict(note='Set `<option timestep="0.004"/>` and check with /app/eval.py; 3, 5, 9.'))])
    note = writer.write_note(rt, p.MJCF, ask=lambda runtime, evidence, name: (next(replies), {}, 'req'))
    lock = p.read(tmp_path/'notes/mjcf/NOTE_LOCK.json')
    assert note['sha256'] == lock['note_sha256'] and lock['writer_replies'] == 2 and lock['markers']
    assert (tmp_path/'notes/mjcf/writer/1/NOTE_REJECTED.json').exists()


def test_the_review_names_no_score_file():
    text = Path(review.__file__).read_text()
    assert 'RESULT.json' not in text and 'SCORE.json' not in text and "'grading'" not in text


def test_an_open_request_or_a_used_identity_stops_the_launch():
    auth = dict(approved_by_user=True, run_family='opus-medium-note', user_approval_text='x')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    with pytest.raises(RuntimeError, match='open request'):
        runner.validate_approval(auth, dict(clean, luna=dict(own_calls=0, unresolved=[dict(id='r')])))
    with pytest.raises(RuntimeError, match='No approval'):
        runner.validate_approval(dict(auth, run_family='opus-effort-screen'), clean)

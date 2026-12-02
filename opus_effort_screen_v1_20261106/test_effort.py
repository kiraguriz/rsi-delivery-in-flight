import json
import threading
import time
from pathlib import Path
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, campaign, persist, review, analyze, runner, technical, archive, runtime as new_runtime, pressure as new_pressure
from opus_hard_screen_v7_20261104.positions import ScreenPositions
from opus_hard_screen_v7_20261104.test_screen import ScreenFixtureRuntime, jsonl
from opus_hard_screen_v7_20261104.test_rules import Bodies, Clock, ReplyStream, call
from opus_static_value_20261102.test_lifecycle import fixture_archive
from rsi_share_v33 import lanes, framework_patch, services
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.records import claim
from llm.client import install_transport
from model_providers_v2 import responses
from model_providers_v2.native_tools import definitions
from codex_cross_skill_v5_20261105 import qemu, protocol as qemu_protocol

TASKS = {t: dict(instruction='Run a public process check for '+t+'.', actor_seconds=10) for t in p.TASKS}
IMAGES = {t: 'synthetic-'+t for t in p.TASKS}
PROGRAM = dict(language='bash', code='true', timeout_s=30, why='check', interpreter='bash', expect='x')


def fixture(root):
    rt = ScreenFixtureRuntime(root)
    rt.deadline = time.time()+p.WORK_SECONDS
    rt.resources.__class__ = new_runtime.Resources   # the fixture's own leases stop at five
    rt.verifier = threading.BoundedSemaphore(6)
    return rt


def rows_for(*tasks, repeat=1):
    return [r for r in p.positions() if r['task'] in tasks and r['repeat'] == repeat]


# ---- plan --------------------------------------------------------------------------------------------------------------

def test_each_task_and_effort_gets_four_no_note_positions_with_unique_ids():
    rows = p.positions()
    assert len(rows) == len(p.TASKS)*2*4 and len({r['id'] for r in rows}) == len(rows) and len({r['seed_label'] for r in rows}) == len(rows)
    assert {r['arm'] for r in rows} == {'N'} and {r['effort'] for r in rows} == {'low', 'medium'}
    for t in p.TASKS:
        for e in p.EFFORTS:
            assert sorted(r['repeat'] for r in rows if r['task'] == t and r['effort'] == e) == [1, 2, 3, 4]
    first = [r['effort'] for r in rows[:2*len(p.TASKS)]][::2]
    assert first.count('low') in (len(p.TASKS)//2, len(p.TASKS)//2+1)


def test_tasks_are_outside_the_shared_exclusions_and_their_folders_are_read_only_inputs():
    excluded = p.read(p.ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json')
    assert not (set(excluded['security']['tasks']) | set(excluded['bio']['tasks'])) & set(p.TASKS)
    assert set(p.NAMED) == {'git-multibranch', 'nginx-request-logging', 'log-summary-date-ranges', 'multi-source-data-merger', 'tune-mjcf',
                            'sqlite-db-truncate', 'llm-inference-batching-scheduler', 'sparql-university', 'qemu-alpine-ssh'}
    assert set(p.HIGH_BASELINE) == set(p.TASKS)
    for t in p.TASKS:
        assert p.task(t)['instruction'].strip()
    assert not str(p.OUTPUT).startswith(str(p.BASE)) and not str(p.OUT_ROOT).startswith(str(p.BASE))


def test_position_ids_split_back_and_only_this_runs_positions_have_an_effort():
    assert p.split('fix-ocaml-gc-low-3') == ('fix-ocaml-gc', 'low', 3)
    assert p.split('winning-avg-corewars-1') == (None, None, None) and p.split('not-a-task-low-1') == (None, None, None)
    assert p.effort_of('qemu-startup-medium-1') == 'medium' and p.effort_of('effort-gate-low') == 'low'
    assert p.effort_of(None) is None and p.effort_of('technical-native') is None
    assert p.limit_of('bn-fit-modify-low-1') == 3600 and p.limit_of('nope') is None


def test_no_budget_field_can_stop_the_run_before_the_machine_does():
    assert p.LIMITS['budget_usd'] < 100000 and p.LIMITS['max_requests'] >= 1_000_000 and p.LIMITS['max_tokens'] >= 10**10
    for name in ('luna-cpa.toml', 'haiku-5-5.toml'):
        assert 'ceiling_usd = 100000.0' in (p.HERE/name).read_text()


# ---- the locked rule ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('scored,successes,cls', [(4, 0, 'too_hard'), (4, 1, 'in_range'), (4, 2, 'in_range'), (4, 3, 'in_range'), (4, 4, 'too_easy'),
                                                  (3, 1, 'in_range'), (3, 2, 'in_range'), (3, 3, 'too_easy'), (3, 0, 'too_hard'), (2, 1, 'not_judged'), (0, 0, 'not_judged')])
def test_a_cell_is_judged_only_with_three_scores_and_the_range_includes_both_ends(scored, successes, cls):
    assert p.cell_class(scored, successes) == cls


def test_two_tasks_in_one_level_are_needed_and_levels_are_never_pooled():
    two = {'low': {'a': (4, 1), 'b': (4, 3), 'c': (4, 4)}, 'medium': {'a': (4, 4)}}
    assert p.decision(two)['outcome'] == 'replace_corewars' and p.decision(two)['levels_passing'] == ['low']
    split_across = {'low': {'a': (4, 2), 'b': (4, 4)}, 'medium': {'a': (4, 4), 'b': (4, 2)}}
    assert p.decision(split_across)['outcome'] == 'close_high_timing_as_negative'
    assert p.decision(split_across)['in_range'] == {'low': ['a'], 'medium': ['b']}


def test_the_lock_file_says_what_the_user_asked():
    value = p.lock()
    json.dumps(value)
    assert '至少 2 个任务' in value['rule']['text'] and value['rule']['range']['inclusive'] and value['step_2_not_started'] and value['no_push']


# ---- effort ------------------------------------------------------------------------------------------------------------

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


@pytest.mark.parametrize('position,effort', [('sparql-university-low-1', 'low'), ('tune-mjcf-medium-2', 'medium')])
def test_each_request_carries_its_positions_effort(client, position, effort):
    luna, http, _ = client([ReplyStream([call('program', PROGRAM)])], position)
    turn(luna)
    assert http.bodies[0]['reasoning'] == dict(effort=effort, context='all_turns')


def test_a_request_outside_the_positions_never_falls_back_to_high(client):
    luna, http, _ = client([ReplyStream([call('program', PROGRAM)])], 'somewhere-else')
    with pytest.raises(ValueError, match='no effort'):
        turn(luna)
    assert http.bodies == []


def test_an_early_stop_is_still_refused_at_half_the_tasks_own_limit(client, tmp_path):
    position = 'sparql-university-low-1'
    luna, http, _ = client([ReplyStream([call('stop', dict(reason='r'))]), ReplyStream([call('program', PROGRAM)])], position)
    turn(luna)
    assert len(http.bodies) == 2 and http.bodies[1]['reasoning']['effort'] == 'low'
    refused = jsonl(tmp_path/'SR.jsonl')
    assert len(refused) == 1 and refused[0]['limit_seconds'] == 900


def test_the_clients_use_this_packages_profiles(tmp_path):
    luna, haiku, combined = persist.create_clients(tmp_path/'t', run_id='offline', limits=dict(budget_usd=500., max_requests=9, max_tokens=9_000_000),
        deadline=time.time()+1000, ledger_paths=dict(luna=tmp_path/'l.sqlite', haiku=tmp_path/'h.sqlite'))
    assert isinstance(luna, persist.Luna) and luna.profile.raw['budget']['ceiling_usd'] == 100000.0
    assert combined.api_cap == 6


# ---- scheduling --------------------------------------------------------------------------------------------------------

def run_campaign(rt, tmp_path, rows, state=None, **kw):
    state = state if state is not None else dict(active={}, peak=0, qemu_peak=0, ocaml_peak=0, order=[])
    guard = threading.Lock()

    class Tracked(ScreenPositions):
        def __call__(self, row):
            with guard:
                state['active'][row['id']] = row['task']; state['order'].append(row['id'])
                state['peak'] = max(state['peak'], len(state['active']))
                state['qemu_peak'] = max(state['qemu_peak'], sum(t in p.QEMU_TASKS for t in state['active'].values()))
                state['ocaml_peak'] = max(state['ocaml_peak'], sum(t == 'fix-ocaml-gc' for t in state['active'].values()))
            try:
                time.sleep(.05)
                return super().__call__(row)
            finally:
                with guard:
                    del state['active'][row['id']]
    install_transport(lanes.Router())
    try:
        return campaign.run(rt, images=IMAGES, actor=Tracked(rt, TASKS, IMAGES, archive=fixture_archive), rows=rows, grade=lambda *a: None,
                            stagger=.005, tick=.005, **kw), state
    finally:
        rt.close(); install_transport(None)


def test_six_run_at_once_the_qemu_tasks_share_two_and_every_position_is_accounted(tmp_path):
    rows = rows_for(*p.TASKS)
    result, state = run_campaign(fixture(tmp_path), tmp_path, rows)
    assert sorted(result['completed']) == sorted(r['id'] for r in rows) and campaign.accounted(result, rows)
    assert state['peak'] == 6 and state['qemu_peak'] <= 2 and state['ocaml_peak'] <= 2


def test_low_memory_holds_back_new_positions_only(tmp_path):
    rt = fixture(tmp_path)
    (tmp_path/'PRESSURE.json').write_text(json.dumps(dict(guest_available_mib=p.START_MIN_AVAILABLE_MIB-1)))
    assert campaign.memory_allows(rt) is False
    (tmp_path/'PRESSURE.json').write_text(json.dumps(dict(guest_available_mib=p.START_MIN_AVAILABLE_MIB)))
    assert campaign.memory_allows(rt) is True
    (tmp_path/'PRESSURE.json').unlink()
    assert campaign.memory_allows(rt) is True
    rt.close()


def test_a_later_attempt_starts_what_was_not_started_and_replaces_only_positions_cut_off_by_a_run_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path); monkeypatch.setattr(p, 'ATTEMPT', 2)
    root = tmp_path/'opus-effort-screen1/positions'
    def position(name, *files):
        (root/name).mkdir(parents=True)
        for f in ('START.json',)+files:
            (root/name/f).write_text('{}')
    position('tune-mjcf-low-1', 'RESULT.json'); position('tune-mjcf-low-2'); position('tune-mjcf-low-3', 'INTERRUPTED_UNKNOWN.json')
    rows = {r['id'] for r in p.remaining()}
    assert not {'tune-mjcf-low-1', 'tune-mjcf-low-2', 'tune-mjcf-low-3'} & rows
    assert {'tune-mjcf-low-4', 'tune-mjcf-low-5', 'tune-mjcf-medium-1'} <= rows and 'tune-mjcf-low-6' not in rows
    assert len(rows) == len(p.positions())-3+1


def test_a_replacement_is_made_once_across_attempts(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'OUT_ROOT', tmp_path); monkeypatch.setattr(p, 'ATTEMPT', 3)
    def position(attempt, name, *files):
        folder = tmp_path/f'opus-effort-screen{attempt}/positions'/name
        folder.mkdir(parents=True)
        for f in ('START.json',)+files:
            (folder/f).write_text('{}')
    for r in (1, 3, 4):
        position(1 if r == 1 else 2, f'tune-mjcf-low-{r}', 'RESULT.json')
    position(1, 'tune-mjcf-low-2')                    # cut off in the first attempt
    position(2, 'tune-mjcf-low-5', 'RESULT.json')     # its replacement reached its end
    position(1, 'tune-mjcf-medium-1', 'RESULT.json'); position(2, 'tune-mjcf-medium-2', 'RESULT.json')
    position(2, 'tune-mjcf-medium-3')                 # cut off, and -4 never started
    rows = {r['id'] for r in p.remaining()}
    assert not any(x.startswith('tune-mjcf-low') for x in rows)
    assert {'tune-mjcf-medium-4', 'tune-mjcf-medium-5'} <= rows and 'tune-mjcf-medium-6' not in rows


# ---- machine pieces ----------------------------------------------------------------------------------------------------

def test_the_big_image_is_not_archived(tmp_path):
    class VM:
        name = 'c'
    root = tmp_path/'pytorch-model-recovery-low-1/candidate'
    info = archive.preserve(VM(), root, 'BEFORE_GRADING')
    assert info['archived'] is False and 'skipped' in info and p.read(root/'BEFORE_GRADING.json')['archived'] is False


def test_the_terminal_probes_reach_only_the_qemu_tasks_checker_prompt():
    new_runtime.install_probes(); new_runtime.install_probes()
    assert qemu.PROBE_PROMPT not in services.SERVICE_PROMPT and getattr(services.probe, 'qemu_probes', False)
    assert qemu.PROBE_PROMPT in _system('qemu-alpine-ssh-low-1') and qemu.PROBE_PROMPT in _system('qemu-startup-medium-2')
    assert qemu.PROBE_PROMPT not in _system('git-multibranch-low-1') and services.SERVICE_PROMPT in _system('git-multibranch-low-1')


def _system(position):
    token = ROUTE.set(dict(position=position))
    try:
        return framework_patch.tool_system('You check things.', 'agentic_verifier')
    finally:
        ROUTE.reset(token)


def test_a_qemu_container_gets_its_memory_library_and_apt_fix_and_others_nothing():
    calls = []

    class Fake(qemu.TaskDocker):
        def __init__(self):
            self.sized = set()
    import opus_transfer_hybrid_20261102.runtime as hybrid_runtime
    original = hybrid_runtime.Docker.call
    hybrid_runtime.Docker.call = lambda self, *a, **k: calls.append(a) or type('R', (), dict(stdout=b'{}', returncode=0))()
    try:
        image = qemu_protocol.IMAGES['qemu-startup']
        Fake().call('run', '--memory', str(qemu_protocol.FRAMEWORK_MEMORY_BYTES), '--name', 'x', image)
        assert str(qemu_protocol.CONTAINER_MEMORY_BYTES) in calls[0] and any('ld.so.preload' in ' '.join(c) for c in calls)
        calls.clear()
        Fake().call('run', '--memory', str(qemu_protocol.FRAMEWORK_MEMORY_BYTES), '--name', 'y', 'sha256:other')
        assert len(calls) == 1 and str(qemu_protocol.FRAMEWORK_MEMORY_BYTES) in calls[0]
    finally:
        hybrid_runtime.Docker.call = original


def frame(available=5*1024**3, pages=0, monotonic=0., containers=()):
    return dict(monotonic=monotonic, utc='x',
        host=dict(valid=True, pressure_level=1, page_size=16384, pages=dict(Swapins=0, Swapouts=pages)),
        guest=dict(valid=True, meminfo_kB=dict(MemAvailable=available//1024), memory_psi=dict(full=dict(avg10=0)), vmstat=dict(oom_kill=0), containers=list(containers)))


def test_the_policy_reports_the_real_available_memory_and_stops_at_its_floor():
    policy = new_pressure.Policy()
    state = policy.update(frame())
    assert state['guest_available_mib'] == 5*1024 and state['mode'] == 'ok'
    verifier = {'id': 'v', 'name': 'rsi-opus-effort-screen1-verifier-1', 'memory.events': {}, 'memory.stat': dict(anon=4*1024**3, shmem=0), 'memory.max': 2*1024**3}
    state = policy.update(frame(available=400*1024**2, containers=[verifier], monotonic=5.))
    assert state['mode'] == 'hard' and 'below_512MiB' in state['reason']


def checker(peak, oom=0):
    return {'id': 'v', 'name': 'rsi-opus-effort-screen1-verifier-1', 'memory.max': 2147483648, 'memory.peak': peak,
            'memory.events': dict(oom=oom, oom_kill=oom), 'memory.stat': dict(anon=0, shmem=0)}


def test_a_checker_that_fills_its_own_limit_in_a_healthy_vm_stops_only_itself():
    # The samples of opus-effort-screen1's stop: peak one page over the limit, one kill, 1.6-3.2 GiB available.
    policy = new_pressure.Policy()
    policy.update(frame(available=int(1.7*1024**3), containers=[checker(2147487744)]))
    next_frame = frame(available=int(3.2*1024**3), containers=[checker(2147487744, oom=1)], monotonic=5.)
    next_frame['guest']['vmstat']['oom_kill'] = 1
    state = policy.update(next_frame)
    assert state['mode'] == 'ok' and next_frame['task_cgroup_oom']['local_only'] is True


def test_a_kill_the_cgroups_do_not_explain_still_stops_the_run():
    policy = new_pressure.Policy()
    policy.update(frame(containers=[checker(100)]))
    next_frame = frame(containers=[checker(100)], monotonic=5.)
    next_frame['guest']['vmstat']['oom_kill'] = 1
    assert policy.update(next_frame)['mode'] == 'hard'


# ---- review and analysis on real public records (read-only) --------------------------------------------------------------

def test_the_review_reads_a_real_finished_position_without_a_score(tmp_path, monkeypatch):
    source = p.BASE/'opus-corewars-confirm1'
    monkeypatch.setitem(p.TASK_DIRS, 'winning-avg-corewars', p.BASE/'opus-new-screen-tasks/winning-avg-corewars')
    # Same layout, with this run's position name, through a symlink tree in tmp.
    root = tmp_path/'opus-effort-screen1'
    (root/'positions').mkdir(parents=True)
    (root/'transport').mkdir()
    (root/'positions/winning-avg-corewars-low-1').symlink_to(source/'positions/winning-avg-corewars-1')
    row = review.public_row(root, root/'positions/winning-avg-corewars-low-1')
    assert row['task'] == 'winning-avg-corewars' and row['effort'] == 'low' and row['actor_seconds'] > 0
    assert 'reward' not in row and row['actor_status'] in ('done', 'stopped', 'time_budget', 'timeout')
    source_text = Path(review.__file__).read_text()
    assert 'RESULT.json' not in source_text and 'SCORE.json' not in source_text and 'grading' not in source_text


def test_analysis_cells_count_native_scores_only_and_the_checker_only_beside_them():
    def r(task, effort, reward, verdicts):
        return dict(id=f'{task}-{effort}', task=task, effort=effort, started=True, reward=reward, checker_verdicts=verdicts, actor_seconds=10., active_seconds=11.)
    rows = [r('tune-mjcf', 'low', 1, ['pass']), r('tune-mjcf', 'low', 0, ['pass']), r('tune-mjcf', 'low', 1, ['wrong']), r('tune-mjcf', 'low', None, ['pass'])]
    cell = analyze.cells_of(rows)['low']['tune-mjcf']
    assert (cell['scored'], cell['successes'], cell['cls']) == (3, 2, 'in_range')
    assert cell['checker_passed'] == 3 and cell['native_pass_checker_not'] == 1 and cell['checker_pass_native_fail'] == 1 and len(cell['unscored']) == 1
    assert analyze.with_checker_fallback(rows)['in_range']['low'] == ['tune-mjcf']


def test_effort_echo_counts_what_came_back(tmp_path):
    folder = tmp_path/'transport/luna/requests/abc'
    folder.mkdir(parents=True)
    (folder/'HTTP_REQUEST.json').write_text(json.dumps(dict(reasoning=dict(effort='low'))))
    (folder/'RECEIPT.json').write_text(json.dumps(dict(reasoning=dict(effort='low'), usage=dict(output_tokens=10, output_tokens_details=dict(reasoning_tokens=4)))))
    assert analyze.effort_echo(tmp_path) == dict(low=dict(responses=1, echoed=1, output_tokens=10, reasoning_tokens=4))


def test_an_open_request_on_the_ledger_stops_the_launch():
    auth = dict(approved_by_user=True, run_family='opus-effort-screen', user_approval_text='x')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    with pytest.raises(RuntimeError, match='open request'):
        runner.validate_approval(auth, dict(clean, luna=dict(own_calls=0, unresolved=[dict(id='r')])))
    with pytest.raises(RuntimeError, match='already used'):
        runner.validate_approval(auth, dict(clean, luna=dict(own_calls=1, unresolved=[])))

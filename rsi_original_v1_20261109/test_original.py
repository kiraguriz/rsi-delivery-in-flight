"""Offline checks of the original pipeline's hookup: scripted models, directory guests, no network, no Docker.

The original's own loops run for real (waves, the wave barrier, memory commits, the Phase 2 state machine); so does our
provider conversation layer (rsi_share_v33.transport.Backend), with a scripted client in place of the CPA client.
"""
import json
import re
import shutil
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from rsiagent_return_v3.records import claim
from rsiagent_return_v3.transport import _scope
from rsi_share_v17.dryrun import LocalFactory, action
from rsi_share_v33 import lanes, tb2, transport, protocol as shared
from rsi_share_v33.client import Client, Result, ROUTE
from rsi_share_v33.dryrun import Guest
from . import block, harness, phases, protocol as p
from .environment import Environment

ANSWER = 'fixture-answer'
INPUT = '/app/task_file/input_data/requests.jsonl'
LIMITS = dict(budget_usd=5., max_requests=5000, max_tokens=50_000_000, max_seconds=3600)


# ---- fixtures -----------------------------------------------------------------------------------------------

class Factory(LocalFactory):
    """Directory guests; a practice role gets the shared practice preparation, as the Docker factory does."""
    def create(self, image, *, role='actor', readonly=False, private_paths=(), workspace=None, memory_volume=None,
               volume_readonly=True, restoring=False):
        self.acquire()
        vm = Guest(self, f'{role}-{uuid.uuid4().hex[:12]}', self.images.get(image, image), role)
        if memory_volume:
            shutil.copytree(memory_volume, vm.root / 'home/user/.memory', dirs_exist_ok=True)
        for path in private_paths if readonly else ():
            shutil.rmtree(vm.guest(path), ignore_errors=True)
        if workspace:
            vm.guest(workspace).mkdir(parents=True, exist_ok=True)
        if role in tb2.PRACTICE_ROLES:
            tb2.prepare_practice(vm, restoring=restoring)
        self.log.append(dict(role=role, has_target_input=vm.guest(INPUT).exists(), memory=bool(memory_volume)))
        self.active[vm.name] = vm
        return vm


class Script:
    """Plays every role from its last prompt. verdicts: {(phase, position): 'FAIL'}; everything else passes."""
    def __init__(self, verdicts=None, slow=()):
        self.verdicts, self.slow = dict(verdicts or {}), set(slow)
        self.lock, self.calls, self.decisions, self.waves = threading.Lock(), [], 0, 0

    @staticmethod
    def since(users, marker):
        for i in range(len(users) - 1, -1, -1):
            if marker in users[i]:
                return len(users) - 1 - i
        return None

    def answer(self, *, role, system, user, history, phase, position):
        users = [m['content'] for m in history if m['role'] == 'user'] + [user]
        with self.lock:
            self.calls.append(dict(role=role, phase=phase, position=position, history=len(history),
                                   thread=threading.current_thread().name))
        marks = {name: self.since(users, text) for name, text in (
            ('wave', '/home/user/phase1_wave.json'), ('decision', '/home/user/project_next.md'),
            ('project', '/home/user/actor_handoff.md'), ('distill', 'FINAL MEMORY DISTILLATION'),
            ('reconcile', 'TERMINAL MEMORY RECONCILIATION'), ('diagnosis', '/home/user/learning_diagnosis.md'))}
        if role == 'verifier':
            return self.verifier(history, phase, position)
        latest = min((turn, name) for name, turn in marks.items() if turn is not None)[1] if any(
            turn is not None for turn in marks.values()) else None
        turn = marks.get(latest)
        if latest == 'wave':
            return self.wave() if turn == 0 else action(done=[])
        if latest == 'decision':
            return self.decide() if turn == 0 else action(done=[])
        if latest == 'project':
            if turn == 0:
                return action('bash', 'ls -la /home/user/evolution_project')
            if turn == 1:
                return action('bash', 'printf done > /home/user/evolution_project/result.txt\n'
                                      'printf "STATUS: SUBMIT\\nresult written\\n" > /home/user/actor_handoff.md')
            return action(done=[])
        if latest == 'distill':
            if turn == 0:
                name = re.sub(r'[^a-z0-9]+', '-', f'{phase}-{position}'.lower())
                return action('bash', 'mkdir -p /home/user/.memory; printf "Observed in %s: list the project first.\\n" '
                                      f'{name} > /home/user/.memory/lesson-{name}.md')
            return action(done=[])
        if latest == 'reconcile':
            return action(done=[])
        if latest == 'diagnosis':
            if turn == 0:
                return action('bash', 'printf "The candidate missed a required check.\\n" > '
                                      '/home/user/learning_diagnosis.md')
            return action(done=[])
        # the target Actor of an exam or of a Phase 2 attempt
        if (phase, position) in self.slow:
            return action('bash', 'sleep 1; echo still working')
        if len(users) == 1:
            return action('bash', f'ls /home/user/.memory 2>/dev/null; printf %s {ANSWER} > /app/output.txt')
        return action(done=[{'desc': 'the answer file exists and is non-empty',
                             'probe': 'test -s /app/output.txt && echo PASS || echo FAIL'}])

    def verifier(self, history, phase, position):
        replies = [m['content'] for m in history if m['role'] == 'assistant']
        if not replies or 'verifier-report' in replies[-1]:
            return action('bash', 'ls -la /app /home/user/evolution_project 2>&1 | head -20')
        verdict = self.verdicts.get((phase, position), 'PASS')
        return action('verifier-report', f'Inspected the candidate.\nVERDICT: {verdict}')

    def wave(self):
        with self.lock:
            self.waves += 1
            number = self.waves
        lines, projects = ['set -e'], []
        for k in range(1, 5):
            pid = f'w{number}p{k}'
            base = f'/home/user/evolution_wave/{pid}/evolution_project'
            lines.append(f'mkdir -p {base} && printf "1\\n2\\n3\\n" > {base}/input.txt')
            projects.append(dict(id=pid, instruction=f'Project {pid}: count the lines of '
                                                     '/home/user/evolution_project/input.txt into result.txt'))
        handoff = json.dumps(dict(decision='WAVE', rationale='Small file transforms in this environment.',
                                  projects=projects))
        import base64
        lines.append(f"printf %s '{base64.b64encode(handoff.encode()).decode()}' | base64 -d > "
                     '/home/user/phase1_wave.json')
        return action('bash', '\n'.join(lines))

    def decide(self):
        with self.lock:
            self.decisions += 1
            number = self.decisions
        if number == 1:
            return action('bash', 'mkdir -p /home/user/evolution_project && printf "a\\nb\\n" > '
                                  '/home/user/evolution_project/input.txt\n'
                                  'printf "DECISION: PROJECT\\nIn /home/user/evolution_project, count the lines of '
                                  'input.txt into result.txt.\\n" > /home/user/project_next.md')
        return action('bash', 'printf "DECISION: READY_FOR_TARGET\\nThe gap was practised.\\n" > '
                              '/home/user/project_next.md')


def grade(vm, root, public_lock):
    assert Path(public_lock).is_file(), 'graded before the public lock'
    reward = int(vm.guest('/app/output.txt').is_file() and vm.guest('/app/output.txt').read_text() == ANSWER)
    result = dict(rewards=dict(reward=reward), synthetic=True)
    claim(Path(root) / 'SCORE.json', result)
    return result


def world(tmp_path, script, seconds=60, base=transport.Backend):
    image = tmp_path / 'image'
    (image / 'app/task_file/input_data').mkdir(parents=True)
    (image / 'app/task_file/scripts').mkdir(parents=True)
    (image / INPUT.lstrip('/')).write_text('{"id": 1}\n')
    (image / 'app/task_file/scripts/cost_model.py').write_text('COST = 1\n')
    tasks = tmp_path / 'tasks'
    folder = tasks / 'fixture-task'
    folder.mkdir(parents=True)
    (folder / 'instruction.md').write_text('Write the required answer to /app/output.txt using the request data.\n')
    (folder / 'task.toml').write_text(f'[environment]\ndocker_image = "{image}"\n[agent]\ntimeout_sec = {seconds}\n'
                                      f'[verifier]\ntimeout_sec = {seconds}\n')
    other = tasks / 'another-task'
    other.mkdir()
    (other / 'instruction.md').write_text('An unrelated public instruction about sorting very large archives of '
                                          'telemetry packets by their arrival order.\n')
    spec = dict(task='fixture-task', dir=str(folder), image=str(image), agent_seconds=seconds, target_inputs=(INPUT,),
                instruction=(folder / 'instruction.md').read_text())
    factory = Factory(tmp_path / 'guests', {}, limit=12)
    run_root = tmp_path / 'run'
    local, counter = threading.local(), [0]

    class ScriptedClient:
        """rsi_share_v33.dryrun's client: the scripted action as one native function call, with a receipt."""
        profile = shared.PROFILE
        cfg = dict(max_output_tokens=128000)
        body = Client.body
        efforts = []

        def generate(self, *, system, items, tools=None, operation='generation', cache_key=None):
            kwargs = local.kwargs
            phase, position, _ = _scope.get()
            answer = script.answer(role=kwargs['model'][4:], system=kwargs['system'], user=kwargs['user'],
                                   history=kwargs.get('history') or [], phase=phase, position=position)
            parsed = json.loads(answer)
            name = next(iter(parsed))
            out = [dict(type='function_call', name=name, call_id='call_' + uuid.uuid4().hex,
                        arguments=json.dumps(parsed[name]), status='completed')]
            counter[0] += 1
            rid = uuid.uuid4().hex
            receipt = dict(request_id=rid, normalized_usage=dict(input=len(json.dumps(items)), output=len(answer)),
                           cost=dict(amount=0.0), operation=operation, synthetic=True, **dict(ROUTE.get() or {}))
            return Result(rid, receipt, dict(id='resp_' + rid, model='gpt-6-luna', status='completed', output=out))

    client = ScriptedClient()

    class Backend(base):
        def chat(self, *args, **kwargs):
            local.kwargs = kwargs
            return super().chat(*args, **kwargs)

    names = set()

    def make_lane(name):
        assert name not in names, 'a lane name was reused'
        names.add(name)
        backend = Backend(run_root / 'transport/lanes' / name, client=client, run_id='offline', **LIMITS,
                          guard=lambda: None, lane=name)
        lane = lanes.Lane(name, backend.chat)
        lane.fatal, lane.backend = backend.fatal, backend
        return lane

    return SimpleNamespace(spec=spec, factory=factory, environment=Environment(factory, str(image)),
                           make_lane=make_lane, root=run_root / 'block', tasks=tasks, counter=counter)


def run_block(w, **kwargs):
    return block.run(w.root, w.spec, effort='low', block=1, seed=20261109, environment=w.environment,
                     make_lane=w.make_lane, grade=grade, fence_roots=(w.tasks,), **kwargs)


def read(path):
    return json.loads(Path(path).read_text())


# ---- the whole block ---------------------------------------------------------------------------------------------

def test_whole_block_runs_both_original_phases_and_three_sets_of_exams(tmp_path):
    script = Script(verdicts={('phase2-target', 'cycle_001'): 'FAIL'})
    w = world(tmp_path, script)
    record = run_block(w, exams=2)
    assert record['status'] == 'complete' and list(record['parts']) == list(block.PARTS)
    root = w.root

    # Phase 1: the original's own loop, two waves of four, stopped by its project budget between waves
    one = record['parts']['phase1']
    assert (one['status'], one['projects'], one['transition_ready']) == ('budget_exhausted', 8, True)
    state = read(root / 'phase1/state.json')
    assert state['waves'] == 2 and state['max_parallel'] == 4 and state['project_budget'] == 8
    assert state['phase1_parallel_waves'] and state['target_query_conditioned']
    assert sorted(x.name for x in (root / 'phase1/checkpoints').iterdir()) == ['project_000', 'project_004',
                                                                             'project_008']
    # the wave barrier: wave 1 branches started from no memory, wave 2 branches from the four lessons of wave 1
    assert not list((root / 'phase1/waves/wave_001/memory_snapshot').iterdir())
    assert len(list((root / 'phase1/waves/wave_002/memory_snapshot').iterdir())) == 4
    assert len(list((root / 'phase1/memory_frozen').iterdir())) == 8
    # one persistent Curriculum conversation: the second wave is authored on top of the first's history
    waves = [c for c in script.calls if c['role'] == 'curriculum' and c['phase'] == 'phase1-curriculum']
    assert {c['position'] for c in waves} == {'session'} and [c['history'] for c in waves] == [0, 2]

    # Phase 2: a failed target attempt, learning, one practice project, a fresh attempt that passes, review, stop
    two = record['parts']['phase2']
    assert two['status'] == 'verifier_pass_curriculum_ready' and two['verdict'] == 'PASS'
    assert (two['target_cycles'], two['practice_projects'], two['learning_updates']) == (2, 1, 2)
    assert not two['machine_ceiling_reached'] and two['time_limits_inspected'] == 0
    assert two['transition_ready'] and two['official_evaluator_calls'] == 0
    assert len(list((root / 'phase2/memory_frozen').iterdir())) > 8

    # every request was made inside a scope of its own kind
    seen = {(c['phase'], c['role']) for c in script.calls}
    assert seen == {('assessment', 'target'), ('assessment', 'verifier'),
                    ('phase1-curriculum', 'curriculum'),
                    ('phase1-practice', 'actor'), ('phase1-practice', 'verifier'), ('phase1-practice', 'memory'),
                    ('phase2-target', 'target'), ('phase2-target', 'verifier'),
                    ('phase2-curriculum', 'curriculum'),
                    ('phase2-practice', 'actor'), ('phase2-practice', 'verifier'), ('phase2-practice', 'memory')}
    assert {c['position'] for c in script.calls if c['phase'] == 'phase1-practice'} == {f'ep{n:03d}'
                                                                                     for n in range(1, 9)}
    assert {c['position'] for c in script.calls if c['phase'] == 'phase2-practice'} == {'cycle_001-ep001'}

    # exams: two of each kind, all scored, the memory attached only where there is one
    for kind, part in (('none', 'none'), ('phase1', 'exam1'), ('phase2', 'exam2')):
        rows = record['parts'][part]['positions']
        assert [r['state'] for r in rows] == ['scored', 'scored'] and {r['kind'] for r in rows} == {kind}
        for row in rows:
            start = read(root / 'exams' / row['id'] / 'START.json')
            assert bool(start['memory_manifest']) == (kind != 'none')
            assert read(root / 'exams' / row['id'] / 'grading/SCORE.json')['rewards']['reward'] == 1
    # a practice container never holds the target's own input; a target container always does
    assert all(not g['has_target_input'] for g in w.factory.log if g['role'] == 'practice')
    assert all(g['has_target_input'] for g in w.factory.log if g['role'] == 'target')
    assert w.factory.held == 0 and not w.factory.active
    assert 'scores_read' in record and record['scores_read'] is False


def test_a_practice_actor_at_the_time_limit_is_taken_as_handed_in(tmp_path):
    class Slow(Script):
        def answer(self, **kw):
            if kw['role'] == 'actor' and kw['position'] == 'ep002':
                with self.lock:
                    self.calls.append(dict(role='actor', phase=kw['phase'], position=kw['position'], history=0))
                return action('bash', 'sleep 1; echo working')
            return super().answer(**kw)
    script = Slow()
    w = world(tmp_path, script, seconds=4)
    record = run_block(w, parts=('phase1',))
    assert record['parts']['phase1']['status'] == 'budget_exhausted'
    events = [json.loads(x) for x in (w.root / 'EVENTS.jsonl').read_text().splitlines()]
    assert [e['position'] for e in events if e.get('event', e.get('kind')) == 'PRACTICE_TIME_LIMIT'] == ['ep002']
    outcome = read(w.root / 'phase1/episodes/ep002/outcome.json')
    assert '[harness]' in outcome['actor_handoffs'][0]


def test_a_target_attempt_at_the_time_limit_is_inspected_as_it_stands_and_learned_from(tmp_path):
    script = Script(slow={('phase2-target', 'cycle_001')}, verdicts={('phase2-target', 'cycle_001.limit'): 'FAIL'})
    w = world(tmp_path, script, seconds=4)
    record = run_block(w, parts=('phase1', 'phase2'))
    two = record['parts']['phase2']
    assert two['time_limits_inspected'] == 1 and two['learning_updates'] == 2
    assert two['status'] == 'verifier_pass_curriculum_ready' and two['target_cycles'] == 2
    limit = [c for c in script.calls if c['position'] == 'cycle_001.limit']
    assert limit and {c['role'] for c in limit} == {'verifier'}


def test_the_machine_ceiling_stops_phase_two_at_a_boundary_and_keeps_the_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'PHASE2_CEILING_SECONDS', 0)
    w = world(tmp_path, Script())
    record = run_block(w, parts=('phase1', 'phase2'))
    two = record['parts']['phase2']
    assert two['machine_ceiling_reached'] and two['status'] == 'machine_ceiling_at_target_cycle'
    assert not two['transition_ready'] and two['learning_updates'] == 0
    assert (sorted(x.name for x in (w.root / 'phase2/memory_frozen').iterdir())
            == sorted(x.name for x in (w.root / 'phase1/memory_frozen').iterdir()))


# ---- the change table, pinned ----------------------------------------------------------------------------------

ALLOWED = {'model', 'provider_order', 'provider_require_parameters', 'max_tokens', 'verifier_model',
           'agentic_verifier_config', 'escalation_model', 'escalation_agentic_verifier_config', 'max_resumes',
           'vision_model', 'vision_model_2', 'reasoning_in_history', 'history_keep_pairs', 'verifier_execution_mode',
           'verifier_private_paths', 'env_memory_dir', 'system_extra', 'wall_clock_secs', 'max_iters'}
PHASE2_ROUTING = {'verifier_evolve_route', 'verifier_failure_starts_evolution', 'verifier_local_verdict_only'}


@pytest.mark.parametrize('role', sorted(p.ROLE_PROFILES))
def test_a_role_differs_from_the_original_role_file_only_in_the_listed_settings(role):
    import dataclasses
    from config.settings import load
    original = dataclasses.asdict(load(str(p.FRAMEWORK / 'config' / p.ROLE_PROFILES[role])))
    ours = dataclasses.asdict(p.role_config(role, seconds=1800))
    changed = {k for k in original if original[k] != ours[k]}
    assert changed <= ALLOWED, changed - ALLOWED
    turns = p.ACTOR_TURNS if role in ('target', 'actor', 'memory') else original['max_iters']
    assert ours['model'] == 'rsi/' + role and ours['max_iters'] == turns
    assert ours['agent_decided_stop'] is True and ours['max_resumes'] == 0
    assert (ours['max_consec_dry'], ours['max_consec_done']) == (original['max_consec_dry'],
                                                                original['max_consec_done'])


def test_the_original_values_and_the_role_split():
    lock = read(p.FRAMEWORK / 'config/ale/protocol.lock.json')
    assert lock['phase1']['project_budget'] == p.PROJECT_BUDGET and lock['phase1']['parallelism'] == p.MAX_PARALLEL
    assert lock['phase1']['parallel_waves'] is True and lock['phase2']['stop_policy'] == 'curriculum_review'
    assert p.LEARN_ON_PASS and p.CURRICULUM_AFTER_PASS and p.CHECKPOINT_PROJECTS == (0, 4, 8)
    assert lock['study_design'] == 'target_conditioned_adaptation' and p.TARGET_QUERY_CONDITIONED
    # the original's Actor is one model, its Verifier and Curriculum another
    from config.settings import load
    models = {role: load(str(p.FRAMEWORK / 'config' / path)).model for role, path in p.ROLE_PROFILES.items()}
    assert models['actor'] == models['target'] == models['memory'] != models['verifier'] == models['curriculum']
    assert {r for r, v in p.PROVIDER.items() if v == 'luna'} == {'actor', 'target', 'memory'}
    assert {r for r, v in p.PROVIDER.items() if v == 'haiku'} == {'verifier', 'curriculum'}
    assert p.HAIKU_EFFORT == 'high' and p.EFFORTS == ('low', 'medium', 'high', 'xhigh', 'max')
    with pytest.raises(ValueError):
        p.effort_check('none')


def test_an_exam_uses_the_originals_evaluation_settings():
    import dataclasses
    from config.settings import load
    original = dataclasses.asdict(load(str(p.FRAMEWORK / 'config' / p.EXAM_PROFILE)))
    ours = dataclasses.asdict(p.exam_config(1800, ''))
    assert {k for k in original if original[k] != ours[k]} <= ALLOWED
    assert ours['model'] == 'rsi/target' and ours['max_iters'] == p.ACTOR_TURNS == 150
    assert (ours['max_consec_dry'], ours['max_consec_done'], ours['agent_decided_stop']) == (3, 3, True)
    # the original's evaluation role is its target role without the Phase 2 routing
    target = dataclasses.asdict(p.role_config('target', seconds=1800))
    assert {k for k in ours if ours[k] != target[k]} == PHASE2_ROUTING
    with_memory = dataclasses.asdict(p.exam_config(1800, '/x/memory'))
    assert {k for k in ours if ours[k] != with_memory[k]} == {'env_memory_dir'}


def test_an_exam_at_the_turn_limit_ends_and_is_graded_as_it_stands(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'ACTOR_TURNS', 4)

    class Busy(Script):
        def answer(self, **kw):
            if kw['role'] == 'target' and kw['phase'] == 'assessment':
                return action('bash', f'echo step {len(kw["history"])}')
            return super().answer(**kw)
    w = world(tmp_path, Busy())
    record = run_block(w, parts=('none',), exams=1)
    row = record['parts']['none']['positions'][0]
    assert (row['state'], row['actor_status']) == ('scored', 'safety_ceiling')
    assert read(w.root / 'exams' / row['id'] / 'PUBLIC_LOCK.json')['outcome']['turns'] == 4
    assert read(w.root / 'exams' / row['id'] / 'grading/SCORE.json')['rewards']['reward'] == 0


def test_the_wrappers_are_removed_again(tmp_path):
    from explore import phase1_wave as wave, unified_evolution as unified
    before = (wave._author_wave, wave._execute_branch, wave._commit_branch_memory,
              unified._run_practice_attempt, unified._promote_learning)
    h = harness.Harness(seconds=10, block_seed=1).install()
    assert wave._execute_branch is not before[1]
    with pytest.raises(RuntimeError):
        h.scope('phase1-practice', 'ep001')          # no lane: a request outside every phase
    h.uninstall()
    assert (wave._author_wave, wave._execute_branch, wave._commit_branch_memory,
            unified._run_practice_attempt, unified._promote_learning) == before


def test_the_scheduler_task_is_bound_to_its_public_files_only():
    spec = p.task('llm-inference-batching-scheduler')
    assert spec['agent_seconds'] == 1800 and spec['image'].startswith('alexgshaw/llm-inference-batching-scheduler')
    assert all(path.startswith('/app/task_file/input_data/') for path in spec['target_inputs'])
    assert 'tests' not in spec and 'solution' not in spec


# ---- sending: the Actor's effort and the provider of each role ------------------------------------------------------

def luna_client(tmp_path, http, clock, effort='low'):
    from . import routing
    from opus_live_round_v1_20261109 import protocol as live
    return routing.Luna(effort=effort, run_id='offline-cpa', line='opus', budget_usd=2,
                        max_requests=40, max_tokens=30_000_000, max_seconds=9000, ledger_path=tmp_path / 'luna.sqlite',
                        profile=live.HERE / 'luna-cpa.toml', http=http, output=tmp_path / 'luna', clock=clock,
                        sleep=clock.sleep, recoveries=tmp_path / 'R.jsonl')


@pytest.mark.parametrize('effort', p.EFFORTS)
def test_every_luna_request_of_a_block_goes_out_at_the_blocks_effort_and_none_has_a_stop_tool(tmp_path, effort):
    from model_providers_v2 import responses
    from model_providers_v2.native_tools import definitions
    from opus_live_round_v1_20261109.test_live_round import Bodies, Clock, ReplyStream, call, PROGRAM
    clock, http = Clock(), Bodies([ReplyStream([call('program', PROGRAM)]) for _ in range(3)])
    luna = luna_client(tmp_path, http, clock, effort)
    for phase, position, role in (('phase1-practice', 'ep003', 'actor'), ('phase2-target', 'cycle_001', 'target'),
                                  ('assessment', 'b01-none-e1', 'target')):
        token = ROUTE.set(dict(lane='b01-x', phase=phase, position=position, framework_role=role))
        try:
            luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))
        finally:
            ROUTE.reset(token)
    assert [b['reasoning']['effort'] for b in http.bodies] == [effort] * 3
    assert all({t['name'] for t in b['tools']} == {'program', 'done'} for b in http.bodies)


def test_an_exam_reply_without_a_tool_gets_one_corrective_turn_whose_note_names_no_stop(tmp_path):
    from model_providers_v2 import responses
    from model_providers_v2.native_tools import definitions
    from opus_live_round_v1_20261109.test_live_round import Bodies, Clock, ReplyStream, call, PROGRAM, jsonl
    from rsi_share_v33.client import KnownIncompleteAssessment
    clock, http = Clock(), Bodies([ReplyStream([call('program', PROGRAM)])])
    luna = luna_client(tmp_path, http, clock, 'xhigh')
    sent, real = [], luna.refusing

    def refusing(**kwargs):
        sent.append(kwargs['items'])
        if len(sent) == 1:
            raise KnownIncompleteAssessment('request-1', 'b01-none-e1')
        return real(**kwargs)
    luna.refusing = refusing
    receipt = tmp_path / 'luna/requests/request-1/RECEIPT.json'          # the incomplete reply called no tool
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps(dict(output=[dict(type='message')])))
    token = ROUTE.set(dict(lane='b01-none-e1', phase='assessment', position='b01-none-e1', framework_role='target'))
    try:
        luna.generate(system='s', items=[responses.message('user', 'observation')], tools=definitions('actor'))
    finally:
        ROUTE.reset(token)
    assert {t['name'] for t in http.bodies[0]['tools']} == {'program', 'done'}
    assert len(sent) == 2 and sent[1][-1] == responses.message('user', p.EXAM_RECOVERY_NOTE)
    assert 'stop' not in p.EXAM_RECOVERY_NOTE
    assert jsonl(tmp_path / 'R.jsonl')[0]['note'] == p.EXAM_RECOVERY_NOTE


def test_the_curriculum_and_the_verifier_go_to_haiku_and_the_actor_roles_to_luna():
    from . import routing
    from rsiagent_return_v3.transport import InfrastructureFailure
    seen = []
    routed = object.__new__(routing.Routed)
    routed.fatal, routed.halted = threading.Event(), threading.Event()
    routed.actor = SimpleNamespace(chat=lambda *a, **k: seen.append(('luna', k['model'])) or 'ok')
    routed.verifier = SimpleNamespace(chat=lambda *a, **k: seen.append(('haiku', k['model'])) or 'ok')
    routed.request_drain = lambda *a: None
    for role in ('actor', 'target', 'memory', 'curriculum', 'verifier'):
        routed.chat(model='rsi/' + role, system='s', user='u')
    assert seen == [('luna', 'rsi/actor'), ('luna', 'rsi/target'), ('luna', 'rsi/memory'),
                    ('haiku', 'rsi/curriculum'), ('haiku', 'rsi/verifier')]
    with pytest.raises(InfrastructureFailure):
        routed.chat(model='gpt-6-luna', system='s', user='u')
    haiku = object.__new__(routing.Haiku)
    assert haiku.role_kind('rsi/curriculum', 'system') == ('curriculum', 'actor')
    assert haiku.role_kind('rsi/verifier', 'system') == ('verifier', 'agentic_verifier')
    with pytest.raises(InfrastructureFailure):
        haiku.role_kind('rsi/actor', 'system')

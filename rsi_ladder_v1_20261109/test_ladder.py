"""Offline checks of a ladder block: scripted models, directory guests, no network, no Docker.

The original's loops, our group scheduling, the delivery hook and the exam procedure all run for real; the models are
rsi_original_v1_20261109's script (every role from its last prompt) and the guests are directories.
"""
import json
import threading
from pathlib import Path

import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from opus_live_round_v1_20261109.test_live_round import material
from opus_transfer_live_repair_20261102.backend import CorrectedBackend
from rsi_original_v1_20261109.test_original import ANSWER, Script, action, grade, world
from rsi_ours_v1_20261109 import protocol as ours
from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
from rsiagent_return_v3.records import claim
from . import campaign, protocol as p


def read(path):
    return json.loads(Path(path).read_text())


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


# ---- the plan --------------------------------------------------------------------------------------------------------

def test_a_cell_and_the_order_of_a_blocks_parts():
    cell = p.cell({})
    assert (cell.task, cell.effort, cell.blocks, cell.parts) == ('llm-inference-batching-scheduler', 'low', 1, p.PARTS)
    assert cell.run_id == 'rsi-ladder-low-sched1'
    assert p.cell(dict(LADDER_EFFORT='max', LADDER_BLOCKS='8', LADDER_ATTEMPT='2')).run_id == 'rsi-ladder-max-sched2'
    for bad in (dict(LADDER_EFFORT='none'), dict(LADDER_PARTS='none,sync'), dict(LADDER_TASK='tune-mjcf'),
                dict(LADDER_BLOCKS='0')):
        with pytest.raises(ValueError):
            p.cell(bad)
    assert p.order(1) == ('none', 'original', 'on_finish', 'live', 'round')
    assert p.order(2) == ('none', 'on_finish', 'live', 'round', 'original')
    assert p.order(5) == p.order(1) and p.order(3, ('none', 'original', 'live')) == ('none', 'live', 'original')
    rows = p.exam_rows(2, 'lv', 'task')
    assert [r['id'] for r in rows] == [f'b02-lv-e{k}' for k in range(1, 5)] and len({r['seed'] for r in rows}) == 4
    assert not any(ours.own(r['id']) for r in rows)            # an exam never carries the stop tool
    assert p.block_seed(1) != p.block_seed(2) and p.exam_rows(2, 'lv', 'task') == rows


# ---- a whole block ---------------------------------------------------------------------------------------------------

class Once(Script):
    """The Verifier rejects the first candidate of the listed positions, then behaves as scripted."""
    def __init__(self, once=(), broken=None):
        super().__init__()
        self.once, self.rejected, self.broken = set(once), set(), dict(broken or {})

    def answer(self, *, role, phase, position, **kw):
        if role == 'target' and (phase, position) in self.broken:
            raise self.broken.pop((phase, position))
        return super().answer(role=role, phase=phase, position=position, **kw)

    def verifier(self, history, phase, position):
        key = (phase, position)
        replies = [m['content'] for m in history if m['role'] == 'assistant']
        if key in self.once and key not in self.rejected and replies and 'verifier-report' not in replies[-1]:
            self.rejected.add(key)
            return action('verifier-report', 'Inspected the candidate.\n\nConclusion: the answer file misses a '
                                             'required line.\n\nVERDICT: FAIL')
        return super().verifier(history, phase, position)


class Runtime:
    def __init__(self, w, root):
        self.w, self.root = w, Path(root)

    def guard(self):
        pass

    def factory(self, position, *, task=None):
        return self.w.factory

    def backend(self, position):
        return self.w.make_lane(position)


def context(tmp_path, script, **kwargs):
    w = world(tmp_path, script, base=CorrectedBackend)
    runtime = Runtime(w, tmp_path / 'ladder')
    settled = []
    ctx = campaign.Context(
        runtime, w.spec, w.spec['image'], grade=grade,
        archive=lambda vm, root, label: claim(Path(root) / (label + '.json'), dict(fixture_only=True)),
        settle=lambda row, lost=None: settled.append((row['id'], lost)), close=lambda row: None,
        write=lambda runtime_, group, source: material(group=group, source=source), fence_roots=(w.tasks,),
        exams=2, stagger=.01, tick=.01, **kwargs)

    def close(row):                       # a real run closes the position's own factory; here, its target guest
        vm = ctx.attempts.vms.get(row['id'])
        if vm is not None:
            vm.close()
    ctx.close = close
    return ctx, w, settled


def test_a_block_runs_every_part_and_examines_each_with_the_same_exam(tmp_path):
    script = Once(once={('assessment', 'b01-lv-a2')})
    ctx, w, settled = context(tmp_path, script)
    result = campaign.run(ctx, [1])
    root = ctx.runtime.root
    record = result['blocks'][0]
    assert record['order'] == list(p.PARTS) == list(record['parts']) and result['not_started'] == []
    assert read(root / 'blocks/b01/BLOCK.json')['scores_read'] is False

    # no memory: two exams, nothing attached
    none = record['parts']['none']
    assert none['memory'] is False and set(none['positions'].values()) == {'completed'}
    assert read(root / 'positions/b01-none-e1/START.json')['memory_manifest'] == {}

    # the original: both phases by its own loops, each followed by exams on its frozen memory
    original = record['parts']['original']
    assert original['phase1']['status'] == 'budget_exhausted' and original['phase1']['projects'] == 8
    assert original['phase2']['transition_ready'] and original['phase2']['official_evaluator_calls'] == 0
    for phase in ('phase1', 'phase2'):
        exams = original['exams_' + phase]
        assert exams['memory'] is True and set(exams['positions'].values()) == {'completed'}
        assert read(root / f'positions/b01-{phase}-e1/START.json')['memory_manifest']

    # our three timings: eight attempts each, one note, exams carrying the note as a one-file memory
    for name in ('on_finish', 'live', 'round'):
        part, short = record['parts'][name], ours.MODES[name].short
        assert len(part['attempts']) == 8 and set(part['attempts'].values()) == {'completed'}
        assert part['source'] and part['note'] and part['practice_seconds'] >= part['seconds'] > 0
        assert set(part['exams']['positions'].values()) == {'completed'} and part['exams']['memory'] is True
        manifest = read(root / f'positions/b01-{short}-e1/START.json')['memory_manifest']
        assert list(manifest) == [ours.NOTE_FILE]
        group = read(root / f'groups/b01-{short}/GROUP.json')
        assert group['mode']['name'] == name and group['note']['sha256'] == part['note']
        for k in range(1, 9):
            lock = read(root / f'position_locks/b01-{short}-a{k}/PUBLIC_LOCK.json')
            assert lock['scores_read'] is False and lock['mode'] == name
    live = read(root / 'groups/b01-lv/GROUP.json')
    assert [(i['kind'], i['source']) for i in live['early_items']][:1] == [('verifier_rejection', 'b01-lv-a2')]

    # every position: settled, archived and locked before its two gradings; the score stays in its own folder
    positions = sorted(x.name for x in (root / 'positions').iterdir())
    assert len(positions) == 2 * 6 + 3 * 8
    for name in positions:
        folder = root / 'positions' / name
        assert read(folder / 'PUBLIC_LOCK.json')['scores_read'] is False
        assert read(folder / 'grading/SCORE.json')['rewards']['reward'] in (0, 1)
        assert (folder / 'grading2/SCORE.json').is_file() and (folder / 'candidate/BEFORE_GRADING.json').is_file()
        assert 'reward' not in json.dumps(read(folder / 'RESULT.json'))
    assert {x[0] for x in settled} >= set(positions) | {'b01-phase1', 'b01-phase2'}
    kinds = [e['kind'] for e in lines(root / 'SCHEDULE.jsonl')]
    assert kinds[0] == 'block_start' and kinds[-1] == 'block_end' and kinds.count('exams_start') == 6
    assert w.factory.held == 0 and not w.factory.active


def test_an_unknown_request_ends_only_its_exam_and_a_known_interruption_is_graded_as_it_stands(tmp_path):
    script = Once(broken={('assessment', 'b01-none-e1'): CPAError('unknown', 'request-lost'),
                          ('assessment', 'b01-none-e2'): KnownIncompleteAssessment('request-cut', 'b01-none-e2')})
    ctx, w, settled = context(tmp_path, script)
    result = campaign.run(ctx, [1], parts=('none',))
    states = result['blocks'][0]['parts']['none']['positions']
    assert states == {'b01-none-e1': 'interrupted_unknown', 'b01-none-e2': 'interrupted_known'}
    root = ctx.runtime.root / 'positions'
    unknown = read(root / 'b01-none-e1/INTERRUPTED_UNKNOWN.json')
    assert unknown['request_id'] == 'request-lost' and unknown['replay_prohibited'] and unknown['scored'] is False
    assert not (root / 'b01-none-e1/grading').exists() and ('b01-none-e1', 'request-lost') in settled
    known = read(root / 'b01-none-e2/INTERRUPTED_KNOWN.json')
    assert known['kind'] == 'position_incomplete' and known['request_ids'] == ['request-cut']
    assert read(root / 'b01-none-e2/grading/SCORE.json')['rewards']['reward'] == 0       # graded as it stood
    assert read(root / 'b01-none-e2/PUBLIC_LOCK.json')['outcome']['actor_status'] == 'interrupted_known'


def test_a_block_that_no_longer_fits_the_clock_is_not_started(tmp_path):
    ctx, w, settled = context(tmp_path, Once())
    result = campaign.run(ctx, [1, 2], parts=('none',), fits=lambda block: block == 1)
    assert [b['block'] for b in result['blocks']] == [1] and result['not_started'] == [2]
    assert not (ctx.runtime.root / 'blocks/b02').exists()


# ---- the machine layer, as far as it can be checked without Docker and without a provider ----------------------------

def test_the_lock_is_the_protocol_and_only_a_pilot_can_be_launched(monkeypatch):
    from . import runner
    assert read(p.HERE / 'LOCK.json') == json.loads(json.dumps(p.lock()))
    lock = p.lock()
    assert lock['pilot'] is True and lock['judgments'] == 'none in a pilot' and lock['cell']['blocks'] == 1
    assert lock['original']['actor_turns'] == 150 and lock['ours']['early']['chars'] == 800
    assert lock['limits'] == dict(budget_usd=10., max_requests=20000, max_tokens=300_000_000)
    assert p.WORK_SECONDS == 12 * 3600 and p.BLOCK_WORST_SECONDS < p.WORK_SECONDS - p.FINAL_MARGIN_SECONDS
    monkeypatch.setattr(p, 'PILOT', False)
    with pytest.raises(RuntimeError, match='only a pilot'):
        runner.verify_package()


def test_an_approval_must_name_this_run_and_find_clean_ledgers():
    from . import runner
    auth = dict(approved_by_user=True, run_family='rsi-ladder', run_id=p.RUN_ID, user_approval_text='x')
    clean = dict(luna=dict(own_calls=0, unresolved=[]), haiku=dict(own_calls=0, unresolved=[]))
    runner.validate_approval(auth, clean)
    for bad in (dict(auth, run_id='rsi-ladder-high-sched1'), dict(auth, run_family='opus-live-round'),
                dict(auth, approved_by_user=False), dict(auth, user_approval_text='')):
        with pytest.raises(RuntimeError, match='No approval'):
            runner.validate_approval(bad, clean)
    with pytest.raises(RuntimeError, match='already used'):
        runner.validate_approval(auth, dict(clean, luna=dict(own_calls=1, unresolved=[])))
    with pytest.raises(RuntimeError, match='open request'):
        runner.validate_approval(auth, dict(clean, haiku=dict(own_calls=0, unresolved=[dict(id='r1')])))


def test_a_practice_container_is_leased_as_an_actors_and_then_stripped(monkeypatch):
    from types import SimpleNamespace
    from rsi_share_v33 import tb2
    from . import runtime
    made, stripped = [], []
    monkeypatch.setattr(runtime.LiveFactory, 'create',
                        lambda self, image, *, role='actor', **kw: made.append((role, kw)) or SimpleNamespace(role=role))
    monkeypatch.setattr(tb2, 'prepare_practice', lambda vm, restoring=False: stripped.append((vm.role, restoring)))
    factory = object.__new__(runtime.Factory)
    for role in ('practice', 'curriculum', 'writer'):
        assert factory.create('image', role=role).role == role
    assert factory.create('snapshot', role='practice', restoring=True).role == 'practice'
    assert factory.create('image', role='target', memory_volume='v').role == 'target'
    assert factory.create('image', role='verifier', readonly=True).role == 'verifier'
    assert [m[0] for m in made] == ['actor'] * 4 + ['target', 'verifier']
    assert made[4][1] == dict(memory_volume='v') and made[5][1] == dict(readonly=True)
    assert stripped == [('practice', False), ('curriculum', False), ('writer', False), ('practice', True)]


def test_a_lane_is_rerouted_by_role_before_its_first_request():
    from types import SimpleNamespace
    from opus_hybrid_calibration_20261102.transport import Haiku as LiveHaiku, Hybrid
    from rsi_original_v1_20261109 import routing
    from rsi_share_v33 import lanes
    from . import runtime
    backend = object.__new__(Hybrid)
    backend.verifier, backend.fatal = object.__new__(LiveHaiku), threading.Event()
    lane = lanes.Lane('b01-phase1', backend.chat)
    lane.backend, lane.fatal = backend, backend.fatal
    out = runtime.routed(lane)
    assert out.name == 'b01-phase1' and out.backend is backend and out.fatal is backend.fatal
    assert type(backend) is routing.Routed and type(backend.verifier) is routing.Haiku
    assert out.send.__func__ is routing.Routed.chat


def stub_runtime(tmp_path, scripts):
    from types import SimpleNamespace
    log = []

    class VM:
        def __init__(self, role):
            self.role = role

        def run_script(self, interpreter, code, timeout=60):
            log.append((self.role, code))
            return SimpleNamespace(**scripts[self.role])

        def close(self):
            log.append((self.role, 'close'))

    class Factory:
        def create(self, image, *, role='actor', memory_volume=None):
            log.append(('create', role, memory_volume))
            return VM(role)

        def memory_volume(self, image, files):
            log.append(('volume', sorted(files)))
            return 'volume-1'

        def close(self):
            log.append(('factory', 'close'))
    return SimpleNamespace(root=tmp_path, factory=lambda position, task=None: Factory()), log


def test_the_new_preflight_checks_a_practice_container_and_a_read_only_memory(tmp_path):
    from . import preflight
    spec = dict(task='t', target_inputs=('/app/in/a.jsonl', '/app/in/b.jsonl'))
    good = dict(practice=dict(exit_code=0, stdout='task_file\n'),
                target=dict(exit_code=0, stdout=preflight.MARK + '\nREADONLY\n'))
    runtime, log = stub_runtime(tmp_path / 'ok', good)
    assert preflight.practice_check(runtime, 'image-id', spec) is True
    assert read(tmp_path / 'ok/PRACTICE_CHECK.json')['model_calls'] == 0
    assert ('create', 'practice', None) in log and ('create', 'target', 'volume-1') in log and log[-1] == ('factory', 'close')
    practice_code = next(x[1] for x in log if x[0] == 'practice' and x[1] != 'close')
    assert all(x in practice_code for x in ('/app/in/a.jsonl', '/app/in/b.jsonl', '/tests', '/solution', '/logs/verifier'))
    for broken in (dict(good, practice=dict(exit_code=3, stdout='')),
                   dict(good, target=dict(exit_code=0, stdout=preflight.MARK + '\nWRITABLE\n')),
                   dict(good, target=dict(exit_code=4, stdout=''))):
        runtime, log = stub_runtime(tmp_path / f'bad-{broken["practice"]["exit_code"]}-{broken["target"]["exit_code"]}-{len(broken["target"]["stdout"])}', broken)
        with pytest.raises(RuntimeError, match='no model request'):
            preflight.practice_check(runtime, 'image-id', spec)
        assert log[-1] == ('factory', 'close')


def test_the_effort_gate_asks_for_the_cells_effort_and_the_writers_high(tmp_path):
    from types import SimpleNamespace
    from rsi_share_v33.client import ROUTE
    from . import technical
    asked = []

    class Luna:
        def __init__(self, echo):
            self.echo = echo

        def generate(self, **kwargs):
            route = dict(ROUTE.get())
            asked.append((route['position'], route['framework_role']))
            effort = self.echo[route['framework_role']]
            return SimpleNamespace(request_id='r', response=dict(reasoning=dict(effort=effort), status='completed'),
                                   receipt=dict(normalized_usage=dict(reasoning=0)))
    runtime = SimpleNamespace(root=tmp_path / 'ok', luna=Luna(dict(technical='low', writer='high')))
    rows = technical.effort_gate(runtime)
    assert asked == [('effort-gate-actor', 'technical'), ('effort-gate-writer', 'writer')]
    assert {k: (v['asked'], v['echoed']) for k, v in rows.items()} == {
        'effort-gate-actor': ('low', 'low'), 'effort-gate-writer': ('high', 'high')}
    runtime = SimpleNamespace(root=tmp_path / 'bad', luna=Luna(dict(technical='medium', writer='high')))
    with pytest.raises(RuntimeError, match='effort asked for'):
        technical.effort_gate(runtime)

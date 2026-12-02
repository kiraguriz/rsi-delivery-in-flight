import copy
import json
import random
import sqlite3
import threading
import time
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, runner, campaign, analyze, inventory, preflight, runtime as screen_runtime
from .positions import ScreenPositions
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_static_value_20261102.test_lifecycle import FixtureRuntime, FixtureFactory, FixtureBackend, fixture_archive
from rsi_share_v33 import lanes
from llm.client import install_transport
from rsiagent_return_v3.records import claim


def jsonl(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# ---- plan and selection -------------------------------------------------------------------

def test_plan_twenty_four_positions_in_rounds_and_caps_cover_reservations():
    rows = p.positions()
    assert len(rows) == 24 and len({r['id'] for r in rows}) == 24 and len({r['seed_label'] for r in rows}) == 24
    assert [r['task'] for r in rows[:6]] == list(p.TASKS) and all(r['repeat'] == 1 for r in rows[:6])
    assert all(sum(r['task'] == t for r in rows) == 4 for t in p.TASKS) and {r['arm'] for r in rows} == {'N'}
    haiku_risk = 1.0+p.VERIFIER_OUTPUT_CAP*2.5/1e6
    assert p.LIMITS['budget_usd'] >= 4*(haiku_risk+.306)+24*.35
    assert p.LIMITS['max_tokens'] >= 4*(1_000_000+p.VERIFIER_OUTPUT_CAP+1_178_000)+24*2_500_000
    assert p.LIMITS['max_requests'] >= 24*130
    assert p.VERIFIER_OUTPUT_CAP == verifier_cap.p.VERIFIER_OUTPUT_CAP and p.CAP_RESAMPLES == verifier_cap.p.CAP_RESAMPLES
    plan = p.plan()
    json.dumps(plan)
    assert plan['no_notes'] and plan['no_automatic_additions'] and set(plan['tasks']) == set(p.TASKS)
    assert p.RUN_ID == 'opus-luna-screen2' and not p.OUTPUT.exists() and not p.INVENTORY_ROOT.exists()


def test_selection_is_reproducible_and_every_task_fits_the_runtime():
    assert random.Random(p.DRAW_SEED).sample(sorted(p.DRAW_POOL), 4) == list(p.DRAWN)
    assert p.TASKS == p.SIGNAL_TASKS+p.DRAWN and list(p.RESERVES) == sorted(set(p.DRAW_POOL)-set(p.DRAWN))
    exclusions = p.read(p.ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json')
    excluded = {t for k in ('security', 'bio') for t in exclusions[k]['tasks']}
    for name in p.TASKS+p.RESERVES:
        spec = p.task(name)   # 900 s, 2G, one CPU
        assert name not in excluded and spec['instruction'].strip() and (p.TASK_DIRS[name]/'tests').is_dir()
        assert spec['metadata']['metadata']['difficulty'] in ('medium', 'hard')
        assert spec['metadata']['metadata']['expert_time_estimate_min'] <= 480
    seen_by_luna = {'build-cython-ext', 'build-pmars', 'pytorch-model-cli', 'pytorch-model-recovery', 'cancel-async-tasks',
                    'largest-eigenval', 'configure-git-webserver', 'code-from-image', 'make-doom-for-mips',
                    'polyglot-c-py', 'raman-fitting', 'hf-model-inference', 'adaptive-rejection-sampler'}
    assert not seen_by_luna & set(p.TASKS+p.RESERVES)


@pytest.mark.parametrize('scored,successes,interrupted,cls', [
    (4, 2, 0, 'room'), (4, 1, 0, 'room'), (4, 3, 0, 'room'), (4, 4, 0, 'too_easy'), (4, 0, 0, 'too_hard'),
    (3, 1, 1, 'room'), (3, 3, 1, 'too_easy'), (3, 0, 1, 'too_hard'), (2, 1, 2, 'unreliable'), (2, 1, 0, 'incomplete'),
    (0, 0, 0, 'incomplete')])
def test_screening_class_rule(scored, successes, interrupted, cls):
    assert p.classify(scored, successes, interrupted) == cls


# ---- approval -----------------------------------------------------------------------------

def approved(**extra):
    return dict(approved_by_user=True, run_id=p.RUN_ID, user_approval_text='synthetic authorization, local test only',
                plan_sha256=p.sha(p.HERE/'PLAN.json'), freeze_sha256='frozen', accepted_retained_unknown_ids=[], **extra)


def test_unapproved_or_mismatched_package_cannot_start():
    fake = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}
    with pytest.raises(RuntimeError, match='User launch'):
        runner.validate_approval(dict(approved_by_user=False), 'frozen', fake)
    auth = approved(); auth['plan_sha256'] = 'other'
    with pytest.raises(RuntimeError, match='User launch'):
        runner.validate_approval(auth, 'frozen', fake)
    runner.validate_approval(approved(), 'frozen', fake)


def test_new_unknown_requires_explicit_acceptance_and_run_id_is_single_use():
    state = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}
    state['haiku']['unresolved'] = [dict(id='new-unknown', state='unknown', reserved_tokens=1128000, reserved_usd=1.32)]
    before = copy.deepcopy(state)
    with pytest.raises(RuntimeError, match='explicit review'):
        runner.validate_approval(approved(), 'frozen', state)
    runner.validate_approval(dict(approved(), accepted_retained_unknown_ids=['new-unknown']), 'frozen', state)
    assert state == before
    state['haiku']['unresolved'][0]['state'] = 'pending'
    with pytest.raises(RuntimeError, match='Unexpected'):
        runner.validate_approval(approved(), 'frozen', state)
    used = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}; used['luna']['own_calls'] = 1
    with pytest.raises(RuntimeError, match='already used'):
        runner.validate_approval(approved(), 'frozen', used)


# ---- twenty-four positions through the original framework loop (local replies) ------------

class OwnDrainBackend(FixtureBackend):
    def chat(self, **kwargs):
        if kwargs['model'] == 'rsi/verifier' and self.position in self.runtime.truncate:
            rid = self.position+'-verifier-cut'
            self.runtime.insert(rid, 'known')
            raise verifier_cap.CapTruncation(rid, [rid+'-a', rid+'-b', rid])
        return super().chat(**kwargs)

    def drain(self, budget=0):
        with sqlite3.connect(self.runtime.paths['luna']) as db:
            db.execute("UPDATE calls SET state='known' WHERE id='background-settlement' AND state='pending'")
            pending = db.execute("SELECT COUNT(*) FROM calls WHERE id LIKE ? AND state='pending'", (self.position+'-%',)).fetchone()[0]
        return pending == 0


class ImageFactory(FixtureFactory):
    def create(self, image, **kwargs):
        self.runtime.images_used[self.position] = image
        return super().create(image, **kwargs)


class ScreenFixtureRuntime(FixtureRuntime):
    def __init__(self, root):
        super().__init__(root)
        self.position_backends, self.truncate, self.made, self.images_used = {}, set(), {}, {}

    def factory(self, position, task=None):
        self.made[position] = task
        f = ImageFactory(self, position)
        with self.mutex: self.factories.append(f)
        return f

    def backend(self, position):
        b = OwnDrainBackend(self, position)
        with self.mutex: self.backends.append(b); self.position_backends[position] = b
        lane = lanes.Lane(position, b.chat); lane.backend = b; lane.fatal = threading.Event(); return lane


TASKS = {t: dict(instruction='Run a public process check for '+t+'.', actor_seconds=10) for t in p.TASKS}
IMAGES = {t: 'synthetic-'+t for t in p.TASKS}


def tracked(runtime, *, first_wave=None, archive=fixture_archive):
    state = dict(active=0, peak=0, starts=[]); lock = threading.Lock()

    class Tracked(ScreenPositions):
        def __call__(self, row):
            with lock:
                state['active'] += 1; state['peak'] = max(state['peak'], state['active'])
                state['starts'].append((row['id'], time.monotonic()))
                wave = first_wave if first_wave and len(state['starts']) <= first_wave.parties else None
            try:
                if wave: wave.wait(5)  # the first four must truly overlap; a fifth would raise the peak
                time.sleep(.05)
                return super().__call__(row)
            finally:
                with lock: state['active'] -= 1
    return Tracked(runtime, TASKS, IMAGES, archive=archive), state


def grade_fixture(tmp_path, observed):
    def grade(rt, row, positions):
        assert not positions.vms[row['id']].closed
        assert p.read(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json')['scores_read'] is False
        claim(tmp_path/'positions'/row['id']/'SYNTHETIC_SCORE.json', dict(real_native_grade=False))
        observed.append(row['id'])
    return grade


def test_twenty_four_positions_four_at_once_each_on_its_own_task_without_notes(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); actor, state = tracked(rt, first_wave=threading.Barrier(4)); observed = []
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.02)
        ids = [r['id'] for r in p.positions()]
        assert result == dict(completed=ids, interrupted_known=[]) and sorted(observed) == sorted(ids)
        assert campaign.accounted(result) and state['peak'] == 4 and [x[0] for x in state['starts']] == ids
        times = [x[1] for x in state['starts']]
        assert all(b-a >= .02 for a, b in zip(times, times[1:]))
        for r in p.positions():
            assert rt.made[r['id']] == r['task'] and rt.images_used[r['id']] == IMAGES[r['task']]
            assert all(e['visible_note_hashes'] == [] for e in jsonl(tmp_path/'positions'/r['id']/'DELIVERY.jsonl'))
        wire = jsonl(tmp_path/'FIXTURE_WIRE.jsonl')
        assert len({w['position'] for w in wire}) == 24 and not any('SOURCE EXPERIENCE' in w['user'] for w in wire)
        assert rt.resources.snapshot()['leases'] == [] and not rt.stop.is_set()
    finally:
        rt.close(); install_transport(None)


def test_a_cut_off_verifier_ends_only_its_own_position(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); rt.truncate = {'tune-mjcf-1'}
    actor, _ = tracked(rt); observed = []
    rows = p.positions()[:8]
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.01, rows=rows)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i != 'tune-mjcf-1'], interrupted_known=['tune-mjcf-1'])
        assert campaign.accounted(result, rows) and not rt.stop.is_set()
        record = p.read(tmp_path/'positions/tune-mjcf-1/INTERRUPTED_KNOWN.json')
        assert record['scored'] is False and record['task'] == 'tune-mjcf' and len(record['request_ids']) == 3
        assert not (tmp_path/'position_locks/tune-mjcf-1').exists() and rt.resources.snapshot()['leases'] == []
    finally:
        rt.close(); install_transport(None)


def test_any_other_position_failure_stops_unstarted_positions(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); started = []

    def actor(row):
        started.append(row['id'])
        if row['id'] == 'git-multibranch-1':
            raise RuntimeError('synthetic first position failure')
        while not rt.stop.is_set():
            time.sleep(.01)
        raise RuntimeError('Original run deadline/stop reached')
    try:
        with pytest.raises(RuntimeError, match='synthetic'):
            campaign.run(rt, images=IMAGES, actor=actor, stagger=.01)
        assert rt.stop.is_set() and 'tune-mjcf-1' not in started and len(started) <= 4
    finally:
        rt.close()


def lock_files(root, pid, visible, decisions=True):
    folder = root/'positions'/pid
    claim(folder/'PUBLIC_LOCK.json', dict(scores_read=False, public_artifacts={}))
    (folder/'DELIVERY.jsonl').write_text(json.dumps(dict(visible_note_hashes=visible)))
    if decisions:
        (folder/'DECISIONS.jsonl').write_text('{}')
    claim(folder/'candidate/BEFORE_GRADING.json', dict(fixture_only=True))


def test_lock_refuses_any_note_and_accepts_an_actor_without_programs(tmp_path):
    rt = SimpleNamespace(root=tmp_path, combined=None, run_id='offline')
    lock_files(tmp_path, 'regex-a', ['abc'])
    with pytest.raises(RuntimeError, match='received a note'):
        campaign.lock_position(rt, dict(id='regex-a', task='tune-mjcf'), None)
    lock_files(tmp_path, 'regex-b', [], decisions=False)
    value = campaign.lock_position(rt, dict(id='regex-b', task='tune-mjcf'), None)
    assert value['scores_read'] is False and value['decisions_sha256'] is None


def test_native_grade_uses_the_positions_own_task(monkeypatch, tmp_path):
    from rsi_share_v33 import tb2
    seen = []
    monkeypatch.setattr(tb2, 'grade', lambda vm, root, lock, task: (seen.append(task), dict(rewards=dict(reward=0)))[1])
    rt = SimpleNamespace(root=tmp_path)
    for t in ('tune-mjcf', 'git-multibranch'):
        row = dict(id=t+'-2', task=t)
        claim(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json', dict(scores_read=False))
        claim(tmp_path/'positions'/row['id']/'PUBLIC_LOCK.json', dict(scores_read=False))
        assert campaign.native_grade(rt, row, SimpleNamespace(vms={row['id']: object()})) == 0
    assert [s['task'] for s in seen] == ['tune-mjcf', 'git-multibranch']
    assert seen[0]['dir'] == str(p.TASK_DIRS['tune-mjcf']) and seen[0]['metadata']['verifier']['timeout_sec'] == 900


def test_runtime_caps_every_position_verifier(monkeypatch):
    from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime
    lane = SimpleNamespace(backend=SimpleNamespace(verifier=SimpleNamespace(output_cap=128000)))
    monkeypatch.setattr(LiveRuntime, 'backend', lambda self, position: lane, raising=False)
    rt = object.__new__(screen_runtime.Runtime)
    assert rt.backend('tune-mjcf-1') is lane and lane.backend.verifier.output_cap == p.VERIFIER_OUTPUT_CAP


# ---- preflight ----------------------------------------------------------------------------

def test_preflight_requires_every_local_image_and_no_grading_material(tmp_path):
    made = []

    class VM:
        def __init__(self, dirty): self.dirty = dirty
        def run_script(self, lang, code, timeout):
            assert lang == 'bash' and code == preflight.CLEAN
            return SimpleNamespace(exit_code=1 if self.dirty else 0)

    class Factory:
        def __init__(self, name, missing, dirty):
            self.name, self.missing, self.dirty, self.closed = name, missing, dirty, False
            self.docker = self
        def call(self, *args, **kwargs):
            assert args[:2] == ('image', 'inspect') and '--format' in args
            return SimpleNamespace(stdout=b'' if self.name in self.missing else ('sha256:'+self.name+'\n').encode())
        def create(self, image, role): assert role == 'preflight'; return VM(self.name in self.dirty)
        def close(self): self.closed = True

    def runtime(missing=(), dirty=()):
        def factory(position, task):
            assert position == 'preflight-'+task
            f = Factory(task, missing, dirty); made.append(f); return f
        return SimpleNamespace(root=tmp_path, factory=factory)

    images = preflight.run(runtime())
    assert images == {t: 'sha256:'+t for t in p.TASKS} and all(f.closed for f in made)
    assert p.read(tmp_path/'PREFLIGHT.json')['model_calls'] == 0
    with pytest.raises(RuntimeError, match='no automatic pull'):
        preflight.run(runtime(missing={'tune-mjcf'}))
    with pytest.raises(RuntimeError, match='Nonpublic'):
        preflight.run(runtime(dirty={'sqlite-db-truncate'}))
    assert all(f.closed for f in made)


# ---- image inventory ----------------------------------------------------------------------

def inventory_setup(monkeypatch, tmp_path, *, running=False, missing=(), stop_ok=True):
    monkeypatch.setattr(p, 'INVENTORY_ROOT', tmp_path/'inventory')
    tmp_path.mkdir(parents=True, exist_ok=True)
    locks = [tmp_path/'l1', tmp_path/'l2']
    for f in locks: f.write_text('')
    monkeypatch.setattr(inventory, 'LOCKS', locks)
    calls = []; state = dict(up=running)
    def shell(root, name, args, timeout=180):
        calls.append(tuple(args))
        if args[1] == 'status':
            return SimpleNamespace(returncode=0 if state['up'] else 1, stdout='', stderr='' if state['up'] else 'tb2 not running')
        if args[1] == 'start': state['up'] = True
        if args[1] == 'stop' and stop_ok: state['up'] = False
        if 'inspect' in args:
            ref = args[args.index('inspect')+1]
            name = next(t for t in p.TASK_DIRS if p.task(t)['image'] == ref)
            if name in missing: return SimpleNamespace(returncode=1, stdout='', stderr='No such image')
            return SimpleNamespace(returncode=0, stdout='sha256:'+name+' 123456789\n', stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(inventory, 'shell', shell)
    return calls


def test_inventory_records_every_image_and_always_stops_the_vm(monkeypatch, tmp_path):
    calls = inventory_setup(monkeypatch, tmp_path)
    assert inventory.main() == 0
    [result] = list((tmp_path/'inventory').glob('*/RESULT.json'))
    value = p.read(result)
    assert value['passed'] and value['model_http'] == 0 and set(value['images']) == set(p.TASKS+p.RESERVES)
    assert value['images']['tune-mjcf'] == dict(ref=p.task('tune-mjcf')['image'], present=True, id='sha256:tune-mjcf', size=123456789)
    assert [c[1] for c in calls if c[0].endswith('colima')] == ['status', 'start', 'stop', 'status']
    starts = [c for c in calls if c[1] == 'start']; assert starts[0][-4:] == ('--cpu', '6', '--memory', '6')
    assert not any(c[-3:-1] == ('run', '-d') or 'create' in c for c in calls)


def test_inventory_reports_a_missing_screened_image_and_refuses_a_running_vm(monkeypatch, tmp_path):
    inventory_setup(monkeypatch, tmp_path, missing={'tune-mjcf', 'regex-log'})
    assert inventory.main() == 1
    value = p.read(next((tmp_path/'inventory').glob('*/RESULT.json')))
    assert value['passed'] is False and value['screened_present']['tune-mjcf'] is False
    assert value['images']['regex-log']['present'] is False and value['images']['git-multibranch']['present']
    calls = inventory_setup(monkeypatch, tmp_path/'second', running=True)
    with pytest.raises(RuntimeError, match='not confirmed stopped'):
        inventory.main()
    assert not any(c[1] == 'start' for c in calls)


def test_inventory_flags_an_unverified_stop(monkeypatch, tmp_path):
    inventory_setup(monkeypatch, tmp_path, stop_ok=False)
    assert inventory.main() == 1
    assert 'VM stop not verified' in p.read(next((tmp_path/'inventory').glob('*/RESULT.json')))['errors']


# ---- analysis -----------------------------------------------------------------------------

def test_summary_classes_each_task_by_the_fixed_rule():
    rewards = {'git-multibranch': [1, 0, 1, 1], 'nginx-request-logging': [1, 1, 1, 1], 'log-summary-date-ranges': [0, 0, 0, 0],
               'multi-source-data-merger': [1, None, 0, 1], 'tune-mjcf': [None, None, 1, 0], 'sqlite-db-truncate': [1, 0, 0, 0]}
    rows = []
    for r in p.positions():
        reward = rewards[r['task']][r['repeat']-1]
        rows.append(dict(r, reward=reward, interrupted_known=reward is None, tokens=1000*r['repeat'], wall_secs=100.,
                         actor_status='done', inspections=1))
    out = analyze.summary(rows)
    assert {t: v['cls'] for t, v in out.items()} == {'git-multibranch': 'room', 'nginx-request-logging': 'too_easy',
        'log-summary-date-ranges': 'too_hard', 'multi-source-data-merger': 'room', 'tune-mjcf': 'unreliable',
        'sqlite-db-truncate': 'room'}
    assert out['multi-source-data-merger']['scored'] == 3 and out['git-multibranch']['median_tokens'] == 2500


def test_disk_receipt_is_required_to_match_durable_ledger(monkeypatch, tmp_path):
    db = tmp_path/'ledger.sqlite'; root = tmp_path/'run'; receipt = dict(state='known', usage=dict(total_tokens=7))
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE calls (id TEXT,run_id TEXT,receipt TEXT)')
        conn.execute('INSERT INTO calls VALUES (?,?,?)', ('one', p.RUN_ID, json.dumps(receipt)))
    monkeypatch.setattr(p, 'LEDGERS', dict(haiku=db)); monkeypatch.setattr(p, 'OUTPUT', root)
    disk = root/'transport/haiku/requests/one/CLIENT_RECEIPT.json'; disk.parent.mkdir(parents=True)
    disk.write_text(json.dumps(receipt)); finance = dict(providers=dict(haiku=dict(rows=[dict(id='one')])))
    assert len(analyze.reconcile_disk_receipts(finance)) == 1
    disk.write_text(json.dumps(dict(state='unknown')))
    with pytest.raises(RuntimeError, match='mismatch'):
        analyze.reconcile_disk_receipts(finance)


# ---- runner -------------------------------------------------------------------------------

def owner_setup(monkeypatch, tmp_path, *, admission_ok=True, vm_memory=6, failure='none'):
    import opus_resource_admission_v2_20261103.admission as pressure
    from . import technical, diagnostics
    root = tmp_path/'run'; monkeypatch.setattr(p, 'OUTPUT', root); monkeypatch.setattr(p, 'ADMISSION_ROOT', tmp_path/'admission')
    locks = [tmp_path/'lock1', tmp_path/'lock2']
    for f in locks: f.write_text('')
    monkeypatch.setattr(runner, 'LOCKS', locks); monkeypatch.setattr(runner, 'verify_package', lambda: 'frozen')
    state = {k: dict(own_calls=0, unresolved=[], historical=[]) for k in p.LEDGERS}
    monkeypatch.setattr(runner, 'ledger_state', lambda: state)
    auth = tmp_path/'approved.json'; auth.write_text(json.dumps(approved()))
    def baseline(*a, **k):
        if not admission_ok: raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
        return {'passed': True}
    monkeypatch.setattr(pressure, 'host_baseline', baseline)
    calls = []; created = []; scientific = []
    def shell(args, **kwargs):
        calls.append(tuple(args))
        if args[1] == 'status': return SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running')
        if args[1] == 'list': return SimpleNamespace(returncode=0, stdout=json.dumps(dict(name='tb2', status='Running', memory=vm_memory*1024**3, cpus=6)), stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(runner.subprocess, 'run', shell)
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *a, **k: SimpleNamespace(terminate=lambda: None, wait=lambda **k: None))
    monkeypatch.setattr(runner.signal, 'signal', lambda *a: None)
    monkeypatch.setattr(pressure, 'PressureMonitor', lambda *a: SimpleNamespace(start=lambda: None, close=lambda: None, settle=lambda *a: {'passed': True}))
    def make(*args, **kw):
        rt = FixtureRuntime(args[0]); rt.finish('background-settlement', 'known'); return rt
    monkeypatch.setattr(screen_runtime, 'Runtime', make)
    def qualify(rt):
        if failure == 'preflight': raise RuntimeError('synthetic preflight failure')
        claim(rt.root/'PREFLIGHT.json', dict(passed=True, synthetic=True)); return dict(IMAGES)
    monkeypatch.setattr(preflight, 'run', qualify)
    def clients(*a, **k):
        created.append(k); return SimpleNamespace(), SimpleNamespace(opener=None), None
    monkeypatch.setattr(verifier_cap, 'create_clients', clients)
    monkeypatch.setattr(diagnostics, 'install', lambda *a: None)
    def transport(rt):
        if failure == 'technical': raise RuntimeError('synthetic transport failure')
    monkeypatch.setattr(technical, 'run', transport)
    def run(rt, images):
        scientific.append(images)
        return dict(completed=[x['id'] for x in p.positions()][:-1], interrupted_known=[p.positions()[-1]['id']])
    monkeypatch.setattr(campaign, 'run', run)
    return auth, root, calls, created, scientific


def test_noisy_host_leaves_run_identity_unused(monkeypatch, tmp_path):
    auth, root, calls, created, scientific = owner_setup(monkeypatch, tmp_path, admission_ok=False)
    assert runner.main(auth) == 1
    assert not root.exists() and not created and not scientific and all(c[1] == 'status' for c in calls)
    failures = list((tmp_path/'admission').glob('*/FAILURE.json'))
    assert len(failures) == 1 and p.read(failures[0])['run_identity_unused'] is True


@pytest.mark.parametrize('failure,vm_memory', [('none', 6), ('preflight', 6), ('technical', 6), ('vm', 10)])
def test_owner_cleanup_and_model_boundary(monkeypatch, tmp_path, failure, vm_memory):
    auth, root, calls, created, scientific = owner_setup(monkeypatch, tmp_path, vm_memory=vm_memory, failure=failure)
    code = runner.main(auth)
    assert code == (0 if failure == 'none' else 1)
    assert bool(created) == (failure not in ('preflight', 'vm'))
    if created:
        assert created[0]['run_id'] == p.RUN_ID and created[0]['limits'] == p.LIMITS
    assert bool(scientific) == (failure == 'none')
    assert any(x[1] == 'stop' for x in calls) and p.read(root/'CLEANUP.json')['passed'] is True
    starts = [c for c in calls if c[1] == 'start']; assert starts and starts[0][-4:] == ('--cpu', '6', '--memory', '6')
    terminal = p.read(root/'TERMINAL.json')
    assert terminal['all_positions_accounted'] is (failure == 'none')
    if failure == 'none':
        assert scientific[0] == IMAGES and p.read(root/'MODEL_GATE.json')['images'] == IMAGES


def test_technical_gate_uses_the_local_receiving_image_and_the_cap():
    from . import technical
    assert technical.IMAGE == p.IMAGE
    src = (p.HERE/'technical.py').read_text()
    assert 'output_cap=p.VERIFIER_OUTPUT_CAP' in src and "mkdir -p /app && cat > '+MARKER_PATH" in src

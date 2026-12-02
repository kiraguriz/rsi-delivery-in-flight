import json
import sqlite3
import threading
import time
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, mechanism, campaign, runner, analyze, runtime as live_runtime
from opus_static_value_20261102.test_lifecycle import FixtureRuntime, FixtureFactory, FixtureVM, fixture_archive
from opus_transfer_live_20261102.mechanism import CURRENT
from rsiagent_return_v3.records import claim, event
from rsiagent_return_v3.tests.test_adapters import Trace
from rsi_share_v33 import lanes
from llm.client import install_transport


class SourceVM(FixtureVM):
    def run_script(self, lang, code, **kwargs):
        if 'FAILSTEP' in code:
            return Trace(stdout='curl: (22) The requested URL returned error: 403 Forbidden', exit_code=22, secs=0, timed_out=False)
        return super().run_script(lang, code, **kwargs)


class LiveFactory(FixtureFactory):
    def create(self, image, **kwargs):
        vm = super().create(image, **kwargs)
        if self.position == 'source-1':
            vm.__class__ = SourceVM
        return vm


class LiveBackend:
    def __init__(self, runtime, position):
        self.runtime, self.position, self.counts = runtime, position, {}
        self.fatal = threading.Event()

    def chat(self, **kwargs):
        role = 'verifier' if kwargs['model'] == 'rsi/verifier' else 'actor'
        n = self.counts.get(role, 0)+1; self.counts[role] = n
        rid = f'{self.position}-{role}-{n}'
        self.runtime.insert(rid, 'pending')
        if role == 'actor':
            if self.position.startswith('L') and n == 2:
                deadline = time.time()+5
                while not self.runtime.board_ref.snapshot() and time.time() < deadline:
                    time.sleep(.01)
            user = CURRENT.get().inject(kwargs['user'])
            event(self.runtime.root/'FIXTURE_WIRE.jsonl', 'local_request', position=self.position, ordinal=n, user=user)
            if self.position == 'source-1':
                steps = {1: dict(program=dict(lang='bash', code='FAILSTEP')), 2: dict(program=dict(lang='bash', code='printf fixed'))}
            else:
                steps = {1: dict(program=dict(lang='bash', code='printf receiver-one')),
                         2: dict(program=dict(lang='bash', code='printf receiver-two'))}
            answer = steps.get(n) or dict(done=dict(checks=[dict(desc='Public process witness', probe='ps -eo pid,comm | head -n 5 && echo PASS')]))
        else:
            answer = dict(program=dict(lang='bash', code='printf independent')) if n == 1 else \
                dict(program=dict(lang='verifier-report', code='VERDICT: PASS\nSynthetic public observation only.'))
        self.runtime.finish(rid, 'known')
        return json.dumps(answer)

    def drain(self, budget=0):
        with sqlite3.connect(self.runtime.paths['luna']) as db:
            db.execute("UPDATE calls SET state='known' WHERE id='background-settlement' AND state='pending'")
            pending = db.execute("SELECT COUNT(*) FROM calls WHERE id LIKE ? AND state='pending'", (self.position+'-%',)).fetchone()[0]
        return pending == 0

    def request_drain(self):
        pass


class LiveFixtureRuntime(FixtureRuntime):
    def __init__(self, root):
        super().__init__(root); self.position_backends = {}; self.board_ref = None

    def factory(self, position, **kwargs):
        f = LiveFactory(self, position)
        with self.mutex: self.factories.append(f)
        return f

    def backend(self, position):
        b = LiveBackend(self, position)
        with self.mutex: self.backends.append(b); self.position_backends[position] = b
        lane = lanes.Lane(position, b.chat); lane.backend = b; lane.fatal = b.fatal
        return lane


def fake_generate(calls):
    def generate(evidence):
        calls.append(evidence['trigger'])
        assert 'FAILSTEP' in evidence['text'] or evidence['trigger']['kind'] == 'source_end'
        note = 'Observed: deployment returned 403 until web-root permissions were corrected; verify readable paths.' \
            if evidence['trigger']['kind'] == 'fault_fix' else ''
        return json.dumps(dict(note=note)), dict(fake=True), 'fake-'+str(len(calls))
    return generate


def actor_for(rt, calls):
    live = mechanism.LivePositions(rt, archive=fixture_archive, generate=fake_generate(calls),
                                   tasks={p.TASK: dict(instruction='Run a public check.', actor_seconds=20, image='synthetic'),
                                          p.SOURCE_TASK: dict(instruction='Run a public source check.', actor_seconds=20, image='synthetic')})
    rt.board_ref = live.board
    return live


def test_trigger_fires_once_per_fault_then_fix_and_ignores_plain_success():
    t = mechanism.Trigger()
    assert t.observe('all good', dict(exit_code=0)) is None
    assert t.observe('ls: cannot access x: No such file or directory', dict(exit_code=2)) is None
    assert t.observe('HTTP/1.1 403 Forbidden', dict(exit_code=0)) is None
    fired = t.observe('deployed', dict(exit_code=0))
    assert fired == dict(kind='fault_fix', observation=4, failures_before=2)
    assert t.observe('still fine', dict(exit_code=0)) is None
    assert mechanism.failed('', dict(exit_code=0, timed_out=True)) and not mechanism.failed('error_log path set', dict(exit_code=0))


def test_writer_is_asynchronous_one_in_flight_coalesces_and_caps(tmp_path):
    rt = SimpleNamespace(root=tmp_path, guard=lambda: None)
    board = mechanism.Board(tmp_path); started = threading.Event(); release = threading.Event(); seen = []
    def slow(evidence):
        seen.append(evidence['trigger']); started.set(); release.wait(5)
        return json.dumps(dict(note='')), {}, 'r'
    (tmp_path/'positions/source-1/actor').mkdir(parents=True)
    w = mechanism.Writer(rt, board, tmp_path/'positions/source-1', max_calls=3, generate=slow)
    t0 = time.time(); w.request(dict(kind='fault_fix', observation=1))
    assert time.time()-t0 < .5 and started.wait(2)
    w.request(dict(kind='fault_fix', observation=2)); w.request(dict(kind='fault_fix', observation=3))
    release.set(); w.finish(timeout=5)
    assert [x.get('observation') for x in seen] == [1, 3, None] and seen[-1]['kind'] == 'source_end'
    assert w.calls == 3 and board.source_ended
    w2 = mechanism.Writer(rt, mechanism.Board(tmp_path/'b2'), tmp_path/'positions/source-1', max_calls=0, generate=slow)
    w2.request(dict(kind='fault_fix', observation=1)); assert w2.calls == 0


def test_source_fault_fix_note_reaches_live_receivers_only(tmp_path):
    rt = LiveFixtureRuntime(tmp_path); calls = []; graded = []
    def grade(r, row, positions):
        assert p.read(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json')['scores_read'] is False
        claim(tmp_path/'positions'/row['id']/'SYNTHETIC_SCORE.json', dict(real_native_grade=False)); graded.append(row['id'])
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, actor=actor_for(rt, calls), grade=grade, stagger=.01)
        assert result == ['source-1', 'L1', 'N1', 'L2'] and sorted(graded) == ['L1', 'L2', 'N1']
        assert [c['kind'] for c in calls] == ['fault_fix', 'source_end']
        wire = [json.loads(x) for x in (tmp_path/'FIXTURE_WIRE.jsonl').read_text().splitlines()]
        note = 'web-root permissions were corrected'
        for pos in ('L1', 'L2'):
            requests = [w for w in wire if w['position'] == pos]
            # Delivered once, on the first request after publication (which may be the first request).
            assert sum(note in w['user'] for w in requests) == 1
        assert not any(note in w['user'] for w in wire if w['position'] in ('N1', 'source-1'))
        assert p.read(tmp_path/'AUTO_NOTES.json')['notes'][0]['provenance']['checkpoint'] == 'fault_fix'
        assert not (tmp_path/'positions/source-1/RESULT.json').exists()
        assert rt.resources.snapshot()['leases'] == []
    finally:
        rt.close(); install_transport(None)


def test_m1_requires_pre_end_fault_fix_delivery_with_later_work(tmp_path):
    rows = [dict(id='L1', arm='L', started=100., ended=400.)]
    notes = [dict(id='n1', provenance=dict(checkpoint='fault_fix'))]
    folder = tmp_path/'positions/L1'; folder.mkdir(parents=True)
    events = [dict(kind='actor_request', ordinal=1, note_ids=[], sent_at=110., source_ended=False),
              dict(kind='actor_request', ordinal=2, note_ids=['n1'], sent_at=200., source_ended=False),
              dict(kind='actor_request', ordinal=3, note_ids=[], sent_at=250., source_ended=False),
              dict(kind='subsequent_program', note_ids_available=['n1'], time=251.)]
    (folder/'DELIVERY.jsonl').write_text('\n'.join(json.dumps(e) for e in events))
    timeline = analyze.delivery_timeline(tmp_path, rows, notes)
    assert timeline == [dict(position='L1', note='n1', trigger='fault_fix', request_ordinal=2,
        delivered_after_receiver_start=100.0, receiver_seconds_remaining=200.0, later_actor_requests=1,
        later_programs=1, source_ended_at_delivery=False)]


def test_noisy_host_leaves_live_identity_unused(monkeypatch, tmp_path):
    import opus_resource_admission_v2_20261103.admission as pressure
    monkeypatch.setattr(p, 'OUTPUT', tmp_path/'run'); monkeypatch.setattr(p, 'ADMISSION_ROOT', tmp_path/'admission')
    locks = [tmp_path/'l1', tmp_path/'l2']
    for f in locks: f.write_text('')
    monkeypatch.setattr(runner, 'LOCKS', locks); monkeypatch.setattr(runner, 'verify_package', lambda: 'frozen')
    monkeypatch.setattr(runner, 'ledger_state', lambda: {k: dict(own_calls=0, unresolved=[], historical=[]) for k in p.LEDGERS})
    monkeypatch.setattr(runner.subprocess, 'run', lambda args, **k: SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running'))
    def noisy(*a, **k): raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
    monkeypatch.setattr(pressure, 'host_baseline', noisy)
    auth = tmp_path/'auth.json'
    auth.write_text(json.dumps(dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'),
        freeze_sha256='frozen', user_approval_text='synthetic', accepted_retained_unknown_ids=[])))
    assert runner.main(auth) == 1 and not (tmp_path/'run').exists()


def test_owner_path_wires_preflight_source_image_into_live_positions(monkeypatch, tmp_path):
    import opus_transfer_hybrid_20261102.transport as providers
    import opus_resource_admission_v2_20261103.admission as pressure
    from . import preflight, technical, diagnostics
    monkeypatch.setattr(p, 'OUTPUT', tmp_path/'run'); monkeypatch.setattr(p, 'ADMISSION_ROOT', tmp_path/'admission')
    locks = [tmp_path/'l1', tmp_path/'l2']
    for f in locks: f.write_text('')
    monkeypatch.setattr(runner, 'LOCKS', locks); monkeypatch.setattr(runner, 'verify_package', lambda: 'frozen')
    monkeypatch.setattr(runner, 'ledger_state', lambda: {k: dict(own_calls=0, unresolved=[], historical=[]) for k in p.LEDGERS})
    calls = []
    def shell(args, **k):
        calls.append(tuple(args))
        if args[1] == 'status': return SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running')
        if args[1] == 'list': return SimpleNamespace(returncode=0, stdout=json.dumps(dict(name='tb2', status='Running', memory=6*1024**3, cpus=6)), stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(runner.subprocess, 'run', shell)
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *a, **k: SimpleNamespace(terminate=lambda: None, wait=lambda **k: None))
    monkeypatch.setattr(runner.signal, 'signal', lambda *a: None)
    monkeypatch.setattr(pressure, 'host_baseline', lambda *a, **k: {'passed': True})
    monkeypatch.setattr(pressure, 'PressureMonitor', lambda *a: SimpleNamespace(start=lambda: None, close=lambda: None, settle=lambda *a: {'passed': True}))
    def make(*args, **kw):
        rt = FixtureRuntime(args[0]); rt.finish('background-settlement', 'known'); return rt
    monkeypatch.setattr(live_runtime, 'Runtime', make)
    monkeypatch.setattr(preflight, 'run', lambda rt: (claim(rt.root/'PREFLIGHT.json', dict(passed=True)), dict(id='sha256:source'))[1])
    monkeypatch.setattr(providers, 'create_clients', lambda *a, **k: (SimpleNamespace(), SimpleNamespace(opener=None), None))
    monkeypatch.setattr(diagnostics, 'install', lambda *a: None)
    monkeypatch.setattr(technical, 'run', lambda rt: None)
    seen = {}
    def run(rt, actor=None):
        seen['images'] = actor.images; return [r['id'] for r in p.positions()]
    monkeypatch.setattr(campaign, 'run', run)
    auth = tmp_path/'auth.json'
    auth.write_text(json.dumps(dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'),
        freeze_sha256='frozen', user_approval_text='synthetic', accepted_retained_unknown_ids=[])))
    assert runner.main(auth) == 0
    assert seen['images'] == {p.TASK: p.IMAGE, p.SOURCE_TASK: 'sha256:source'}
    assert p.read(tmp_path/'run/CLEANUP.json')['passed'] and any(c[1] == 'stop' for c in calls)


def test_plan_is_a_mechanism_calibration_with_four_fixed_positions():
    plan = p.plan()
    assert [r['id'] for r in plan['positions']] == ['source-1', 'L1', 'N1', 'L2'] and plan['no_effect_claim']
    assert plan['writer']['max_calls'] == 8 and p.LIMITS['budget_usd'] >= 5*1.32
    assert not p.OUTPUT.exists() and p.SOURCE_TASK not in json.dumps(p.read(p.ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json')['security'])


def test_source_verifier_probe_request_is_refused_not_raised():
    from opus_git_probe_fix_20261102.runtime import Verifier as ProbeVerifier
    code = 'rsi-calibration-probe \'{"op":"git_workflow"}\''
    vm = SimpleNamespace(factory=SimpleNamespace(task=p.SOURCE_TASK, probe_count=0))
    old = object.__new__(ProbeVerifier); old._vm = vm
    with pytest.raises(ValueError, match='Probe does not match public task'):
        old._run_isolated('bash', 'sh', code, 10)  # what stopped opus-git-live1
    new = object.__new__(live_runtime.Verifier); new._vm = vm
    trace = new._run_isolated('bash', 'sh', code, 10)
    assert trace.exit_code == 126 and live_runtime.REFUSAL in trace.stdout
    plain = object.__new__(live_runtime.Verifier); plain._vm = SimpleNamespace(factory=SimpleNamespace(task=p.TASK))
    import opus_git_probe_fix_20261102.runtime as probe_runtime
    seen = []
    original = probe_runtime.Verifier._run_isolated
    try:
        probe_runtime.Verifier._run_isolated = lambda self, *a: seen.append(a) or 'delegated'
        assert plain._run_isolated('bash', 'sh', code, 10) == 'delegated' and len(seen) == 1
    finally:
        probe_runtime.Verifier._run_isolated = original

import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from rsiagent_return_v3.bootstrap import activate
activate()
from . import probe


def vm(root, stdout=b'', stderr=b'', returncode=0):
    calls = []
    def call(*args, **kwargs):
        calls.append((args, kwargs))
        assert kwargs['data'].startswith(b'set -eu\nrunuser -u ubuntu -- bash')
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)
    factory = SimpleNamespace(task=probe.TASK, output=root, probe_count=0,
        guard=lambda: None, docker=SimpleNamespace(call=call))
    return SimpleNamespace(name='offline-fixture', factory=factory, calls=calls)


def test_actual_missing_account_failure_is_retained_without_controller_exception(tmp_path):
    original = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/opus-git-static2/positions/p1-M/WORKLOAD_PROBES/01')
    stderr = (original / 'STDERR.raw').read_bytes()
    candidate = vm(tmp_path, stderr=stderr, returncode=1)
    trace = probe.execute_probe(candidate, 'git_workflow')
    output = tmp_path / 'WORKLOAD_PROBES/01'
    assert 'PROBE_UNVERIFIED' in trace.stdout and trace.exit_code == 1
    assert (output / 'STDERR.raw').read_bytes() == stderr
    assert not json.loads((output / 'RESULT.json').read_text())['identity_established']


@pytest.mark.parametrize('stdout,exit_code,identity,complete', [
    (b'WORKFLOW_USER=ubuntu\nWORKFLOW_UID=1000\npublic observation\n', 0, True, True),
    (b'WORKFLOW_USER=ubuntu\nWORKFLOW_UID=1000\npermission denied\n', 1, True, False),
    (b'WORKFLOW_USER=root\nWORKFLOW_UID=0\n', 0, False, False),
    (b'WORKFLOW_USER=user\nWORKFLOW_UID=1000\n', 0, False, False),
    (b'some output\nWORKFLOW_USER=ubuntu\nWORKFLOW_UID=1000\n', 0, False, False),
    (b'WORKFLOW_USER=ubuntu\nWORKFLOW_UID=0\n', 0, False, False),
    (b'WORKFLOW_USER=ubuntu\nWORKFLOW_UID=not-a-number\n', 0, False, False),
    (b'WORKFLOW_USER=ubuntu\n', 0, False, False),
])
def test_identity_and_failed_workload_are_distinct_observations(tmp_path, stdout, exit_code, identity, complete):
    candidate = vm(tmp_path, stdout=stdout, returncode=exit_code)
    trace = probe.execute_probe(candidate, 'git_workflow')
    recorded = json.loads((tmp_path / 'WORKLOAD_PROBES/01/RESULT.json').read_text())
    assert recorded['observation_complete'] is complete and recorded['native_score'] is False
    assert recorded['identity_established'] is identity
    assert trace.exit_code == (exit_code if recorded['identity_established'] else exit_code or 126)


def test_probe_limit_and_guard_still_block_execution(tmp_path):
    candidate = vm(tmp_path, stdout=b'WORKFLOW_USER=ubuntu\nWORKFLOW_UID=1000\n')
    inspection = SimpleNamespace()
    probe.execute_probe(candidate, 'git_workflow', inspection)
    probe.execute_probe(candidate, 'git_workflow', inspection)
    with pytest.raises(ValueError, match='Two public'):
        probe.execute_probe(candidate, 'git_workflow', inspection)
    assert len(candidate.calls) == 2
    def stopped():
        raise RuntimeError('original budget stop')
    candidate.factory.guard = stopped
    with pytest.raises(RuntimeError, match='original budget stop'):
        probe.execute_probe(candidate, 'git_workflow', SimpleNamespace())
    assert len(candidate.calls) == 2


def test_original_framework_gets_incomplete_observation_and_can_publish_report(tmp_path):
    from .preflight import framework_probe
    from verifier_evidence_20261102.technical import VM as FixtureVM
    from core.verifier_runtime import AgenticVerifierExecutor
    from llm.client import install_transport
    from rsi_share_v33 import lanes
    from .runtime import Verifier
    class Executor(AgenticVerifierExecutor):
        _run_isolated = Verifier._run_isolated
        def _ensure_workspace(self, timeout): return None
        def close(self): self._closed = True
    class Candidate(FixtureVM):
        def make_verifier_executor(self, vm, **kwargs): return Executor(vm, **kwargs)
    candidate = Candidate(tmp_path)
    holder = vm(tmp_path, stderr=b'runuser: user ubuntu does not exist\n', returncode=1)
    candidate.factory = holder.factory
    candidate.name = holder.name
    install_transport(lanes.Router())
    try:
        framework_probe(candidate, tmp_path / 'framework')
    finally:
        install_transport(None)
    assert json.loads((tmp_path / 'framework/RESULT.json').read_text())['passed'] is True
    assert (tmp_path / 'WORKLOAD_PROBES/01/STDERR.raw').read_bytes().startswith(b'runuser:')


def test_image_account_gate_precedes_fixture_installation(tmp_path):
    from . import preflight
    programs = []
    closed = []
    def run_script(lang, code, **kwargs):
        programs.append(code)
        if code.startswith('test ! -e /tests'):
            return SimpleNamespace(stdout='', exit_code=0)
        assert code == 'id -u ubuntu', 'Fixture mutated the image before checking its account'
        return SimpleNamespace(stdout='', exit_code=1)
    candidate = SimpleNamespace(run_script=run_script)
    factory = SimpleNamespace(output=tmp_path / 'preflight',
        docker=SimpleNamespace(call=lambda *a: SimpleNamespace(stdout=(preflight.p.IMAGE+'\n').encode())),
        create=lambda *a, **kw: candidate, close=lambda: closed.append(True))
    runtime = SimpleNamespace(root=tmp_path, factory=lambda *a: factory)
    with pytest.raises(RuntimeError, match='before fixture setup'):
        preflight.run(runtime)
    assert len(programs) == 2 and closed == [True]
    assert not (tmp_path / 'PREFLIGHT.json').exists()

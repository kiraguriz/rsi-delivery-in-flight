"""Keep a failed public workload observation inside the verifier conversation."""
from pathlib import Path
import time

from rsiagent_return_v3.records import claim, sha, utc

HERE = Path(__file__).resolve().parent
LOGIN = 'ubuntu'
TASK = 'configure-git-webserver'


def execute_probe(vm, op, inspection=None):
    from core.verifier_runtime import _trace
    factory = vm.factory
    if op != 'git_workflow' or factory.task != TASK:
        raise ValueError('Probe does not match public task')
    used = getattr(inspection, '_workload_probes', 0) if inspection is not None else factory.probe_count
    if used >= 2:
        raise ValueError('Two public workload probes already used in this inspection')
    factory.guard()
    factory.probe_count += 1
    if inspection is not None:
        inspection._workload_probes = used + 1
    root = factory.output / 'WORKLOAD_PROBES' / f'{factory.probe_count:02d}'
    script = HERE / 'git_workflow.sh'
    claim(root / 'REQUEST.json', dict(utc=utc(), op=op, script_sha256=sha(script),
        candidate=vm.name, git_login_identity=LOGIN, login_is_preexisting_image_account=True))
    started = time.time()
    result = factory.docker.call('exec', '-i', vm.name, 'timeout', '--signal=TERM',
        '--kill-after=5s', '60s', 'bash', '-s', data=script.read_bytes(), timeout=70, check=False)
    stdout, stderr = result.stdout or b'', result.stderr or b''
    raw = stdout + stderr
    for name, data in [('RESPONSE.raw', raw), ('STDOUT.raw', stdout), ('STDERR.raw', stderr)]:
        with (root / name).open('xb') as handle:
            handle.write(data)
    lines = stdout.splitlines()
    uid_text = lines[1].removeprefix(b'WORKFLOW_UID=') if len(lines) > 1 and lines[1].startswith(b'WORKFLOW_UID=') else b''
    uid = int(uid_text) if uid_text.isdigit() else None
    identity = bool(lines) and lines[0] == ('WORKFLOW_USER=' + LOGIN).encode() and uid is not None and uid > 0
    claim(root / 'RESULT.json', dict(utc=utc(), exit_code=result.returncode,
        seconds=time.time() - started, bytes=len(raw), response_sha256=sha(root / 'RESPONSE.raw'),
        side_effects_recorded=True, expected_login_identity=LOGIN, observed_uid=uid, identity_established=identity,
        observation_complete=identity and result.returncode == 0, native_score=False))
    if len(raw) > 262144:
        raise RuntimeError('Workload evidence exceeded fixed bound; raw retained')
    # Missing identity is incomplete evidence, not a host/controller exception.
    # Never repair the candidate's accounts/permissions or fall back to root here.
    displayed = raw.decode(errors='replace')
    exit_code = result.returncode
    if not identity:
        displayed = ('PROBE_UNVERIFIED: expected non-root identity was not established. '
            'The workflow observation is incomplete; this is not a native score.\n' + displayed)
        exit_code = exit_code or 126
    trace = _trace(displayed, exit_code)
    trace.secs = time.time() - started
    return trace

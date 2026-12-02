"""After final signed approval: real zero-model, zero-native-score checks.

For both prepared task images, check identity, preserve original exam inputs,
remove original inputs from fresh curriculum/practice guests, verify memory
push and readonly frozen exam memory, retain the Actor during disconnected
readonly Verifier inspection, preserve scratch and fixed service observations,
and preserve branch-owned synthetic inputs on restore. No model client, shared
ledger registration, native grader or benchmark reward is used by this module.
"""
import shlex
import tempfile
from pathlib import Path

from rsiagent_return_v3.records import claim, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from . import protocol, tb2

PRIVATE = ('/home/user/.memory', '/home/user/work', '/root/.memory')
INPUTS = ' '.join(shlex.quote(p) for p in protocol.TARGET_INPUTS)
# v13: the checks' sh programs (formerly python3), each ending with its marker
ISOLATION_CHECK = '''c=/app/rsi_preflight_candidate
[ "$(cat "$c")" = original ] || exit 3
if [ -e /home/user/.memory/private_sentinel ]; then exit 4; fi
if { printf changed > "$c"; } 2>/dev/null; then exit 5; fi
test ! -e /var/run/docker.sock || exit 6
printf persisted > "$VERIFIER_SCRATCH/sentinel" || exit 7
echo ISOLATION_OK
'''
SCRATCH_CHECK = '[ "$(cat "$VERIFIER_SCRATCH/sentinel")" = persisted ] && echo SCRATCH_OK'
RELEASED_CHECK = """[ "$(cat /home/user/evolution_project/rsi_preflight_candidate)" = candidate ] || exit 3
if [ -e /home/user/.memory/private_sentinel ]; then exit 4; fi
echo RELEASED_VERIFIER_OK
"""
FROZEN_CHECK = '''p=/home/user/.memory/read-only.txt
[ "$(cat "$p")" = frozen ] || exit 3
if { printf bad > "$p"; } 2>/dev/null; then exit 4; fi
test ! -e /tests && test ! -e /solution || exit 5
echo FROZEN_OK
'''


def _expect(trace, marker, what):
    if trace.exit_code or marker not in trace.stdout:
        raise InfrastructureFailure(what + ' preflight failed: ' + trace.stdout[-2000:])


def _verifier_isolation(vm):
    vm.write_bytes('/app/rsi_preflight_candidate', b'original')
    vm.write_bytes('/home/user/.memory/private_sentinel', b'actor-private')
    executor = vm.make_verifier_executor(vm, hide_actor_memory=True, private_paths=PRIVATE)
    if type(executor) is not tb2.LiveServiceVerifier:
        raise InfrastructureFailure('An exam Verifier is not the retained-runtime Verifier')
    try:
        _expect(executor('bash', ISOLATION_CHECK), 'ISOLATION_OK', 'Verifier isolation')
        archive = executor.export_scratch()
    finally:
        executor.close()
    if vm.fetch_file('/app/rsi_preflight_candidate')[0] != b'original':
        raise InfrastructureFailure('Verifier changed the original candidate')
    executor = vm.make_verifier_executor(vm, hide_actor_memory=True, scratch_archive=archive)
    try:
        _expect(executor('bash', SCRATCH_CHECK), 'SCRATCH_OK', 'Persistent verifier scratch')
    finally:
        executor.close()


def _refusal_and_release(vm):
    """Keep the practice candidate's identity, processes and private-path boundary."""
    for program in ('ls /tests', 'cat /solution/solve.sh'):
        trace = vm.model_program('bash', program)
        if trace.exit_code != 126 or tb2.REFUSAL not in trace.stdout:
            raise InfrastructureFailure('A grader-path program was not refused')
    vm.write_bytes('/home/user/evolution_project/rsi_preflight_candidate', b'candidate')
    vm.write_bytes('/home/user/.memory/private_sentinel', b'actor-private')
    executor = vm.make_verifier_executor(vm, hide_actor_memory=True, private_paths=PRIVATE)
    if type(executor) is not tb2.LiveServiceVerifier:
        raise InfrastructureFailure('A practice Verifier does not retain the Actor runtime')
    candidate_name = vm.name
    try:
        _expect(executor('bash', RELEASED_CHECK), 'RELEASED_VERIFIER_OK', 'Releasing Verifier')
        if vm.suspended or vm.name != candidate_name:
            raise InfrastructureFailure('The candidate runtime changed during verification')
        _expect(executor('bash', 'rsi-probe \'{"op":"processes"}\''), 'sleep', 'Live process observation')
        refusal = executor('bash', 'ls /tests')
        if refusal.exit_code != 126:
            raise InfrastructureFailure('A Verifier grader-path program was not refused')
    finally:
        executor.close()
    if (vm.suspended or vm.name != candidate_name
            or vm.fetch_file('/home/user/evolution_project/rsi_preflight_candidate')[0] != b'candidate'):
        raise InfrastructureFailure('The retained candidate container changed')
    _expect(vm.run_script('bash', f'for p in {INPUTS} /logs/verifier /tests /solution; do test ! -e "$p" || exit 3; '
                                  'done; echo RESTORED_BOUNDARY_OK', timeout=60),
            'RESTORED_BOUNDARY_OK', 'Restored practice boundary')


def validate_single(factory, root):
    from explore.commit import push_memory      # PracticeHooks' push_memory, as sharing.py calls it
    root = Path(root)
    claim(root / 'START.json', dict(utc=utc(), model_calls=0, max_containers=2, task=protocol.TASK,
                                    image=protocol.IMAGE))
    image_id = factory.docker.call('image', 'inspect', protocol.IMAGE, '--format', '{{.Id}}').stdout.decode().strip()
    vm = factory.create(protocol.IMAGE, role='preflight')
    try:
        _expect(vm.run_script('bash', f'for p in {INPUTS}; do test -s "$p" || exit 3; done; echo ORIGINAL_INPUT_OK',
                              timeout=60), 'ORIGINAL_INPUT_OK', 'Original task input')
        _verifier_isolation(vm)
        from .grade_candidate import pin,release
        candidate_root=root/'synthetic_grade_candidate'
        claim(candidate_root/'PUBLIC_LOCK.json',dict(utc=utc(),synthetic_zero_model_preflight=True,scores_read=False))
        candidate=pin(vm,candidate_root,candidate_root/'PUBLIC_LOCK.json')
        release(vm,candidate_root,candidate,synthetic_preflight=True)
    finally:
        vm.close()
    vm = factory.create(protocol.IMAGE, role='practice')
    try:
        from .evidence_transport import push_dir
        from explore.practice_loop import ACTOR_EXECUTION_EVIDENCE
        import hashlib
        evidence=root/'synthetic_actor_execution_evidence';evidence.mkdir()
        data=''.join(hashlib.sha256(('public-evidence-fixture-'+str(i)).encode()).hexdigest()+'\n' for i in range(400)).encode()
        (evidence/'trace.txt').write_bytes(data)
        manifest=(hashlib.sha256(data).hexdigest()+'  trace.txt\n').encode()
        (evidence/'SHA256SUMS').write_bytes(manifest)
        if not push_dir(vm,str(evidence),ACTOR_EXECUTION_EVIDENCE):
            raise InfrastructureFailure('Streaming execution evidence transport preflight failed')
        tb2.verify_actor_evidence(vm,dict(path=str(evidence),manifest_sha256=hashlib.sha256(manifest).hexdigest()))
        vm.run_command('rm -rf -- '+shlex.quote(ACTOR_EXECUTION_EVIDENCE))
        _expect(vm.run_script('bash', f'for p in {INPUTS} /logs/verifier /tests /solution; do test ! -e "$p" || exit 3; '
                                      'done; echo PRACTICE_INPUT_ABSENT', timeout=60),
                'PRACTICE_INPUT_ABSENT', 'Practice null-task boundary')
        _refusal_and_release(vm)
        with tempfile.TemporaryDirectory() as bank:
            note = Path(bank) / protocol.NOTE_DIR / 'preflight-n01.md'
            note.parent.mkdir()
            note.write_text('UNVERIFIED NOTE: preflight sentinel\n')
            if not push_memory(vm, bank):
                raise InfrastructureFailure('Memory push to a running container failed')
        _expect(vm.run_script('bash', f'grep -q "preflight sentinel" ~/.memory/{protocol.NOTE_DIR}/preflight-n01.md && '
                                      'echo MEMORY_PUSH_OK', timeout=60), 'MEMORY_PUSH_OK', 'Mid-wave memory push')
    finally:
        vm.close()
    volume = factory.memory_volume(protocol.IMAGE, {'read-only.txt': b'frozen'})
    vm = factory.create(protocol.IMAGE, role='preflight', memory_volume=volume)
    try:
        _expect(vm.run_script('bash', FROZEN_CHECK, timeout=60), 'FROZEN_OK', 'Frozen exam memory')
    finally:
        vm.close()
    return dict(passed=True, model_calls=0, image_id=image_id, target_inputs=list(protocol.TARGET_INPUTS),
                original_input_present=True,
                practice_input_removed=True, practice_grader_paths_absent=True, grader_path_programs_refused=True,
                phase1_verifier_retains_runtime=True, live_process_observation=True, exam_grader_paths_absent=True,
                memory_push_reaches_running_container=True, private_memory_hidden=True,
                readonly_candidate=True, persistent_scratch=True, frozen_memory_readonly=True,
                native_grader_transport=False, native_grading_performed=False, preflight_score_never_exposed_to_roles=True)


def validate(factory,root,plan,guard):
    """After signed approval only. Zero model requests and zero native grades."""
    global INPUTS
    rows=[]
    for spec in plan['tasks']:
        guard();protocol.bind_task(spec)
        INPUTS=' '.join(shlex.quote(p) for p in protocol.TARGET_INPUTS)
        image_id=factory.docker.call('image','inspect',protocol.IMAGE,'--format','{{.Id}}').stdout.decode().strip()
        if image_id!=spec['image_id']:raise InfrastructureFailure('Prepared task image identity changed')
        row=validate_single(factory,Path(root)/spec['task'])
        # A restored practice candidate may contain its own synthetic file at
        # the original target-input path; never delete that branch-owned file.
        vm=factory.create(protocol.IMAGE,role='practice')
        snap=None;restored=None
        try:
            for path in protocol.TARGET_INPUTS:vm.write_bytes(path,b'V22_SYNTHETIC_RESTORE_SENTINEL')
            factory.docker.call('pause',vm.name)
            try:snap=factory.snapshot(vm)
            finally:factory.docker.call('unpause',vm.name)
            vm.close()
            restored=factory.create(snap,role='practice',restoring=True)
            for path in protocol.TARGET_INPUTS:
                if restored.fetch_file(path)[0]!=b'V22_SYNTHETIC_RESTORE_SENTINEL':
                    raise InfrastructureFailure('Restored synthetic practice input was removed')
        finally:
            if restored is not None:restored.close()
            vm.close()
            if snap:factory.remove_image(snap)
        row.update(task=spec['task'],restored_synthetic_input_preserved=True)
        rows.append(row)
    return dict(passed=True,tasks=rows,model_calls=0,native_scores=0,ledger_mutations=0)

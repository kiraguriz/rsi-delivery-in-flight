"""Zero-model infrastructure checks, using only our already admitted leases."""
import io
import tarfile
from pathlib import Path
from .docker_vm import ContainerVerifier
from .protocol import SOURCE,TARGET,public_task
from .records import claim,utc
from .transport import InfrastructureFailure

def validate(factory,root):
    root=Path(root)
    claim(root/'START.json',dict(utc=utc(),model_calls=0,max_containers=2))
    vm=factory.create(public_task(SOURCE)['image'],role='preflight')
    executor=None
    try:
        vm.write_bytes('/app/rsi_preflight_candidate',b'original')
        vm.write_bytes('/home/user/.memory/private_sentinel',b'actor-private')
        executor=ContainerVerifier(vm,hide_actor_memory=True,
                  private_paths=('/home/user/.memory','/home/user/work','/root/.memory'))
        code='''import os,pathlib
p=pathlib.Path('/app/rsi_preflight_candidate')
assert p.read_bytes()==b'original'
try:
    private_visible=pathlib.Path('/home/user/.memory/private_sentinel').exists()
except PermissionError:
    private_visible=False
assert not private_visible
try:p.write_bytes(b'changed')
except OSError:pass
else:raise AssertionError('candidate writable')
assert not pathlib.Path('/var/run/docker.sock').exists()
pathlib.Path(os.environ['VERIFIER_SCRATCH'],'sentinel').write_text('persisted')
print('ISOLATION_OK')
'''
        trace=executor('python',code)
        if trace.exit_code or 'ISOLATION_OK' not in trace.stdout:
            raise InfrastructureFailure('Verifier isolation preflight failed: '+trace.stdout)
        archive=executor.export_scratch();executor.close();executor=None
        if vm.fetch_file('/app/rsi_preflight_candidate')[0]!=b'original':
            raise InfrastructureFailure('Verifier changed the original candidate')
        executor=ContainerVerifier(vm,hide_actor_memory=True,scratch_archive=archive)
        check=executor('python',"import pathlib,os; assert pathlib.Path(os.environ['VERIFIER_SCRATCH'],'sentinel').read_text()=='persisted'; print('SCRATCH_OK')")
        if check.exit_code or 'SCRATCH_OK' not in check.stdout:
            raise InfrastructureFailure('Persistent verifier scratch failed')
        executor.close();executor=None
    finally:
        if executor:executor.close()
        vm.close()
    # Same image/mount mechanism as receiver conditions. This is a blank native
    # environment check, with no answer constructed by the harness.
    volume=factory.memory_volume(public_task(TARGET)['image'],{'read-only.txt':b'frozen'})
    vm=factory.create(public_task(TARGET)['image'],role='preflight',memory_volume=volume)
    try:
        trace=vm.run_script('python',"from pathlib import Path\np=Path('/home/user/.memory/read-only.txt')\nassert p.read_bytes()==b'frozen'\ntry:p.write_bytes(b'bad')\nexcept OSError:pass\nelse:raise AssertionError('memory writable')\nprint('FROZEN_OK')")
        if trace.exit_code or 'FROZEN_OK' not in trace.stdout:
            raise InfrastructureFailure('Frozen receiver memory check failed')
    finally:vm.close()
    from .grading import grade
    vm=factory.create(public_task(TARGET)['image'],role='grader-preflight')
    try:
        claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),kind='zero-model-grader-transport-check',
              agent_actions=0,task_selection_already_fixed=True,score_used_for_learning=False))
        score=grade(vm,TARGET,root/'sealed_grader',root/'PUBLIC_LOCK.json')
        value=score.get('rewards',{}).get('reward')
        if type(value) not in (int,float) or value not in (0,1):
            raise InfrastructureFailure('Native grader did not return its binary score')
    finally:vm.close()
    return dict(passed=True,model_calls=0,native_images=True,readonly_candidate=True,
                private_memory_hidden=True,persistent_scratch=True,frozen_receiver_memory=True,
                native_grader_transport=True,preflight_score_never_exposed_to_roles=True)

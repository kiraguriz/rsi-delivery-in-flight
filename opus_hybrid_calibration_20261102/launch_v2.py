"""Resume zero-model preparation in segment 002, same run/budget/original clock.

Fix raw-JSON versus display-trailer parsing. Make the Git fixture and fixed
workflow honor the task's non-root example account, without installing SSH or
inventing authentication requirements. No scientific cell has been started.
All first-attempt files and both earlier freezes remain immutable.
"""
import json
import time
from . import protocol as p,runner,runtime,launch
from .oracles import judge_public_fixture as original_judge
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.prepare import verify_files
from core.verifier_runtime import _trace

BASE=p.ROOT
FROZEN=p.HERE/'LAUNCH_FREEZE.v2.json'
original_script=runner.checked_script


def judge(candidate,text):
    suffix='\n[exit 0]'
    if not text.endswith(suffix):raise ValueError('Successful trusted display trailer required')
    return original_judge(candidate,text[:-len(suffix)])


def checked_script(vm,code,path,timeout=120):
    if path.name=='INSTALL.json' and vm.factory.task==p.TASKS[0]:
        assert code==(p.HERE/'fixtures/git.sh').read_text()
        code=(p.HERE/'fixtures/git_v2.sh').read_text()
    return original_script(vm,code,path,timeout)


def execute_probe(vm,op,inspection=None):
    factory=vm.factory
    expected='git_workflow' if factory.task==p.TASKS[0] else 'nginx_workflow'
    if op!=expected:raise ValueError('Probe does not match public task')
    used=getattr(inspection,'_workload_probes',0) if inspection is not None else factory.probe_count
    if used>=2:raise ValueError('Two public workload probes already used in this inspection')
    factory.guard();factory.probe_count+=1
    if inspection is not None:inspection._workload_probes=used+1
    root=factory.output/'WORKLOAD_PROBES'/f'{factory.probe_count:02d}'
    script=p.HERE/'probes'/('git_workflow_v2.sh' if op=='git_workflow' else 'nginx_workflow.py')
    claim(root/'REQUEST.json',dict(utc=utc(),op=op,script_sha256=sha(script),candidate=vm.name,
        git_login_identity='user' if op=='git_workflow' else None))
    started=time.time()
    result=factory.docker.call('exec','-i',vm.name,'timeout','--signal=TERM','--kill-after=5s','60s',
        'bash' if op=='git_workflow' else 'python3','-s' if op=='git_workflow' else '-',
        data=script.read_bytes(),timeout=70,check=False)
    raw=(result.stdout or b'')+(result.stderr or b'')
    for name,data in [('RESPONSE.raw',raw),('STDOUT.raw',result.stdout or b''),('STDERR.raw',result.stderr or b'')]:
        with (root/name).open('xb') as f:f.write(data)
    claim(root/'RESULT.json',dict(utc=utc(),exit_code=result.returncode,seconds=time.time()-started,
        bytes=len(raw),response_sha256=sha(root/'RESPONSE.raw'),side_effects_recorded=True))
    if len(raw)>262144:raise RuntimeError('Workload evidence exceeded fixed bound; raw retained')
    if op=='git_workflow' and b'WORKFLOW_USER=user\n' not in raw:
        raise RuntimeError('Non-root workflow identity not established')
    tr=_trace(raw.decode(errors='replace'),result.returncode);tr.secs=time.time()-started
    return tr


def model_freeze(images):
    freeze=runner.read(FROZEN);verify_files(freeze['files'])
    claim(p.ROOT/'MODEL_FREEZE.json',dict(utc=utc(),files=freeze['files'],proposal=p.proposal(),images=images,
        qualification_sha256=sha(p.ROOT/'QUALIFICATION.json'),authorization_sha256=sha(p.HERE/'AUTHORIZATION.json'),
        labels_frozen_before_first_model=True,launch_freeze_sha256=sha(FROZEN),original_clock=p.AUTH['work_start_epoch'],
        preparation_segment=2,git_public_workflow_identity='user',no_ssh_authentication_added=True))


def main():
    verify_files(runner.read(FROZEN)['files'])
    assert runner.read(BASE/'CLEANUP.json')['passed'] is True
    assert not (BASE/'MODEL_FREEZE.json').exists()
    assert not any((BASE/'positions'/c['id']/'START.json').exists() for c in p.CELLS)
    p.ROOT=BASE/'segments/002'
    p.ROOT.mkdir(parents=True,exist_ok=False)
    claim(p.ROOT/'CONTINUATION.json',dict(utc=utc(),original_root=str(BASE),original_clock=p.AUTH['work_start_epoch'],
        original_deadline=p.AUTH['deadline_epoch'],prior_failure_sha256=sha(BASE/'FAILURE.json'),model_calls_before=0))
    runner.Runtime=launch.Runtime;runner.model_freeze=model_freeze
    runner.checked_script=checked_script;runner.judge_public_fixture=judge
    runtime.execute_probe=execute_probe;runner.execute_probe=execute_probe
    return runner.main()


if __name__=='__main__':raise SystemExit(main())

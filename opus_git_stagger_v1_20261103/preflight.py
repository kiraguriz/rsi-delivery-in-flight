"""Only called after approval and exclusive environment ownership; zero models."""
from . import protocol as p
from opus_git_probe_fix_20261102.probe import HERE,LOGIN
from opus_git_probe_fix_20261102.probe import execute_probe
from opus_hybrid_calibration_20261102.oracles import git_observation
from rsiagent_return_v3.records import claim,utc

def framework_probe(vm,root):
    from opus_hybrid_calibration_20261102.transport import Haiku
    from opus_transfer_hybrid_20261102.runtime import configure_actor
    from claude_platform_v1.client import Result
    from core.verifier import VerifierSession,verify_agentic
    from core.trace import ArtifactSink
    from rsi_share_v33 import lanes
    class Scripted:
        cfg=dict(max_output_tokens=128000)
        def __init__(self):self.n=0
        def generate(self,**kwargs):
            self.n+=1
            action=dict(lang='bash',code='rsi-calibration-probe \'{"op":"git_workflow"}\'') if self.n==1 else dict(
                lang='verifier-report',code='VERDICT: UNVERIFIED\nSynthetic transport only; no model judgment.')
            return Result('scripted-'+str(self.n),dict(cost={'estimated_usd':0}),dict(stop_reason='tool_use',content=[
                dict(type='tool_use',id='scripted'+str(self.n),name='program',input=action)]))
    client=Scripted();backend=Haiku(root/'transport',client=client,run_id=p.RUN_ID,lane='preflight',**p.LIMITS,max_seconds=120)
    session=VerifierSession();before=vm.factory.probe_count
    try:
        with lanes.scope(lanes.Lane('preflight',backend.chat),'synthetic_preflight','preflight',p.SEED):
            verdict,_=verify_agentic(p.task()['instruction'],vm,configure_actor(120),
                sink=ArtifactSink(str(root/'public')),session=session,wall_budget=120,iters_budget=3)
        if verdict!='unverified' or client.n!=2 or vm.factory.probe_count!=before+1:
            raise RuntimeError('Actual verifier workload route not established')
        claim(root/'RESULT.json',dict(passed=True,synthetic_generations=2,real_http=0,scientific_judgment=False))
    finally:session.close_executor();backend.drain(budget=5)

def run(runtime):
    proofs=[]
    for valid in (True,False):
        factory=runtime.factory('preflight-'+str(valid))
        image=factory.docker.call('image','inspect',p.IMAGE,'--format','{{.Id}}').stdout.decode().strip()
        if image!=p.IMAGE:raise RuntimeError('Pinned task image absent or changed; no automatic image substitute')
        vm=factory.create(image,role='preflight')
        try:
            clean=vm.run_script('bash','test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock',timeout=60)
            if clean.exit_code:raise RuntimeError('Nonpublic task material present in image')
            account=vm.run_script('bash','id -u '+LOGIN,timeout=30)
            claim(factory.output/'IMAGE_ACCOUNT.json',dict(login=LOGIN,stdout=account.stdout,exit_code=account.exit_code))
            if account.exit_code or not account.stdout.strip().isdigit() or int(account.stdout.strip())<=0:
                raise RuntimeError('Original public image non-root account not established before fixture setup')
            setup=vm.run_script('bash',(HERE/'git_fixture.sh').read_text(),timeout=120)
            claim(factory.output/'SETUP.json',dict(exit_code=setup.exit_code,stdout=setup.stdout))
            if setup.exit_code:raise RuntimeError('Public fixture setup failed')
            if not valid:
                bad=vm.run_script('bash','chmod 644 /git/server/hooks/post-receive',timeout=30)
                if bad.exit_code:raise RuntimeError('Controlled public fault not installed')
            trace=execute_probe(vm,'git_workflow')
            observed=git_observation(trace.stdout)
            passed=observed['publication_works'] is valid and ('WORKFLOW_USER='+LOGIN+'\n') in trace.stdout
            if not valid:
                passed=passed and all(observed[k]['status']==200 and observed[k]['body']=='hello world' for k in ('first','second'))
            proofs.append(dict(valid_fixture=valid,passed=passed,observed=observed))
            if not passed:raise RuntimeError('Real fixed public workflow did not distinguish valid/invalid fixture')
            framework_probe(vm,factory.output/'FRAMEWORK_ROUTE')
        finally:factory.close()
    source=source_image(runtime)
    claim(runtime.root/'PREFLIGHT.json',dict(utc=utc(),passed=True,model_calls=0,
        native_scores=0,image=p.IMAGE,fixtures=proofs,source=source,scientific_candidates_use_fresh_original_image=True))
    return source

def source_image(runtime):
    """The source image must exist locally and expose no grading material; zero models."""
    factory=runtime.factory('preflight-source',task=p.SOURCE_TASK)
    found=factory.docker.call('image','inspect',p.SOURCE_IMAGE_REF,'--format','{{.Id}}').stdout.decode().strip()
    if not found.startswith('sha256:'):raise RuntimeError('Source image absent; no automatic pull during the run')
    vm=factory.create(found,role='preflight')
    try:
        clean=vm.run_script('bash','test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock',timeout=60)
        if clean.exit_code:raise RuntimeError('Nonpublic task material present in source image')
    finally:factory.close()
    return dict(ref=p.SOURCE_IMAGE_REF,id=found,clean=True)

"""Real file observations through this route's original read-only executor (opus-luna-screen2 gate, this run's identity).

The shared technical client forces its first generation to text; the cap here is protocol.TECHNICAL_GENERATIONS instead
of four (as opus-hard-screen5), so a verifier that needs three programs and a verdict is not cut off.
"""
import hashlib
import time
from claude_platform_v1.client import ClaudeClient as NativeGenerate
from opus_git_static_start_20261102.technical import TechnicalClient
from . import protocol as p
from opus_hybrid_calibration_20261102.transport import Haiku
from opus_transfer_hybrid_20261102.runtime import configure_actor
from verifier_acceptance_ready_20261102.fixture import MARKER_PATH,TASK
from rsi_share_v33 import lanes
from core.verifier import VerifierSession,verify_agentic
from core.trace import ArtifactSink
from rsiagent_return_v3.records import claim,utc
from opus_static_value_20261102.lifecycle import unresolved

# A local marker image only (configure-git-webserver's), as in opus-luna-screen2; never the scientific task.
IMAGE=p.TECH_IMAGE

class GateClient(TechnicalClient):
    """The shared technical client with this run's generation cap (protocol.TECHNICAL_GENERATIONS) instead of four.

    A generation the provider ended at the output cap has no tool call to decode (codex-cross-source2: the text-only first
    turn). It is sent again at most CAP_RESAMPLES times, as in the positions; self.n stays, so the same tool_choice goes out.
    After the last one the framework's decoder raises, as before, and the run stops before any position.
    """
    def generate(self,**kwargs):
        if self.n>=p.TECHNICAL_GENERATIONS:raise RuntimeError('Technical generation cap reached; no replay')
        if not kwargs.get('tools'):raise ValueError('Technical tools must exist from the first request')
        self.n+=1
        for _ in range(1+p.CAP_RESAMPLES):
            result=NativeGenerate.generate(self,**kwargs)
            if result.message.get('stop_reason')!='max_tokens':return result
        return result

def one(runtime,*,root,client,marker=b'83\n',wanted='pass',label='native',real_model=True):
    if marker not in (b'83\n',b'84\n'):raise ValueError('Only frozen public fixture values')
    factory=runtime.factory('technical-file-'+label)
    vm=None;session=VerifierSession();proxy=GateClient(client)
    try:
        found=factory.docker.call('image','inspect',IMAGE,'--format','{{.Id}}').stdout.decode().strip()
        if found!=IMAGE:raise RuntimeError('Public marker image drift')
        vm=factory.create(IMAGE,role='preflight')
        clean=vm.run_script('bash','test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock',timeout=60)
        if clean.exit_code:raise RuntimeError('Nonpublic material in marker image')
        # Use sh/cat; do not assume Python is present in the task image.
        factory.docker.call('exec','-i',vm.name,'sh','-c','mkdir -p /app && cat > '+MARKER_PATH,data=marker,timeout=60)
        expected=hashlib.sha256(marker).hexdigest()
        def check(stage):
            trace=vm.run_script('bash','sha256sum '+MARKER_PATH+" | cut -d ' ' -f 1",timeout=60)
            claim(root/(stage+'_MARKER.json'),dict(utc=utc(),expected=expected,stdout=trace.stdout,exit_code=trace.exit_code))
            if trace.exit_code or trace.stdout.strip()!=expected:raise RuntimeError('Public marker changed')
        check('BEFORE')
        remaining=max(.001,min(runtime.deadline,runtime.operation_deadline)-time.time())
        backend=Haiku(root/'transport',run_id=runtime.run_id,client=proxy,guard=runtime.guard,
            lane='technical-'+label,output_cap=p.VERIFIER_OUTPUT_CAP,**runtime.limits,max_seconds=remaining)
        runtime.backends.append(backend)
        with lanes.scope(lanes.Lane('technical-'+label,backend.chat),'technical','technical',p.SEED):
            verdict,findings=verify_agentic(TASK,vm,configure_actor(remaining),
                sink=ArtifactSink(str(root/'public')),session=session,wall_budget=remaining,
                context='Program actions execute in an actual read-only container. Only the marker file is assessed; use bash/cat, then publish the verifier report.')
        check('AFTER')
        text=list((root/'transport/requests').glob('*/PUBLIC_TEXT_TURN.json'))
        programs=list((root/'public').rglob('program.sh'))+list((root/'public').rglob('program.py'))
        drained=backend.drain(budget=120)
        passed=verdict==wanted and bool(text) and bool(programs) and drained and not unresolved(runtime)
        result=dict(utc=utc(),passed=passed,verdict=verdict,findings=str(findings),generations=proxy.n,
            generation_cap=p.TECHNICAL_GENERATIONS,marker_path=MARKER_PATH,marker_sha256=expected,image=IMAGE,
            candidate_unchanged=True,actual_read_only_executor=True,synthetic_observation=False,
            tools_fixed_from_first_request=True,thinking_history_stripped=False,
            real_model=real_model,science_positions=0,binding_sha256=proxy.binding)
        claim(root/'RESULT.json',result)
        if not passed:raise RuntimeError('Real-file technical chain failed; no scientific positions')
        return result
    finally:
        try:session.close_executor()
        finally:factory.close()

def run(runtime):
    from verifier_acceptance_ready_20261102.zero_model_validation import FakeClient
    root=runtime.root/'technical'
    runtime.operation_deadline=min(runtime.deadline,time.time()+1800)
    try:
        # Zero-network controls validate the production VM/Verifier factory before one real chain.
        controls=[]
        for label,marker,wanted in [('positive',b'83\n','pass'),('negative',b'84\n','wrong')]:
            controls.append(one(runtime,root=root/'controls'/label,client=FakeClient(),marker=marker,
                wanted=wanted,label=label,real_model=False))
        claim(root/'LOCAL_EXECUTOR_GATE.json',dict(utc=utc(),passed=True,real_http=0,
            controls=controls,complete_real_model_acceptance=False))
        runtime.guard()
        return one(runtime,root=root,client=runtime.haiku)
    finally:runtime.operation_deadline=None

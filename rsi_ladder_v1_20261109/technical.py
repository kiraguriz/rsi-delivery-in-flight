"""opus-live-round1's technical gate with the ladder's effort gate: real file observations through this route's original
read-only executor (two zero-network controls, then one real Haiku Verifier), then two Luna requests that must echo the
effort asked for: the cell's Actor effort, and the writer's high."""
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

# The receiving task's own pinned image; the earlier marker image belongs to an excluded task.
IMAGE=p.IMAGE

class GateClient(TechnicalClient):
    """The shared technical client with this run's generation cap (protocol.TECHNICAL_GENERATIONS) instead of four."""
    def generate(self,**kwargs):
        if self.n>=p.TECHNICAL_GENERATIONS:raise RuntimeError('Technical generation cap reached; no replay')
        if not kwargs.get('tools'):raise ValueError('Technical tools must exist from the first request')
        self.n+=1
        return NativeGenerate.generate(self,**kwargs)

def one(runtime,*,root,client,marker=b'83\n',wanted='pass',label='native',real_model=True):
    if marker not in (b'83\n',b'84\n'):raise ValueError('Only frozen public fixture values')
    factory=runtime.factory('technical-file-'+label,task=p.CELL.task)
    vm=None;session=VerifierSession();proxy=GateClient(client)
    try:
        found=factory.docker.call('image','inspect',IMAGE,'--format','{{.Id}}').stdout.decode().strip()
        if found!=IMAGE:raise RuntimeError('Public marker image drift')
        vm=factory.create(IMAGE,role='preflight')
        clean=vm.run_script('bash','test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock',timeout=60)
        if clean.exit_code:raise RuntimeError('Nonpublic material in marker image')
        # Use sh/cat; do not assume Python is present in the source task image.
        factory.docker.call('exec','-i',vm.name,'sh','-c','mkdir -p /app && cat > '+MARKER_PATH,data=marker,timeout=60)
        expected=hashlib.sha256(marker).hexdigest()
        def check(stage):
            trace=vm.run_script('bash','sha256sum '+MARKER_PATH+" | cut -d ' ' -f 1",timeout=60)
            claim(root/(stage+'_MARKER.json'),dict(utc=utc(),expected=expected,stdout=trace.stdout,exit_code=trace.exit_code))
            if trace.exit_code or trace.stdout.strip()!=expected:raise RuntimeError('Public marker changed')
        check('BEFORE')
        remaining=max(.001,min(runtime.deadline,runtime.operation_deadline)-time.time())
        backend=Haiku(root/'transport',run_id=p.RUN_ID,client=proxy,guard=runtime.guard,
            lane='technical-'+label,output_cap=p.VERIFIER_OUTPUT_CAP,**p.LIMITS,max_seconds=remaining)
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

def effort_gate(runtime):
    """One real Luna request at each effort: the provider must accept it and echo the effort back, before any position."""
    from model_providers_v2 import responses
    from rsi_share_v33.client import ROUTE
    root=runtime.root/'technical';rows={}
    for position,role,asked in p.EFFORT_GATE:
        token=ROUTE.set(dict(lane=position,phase='technical',position=position,framework_role=role))
        try:
            result=runtime.luna.generate(system='Reply with exactly: ready',items=[responses.message('user','Reply now.')])
        finally:
            ROUTE.reset(token)
        echoed=(result.response.get('reasoning') or {}).get('effort')
        rows[position]=dict(asked=asked,echoed=echoed,request_id=result.request_id,status=result.response.get('status'),
                            reasoning_tokens=(result.receipt.get('normalized_usage') or {}).get('reasoning'))
        if echoed!=asked:
            raise RuntimeError('The provider did not run at the effort asked for: '+position)
    claim(root/'EFFORT_GATE.json',dict(utc=utc(),passed=True,rows=rows))
    return rows

def run(runtime):
    from verifier_acceptance_ready_20261102.zero_model_validation import FakeClient
    root=runtime.root/'technical'
    runtime.operation_deadline=min(runtime.deadline,time.time()+1800)
    try:
        # These two controls have zero network calls; they validate our production
        # VM/Verifier factory, whose implementation differs from the peer route.
        controls=[]
        for label,marker,wanted in [('positive',b'83\n','pass'),('negative',b'84\n','wrong')]:
            controls.append(one(runtime,root=root/'controls'/label,client=FakeClient(),marker=marker,
                wanted=wanted,label=label,real_model=False))
        claim(root/'LOCAL_EXECUTOR_GATE.json',dict(utc=utc(),passed=True,real_http=0,
            controls=controls,complete_real_model_acceptance=False))
        runtime.guard()
        result=one(runtime,root=root,client=runtime.haiku)
        runtime.guard()
        effort_gate(runtime)
        return result
    finally:runtime.operation_deadline=None

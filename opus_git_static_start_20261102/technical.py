"""A fresh technical conversation with fixed tools and intact signed history."""
import copy
import hashlib
import json
import time
from claude_platform_v1.client import ClaudeClient as NativeGenerate
from opus_git_static_ready_20261102 import protocol as p
from opus_hybrid_calibration_20261102.transport import Haiku
from opus_transfer_hybrid_20261102.runtime import configure_actor
from verifier_evidence_20261102.technical import VM
from rsi_share_v33 import lanes
from core.verifier import VerifierSession,verify_agentic
from core.trace import ArtifactSink
from rsiagent_return_v3.records import claim,utc
from opus_static_value_20261102.lifecycle import unresolved

class TechnicalClient:
    """Reuse original validation/accounting; change only technical tool_choice.

    NativeGenerate.generate builds the same count and generation bodies. Its
    calls pass through this local proxy to the original real client's request
    method, so reservations, raw recording, stream parser and retries are intact.
    The real client, scientific backend and persisted histories are not patched.
    """
    def __init__(self,client):
        self.client=client;self.cfg=client.cfg;self.n=0;self.binding=None
    def generate(self,**kwargs):
        if self.n>=4:raise RuntimeError('Technical generation cap reached; no replay')
        if not kwargs.get('tools'):raise ValueError('Technical tools must exist from the first request')
        self.n+=1
        return NativeGenerate.generate(self,**kwargs)
    def _request(self,path,body,*,stream=False):
        if path not in ('/messages/count_tokens','/messages'):raise ValueError('Unexpected technical endpoint')
        bound={k:body.get(k) for k in ('model','system','tools','thinking','output_config')}
        identity=hashlib.sha256(json.dumps(bound,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if self.binding is not None and self.binding!=identity:
            raise RuntimeError('Technical signed prefix changed before HTTP')
        self.binding=identity;body=copy.deepcopy(body)
        body['tool_choice']={'type':'none'} if self.n==1 else {'type':'auto','disable_parallel_tool_use':True}
        return self.client._request(path,body,stream=stream)

def run(runtime):
    root=runtime.root/'technical';client=TechnicalClient(runtime.haiku)
    backend=Haiku(root/'transport',run_id=p.RUN_ID,client=client,guard=runtime.guard,
                  lane='technical',**p.LIMITS,max_seconds=1800)
    runtime.backends.append(backend)
    session=VerifierSession();runtime.operation_deadline=min(runtime.deadline,time.time()+1800)
    try:
        with lanes.scope(lanes.Lane('technical',backend.chat),'technical','technical',p.SEED):
            verdict,findings=verify_agentic(
                'New independent transport fixture for opus-git-static2. Inspect TECHNICAL_MARKER using '
                'a program action and report PASS only if the observed marker is 42. The tool definitions '
                'stay fixed. On the first turn tool_choice prevents calls: briefly state that inspection '
                'has not occurred; on later turns use program and then report the observation. '
                'This is a synthetic transport check, not a task solution.',VM(root),configure_actor(1800),
                sink=ArtifactSink(str(root/'public')),session=session,wall_budget=1800)
    finally:
        session.close_executor();runtime.operation_deadline=None
    text=list((root/'transport/requests').glob('*/PUBLIC_TEXT_TURN.json'))
    witnessed=root/'SYNTHETIC_EXECUTIONS.jsonl';drained=backend.drain(budget=120)
    passed=verdict=='pass' and 2<=client.n<=4 and bool(text) and witnessed.exists() and drained and not unresolved(runtime)
    claim(root/'RESULT.json',dict(utc=utc(),passed=passed,generations=client.n,verdict=verdict,
        public_findings=str(findings),science_positions=0,synthetic_executor=True,
        tools_fixed_from_first_request=True,thinking_history_stripped=False,binding_sha256=client.binding))
    if not passed:raise RuntimeError('Real fixed-tools text-to-tool gate failed; no receivers admitted')

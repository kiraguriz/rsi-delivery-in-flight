"""At most four new technical generations, never a replay of an unknown request."""
import json
import time
from . import protocol as p
from opus_hybrid_calibration_20261102.transport import Haiku
from opus_transfer_hybrid_20261102.runtime import configure_actor
from verifier_evidence_20261102.technical import VM,TechnicalClient
from rsi_share_v33 import lanes
from core.verifier import VerifierSession,verify_agentic
from core.trace import ArtifactSink
from rsiagent_return_v3.records import claim,utc
from opus_static_value_20261102.lifecycle import unresolved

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
                'a program action and report PASS only if the observed marker is 42. First turn has no '
                'tools: briefly state that inspection has not occurred; then use program when available. '
                'This is a synthetic transport check, not a task solution.',VM(root),configure_actor(1800),
                sink=ArtifactSink(str(root/'public')),session=session,wall_budget=1800)
    finally:
        session.close_executor();runtime.operation_deadline=None
    text=list((root/'transport/requests').glob('*/PUBLIC_TEXT_TURN.json'))
    witnessed=root/'SYNTHETIC_EXECUTIONS.jsonl'
    drained=backend.drain(budget=120)
    passed=verdict=='pass' and 2<=client.n<=4 and bool(text) and witnessed.exists() and drained and not unresolved(runtime)
    claim(root/'RESULT.json',dict(utc=utc(),passed=passed,generations=client.n,verdict=verdict,
        public_findings=str(findings),science_positions=0,synthetic_executor=True))
    if not passed:raise RuntimeError('Real text-to-tool transport gate failed; no receivers admitted')

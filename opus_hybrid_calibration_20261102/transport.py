"""Independent successor: complete Haiku text is a non-action, never a guessed verdict."""
import json
from opus_transfer_hybrid_20261102.transport import HaikuVerifier as PriorHaiku, HybridBackend as PriorHybrid
from verifier_pair_20261102.transport_v2 import HaikuVerifierBackend as CompleteTextBehavior
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.transport import _scope
from opus_transfer_live_repair_20261102.backend import CorrectedBackend
from .runtime import PROBE_PROMPT
from rsiagent_return_v3.records import event


class Haiku(PriorHaiku):
    def wire_text(self,system,user,kind):
        system,user=super().wire_text(system,user,kind)
        if kind=='agentic_verifier':system+=PROBE_PROMPT
        event(self.output/'PUBLIC_PROMPTS.jsonl','wire_prompt',kind_name=kind,system=system,user=user)
        return system,user

    def chat(self,*args,**kwargs):
        model=kwargs.get('model',args[0] if args else '')
        system=kwargs.get('system',args[1] if len(args)>1 else '')
        role,kind=self.role_kind(model,system)
        history=kwargs.get('history') or []
        if kind is None:return super().chat(*args,**kwargs)
        token=ROUTE.set(dict(lane=self.lane,phase=_scope.get()[0],position=_scope.get()[1],framework_role=role))
        try:
            if history:
                state=self._state(role,system,history)
                if len(json.dumps(state['messages'],ensure_ascii=False).encode())>self.compact_trigger_bytes:
                    self.compact(model,system,history=history)
            # Reuse the peer's immutable tested behavior, retaining this route's
            # role mapping, prompt, compaction and scope; no shared source edits.
            return CompleteTextBehavior.chat(self,*args,**kwargs)
        finally:ROUTE.reset(token)


class Luna(CorrectedBackend):
    def wire_text(self,system,user,kind):
        system,user=super().wire_text(system,user,kind)
        if kind=='agentic_verifier':system+=PROBE_PROMPT
        event(self.output/'PUBLIC_PROMPTS.jsonl','wire_prompt',kind_name=kind,system=system,user=user)
        return system,user


class Hybrid(PriorHybrid):
    def __init__(self,output,**kwargs):
        super().__init__(output,**kwargs)
        # No request has been made. Same state layout and exact frozen methods;
        # source constructors remain responsible for private persisted chains.
        self.actor.__class__=Luna
        self.verifier.__class__=Haiku

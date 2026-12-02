"""v19 CPA summaries with auditable per-position lanes; no client on import."""
import contextlib
import contextvars
from types import SimpleNamespace
from pathlib import Path
import threading
from .backend import Backend as CPA
from rsiagent_return_v3.transport import InfrastructureFailure
from .client import Client, CPAError, KnownIncompleteAssessment,ROUTE
from . import protocol,framework_patch,lanes


FRAMEWORK_TEXT=contextvars.ContextVar('v24_framework_text',default=None)


class Backend(CPA):
    line='opus'
    def chat(self,*args,**kwargs):
        from rsiagent_return_v3.transport import _scope
        model=kwargs.get('model',args[0] if args else '')
        token=ROUTE.set(dict(lane=self.lane,phase=_scope.get()[0],position=_scope.get()[1],framework_role=model[4:]))
        try:return super().chat(*args,**kwargs)
        except BaseException as exc:
            from rsiagent_return_v3.records import event
            from rsiagent_return_v3.transport import _scope
            local = (isinstance(exc, KnownIncompleteAssessment) and _scope.get()[0]=='assessment'
                     and exc.position==_scope.get()[1] and self.lane==exc.position)
            event(self.output/'FAILURES.jsonl','known_assessment_interruption' if local else 'transport_failure',phase=_scope.get()[0],position=_scope.get()[1],
                  lane=self.lane,outcome=getattr(exc,'outcome',None),request_id=getattr(exc,'request_id',None),
                  error_type=type(exc).__name__,local_position_only=local)
            callback=getattr(self,'on_failure',None)
            if callback is not None and not local:callback()
            raise
        finally:ROUTE.reset(token)
    def durable_user(self,user,supplied):
        original=FRAMEWORK_TEXT.get()
        return supplied if supplied is not None else original if original is not None else user
    def _state(self,role,system,history):
        from rsiagent_return_v3.transport import _scope
        phase,position,seed=_scope.get()
        # Original RSIAgent resumes the Actor's PUBLIC history for distillation.
        # Keep that handoff in the same conversation scope, while OUTCOME phase
        # still attributes every memory/summarizer request to writing cost.
        token=_scope.set(('phase1-'+phase[len('commit-'):] if phase.startswith('commit-') else phase,position,seed))
        try:return super()._state(role,system,history)
        finally:_scope.reset(token)
    def role_kind(self,model,system):
        if not model.startswith('rsi/'):raise InfrastructureFailure('Expected original rsi role ABI')
        from core.actor import SUMMARIZER_SYSTEM
        role=model[4:]
        if role not in protocol.ROLE_KIND:raise InfrastructureFailure('Unknown framework role')
        return role,None if system==SUMMARIZER_SYSTEM else protocol.ROLE_KIND[role]
    def _record(self,result,**extra):
        from rsiagent_return_v3.transport import _scope
        extra.setdefault('phase',_scope.get()[0]);extra.setdefault('position',_scope.get()[1])
        return super()._record(result,**extra)
    def wire_text(self,system,user,kind):
        return framework_patch.tool_system(system,kind),framework_patch.tool_user(user,kind)


class Estimator:
    """Byte upper bound; does not install/download tokenizers or send requests."""
    tokenizer=SimpleNamespace(encode=lambda text,add_special_tokens=False:
                              SimpleNamespace(ids=bytes(str(text),'utf-8')))
    def count(self,messages,tools=None):
        import json
        return len(json.dumps([messages,tools],ensure_ascii=False).encode())+8192


@contextlib.contextmanager
def framework_text(user):
    # The calibrated v19 CPA chain stores its exact public observations and
    # summaries them. No hidden reasoning is copied into framework history.
    token=FRAMEWORK_TEXT.set(user)
    try:yield
    finally:FRAMEWORK_TEXT.reset(token)


class Pool:
    def __init__(self,output,approval,guard,*,client=None,admission=None,attach=False,on_failure=None):
        self.output=Path(output);self.approval=approval;self.guard=guard;self.on_failure=on_failure
        self.client=client or Client(output=self.output/'transport',line='opus',profile=protocol.PROFILE_PATH,
                                   run_id=approval.get('model_budget_run_id',approval['run_id']),admission=admission,attach=attach,guard=guard,**approval['cpa_limits'])
        self.backends={};self.lock=threading.Lock();self.failed=threading.Event()
    def lane(self,name):
        with self.lock:
            if name in self.backends:raise RuntimeError('A lane name cannot be reused')
            backend=Backend(self.output/'transport/lanes'/name,client=self.client,
                    run_id=self.approval.get('model_budget_run_id',self.approval['run_id']),**self.approval['cpa_limits'],guard=self.checked_guard,lane=name)
            backend.on_failure=self.fail
            self.backends[name]=backend
        lane=lanes.Lane(name,backend.chat);lane.fatal=backend.fatal;lane.backend=backend
        return lane
    def checked_guard(self):
        self.guard()
        if self.failed.is_set():raise InfrastructureFailure('Experiment stopped after a transport failure')
    def fail(self):
        self.failed.set()
        if self.on_failure is not None:self.on_failure()
        self.stop()
    def stop(self,*args):
        with self.lock:backends=list(self.backends.values())
        for backend in backends:backend.request_drain()
    def drain(self):
        self.stop()
        return all(backend.drain(budget=120) for backend in list(self.backends.values()))

"""Use the corrected public Git workflow and original six-slot hybrid runtime."""
import time
from opus_hybrid_calibration_20261102.runtime import Runtime as ParentRuntime,Factory as ParentFactory,VM as ParentVM,Verifier as ParentVerifier
from opus_hybrid_calibration_20261102.launch_v2 import execute_probe
from opus_hybrid_calibration_20261102.runtime import decode_probe
from opus_transfer_hybrid_20261102.runtime import Docker
from core.verifier_runtime import _trace
from . import protocol as p

class Verifier(ParentVerifier):
    def _ensure_workspace(self,timeout):
        if not getattr(self,'_permit',False):
            start=time.monotonic()
            while not self.vm.factory.runtime.verifier.acquire(timeout=.1):self.vm.factory.guard()
            self._permit=True
            from rsiagent_return_v3.records import event
            event(self.vm.factory.output/'QUEUE.jsonl','verifier_slot_wait',seconds=time.monotonic()-start)
        return super()._ensure_workspace(timeout)

    def _run_isolated(self,interpreter,extension,code,timeout):
        if interpreter=='bash':
            try:op=decode_probe(code)
            except (ValueError,TypeError) as exc:return _trace(str(exc),126)
            if op:
                if op!='git_workflow':return _trace('Only this task public Git workflow is available',126)
                return execute_probe(self.vm,op,self)
        return super()._run_isolated(interpreter,extension,code,timeout)

class VM(ParentVM):
    def make_verifier_executor(self,vm,**kwargs):return Verifier(vm,**kwargs)

class Factory(ParentFactory):
    def create(self,*args,**kwargs):
        vm=super().create(*args,**kwargs);vm.__class__=VM;return vm

class Runtime(ParentRuntime):
    def guard(self):
        super().guard()
        deadline=getattr(self,'operation_deadline',None)
        if deadline is not None and time.time()>=deadline-900:
            raise RuntimeError('Technical phase send margin reached; no new HTTP')

    def factory(self,position,*,task=p.TASK,docker=None):
        f=Factory(self.resources,self.run_id,self.root/'positions'/position,guard=self.guard,
                  docker=docker or Docker(self.root/'DOCKER_EVENTS.jsonl'),runtime=self,task=task)
        with self.mutex:self.factories.append(f)
        return f

    def close(self):
        # An unarchived scientific candidate must survive an archive failure.
        with self.mutex:
            original=self.factories
            retained=[f for f in original if getattr(f,'preserve_scene',False)]
            self.factories=list(reversed([f for f in original if f not in retained]))
        try:
            result=super().close()
            if retained:raise RuntimeError('Unarchived candidate scene/leases preserved; manual review required')
            return result
        finally:
            with self.mutex:self.factories=original

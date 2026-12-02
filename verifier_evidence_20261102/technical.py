"""Real transport, synthetic executor: end_turn correction and signed history."""
from types import SimpleNamespace
import json
import time
from core.verifier_runtime import AgenticVerifierExecutor, _trace
from rsiagent_return_v3.records import event

class Executor(AgenticVerifierExecutor):
    def _ensure_workspace(self,timeout):
        return None
    def _run_isolated(self,interpreter,extension,code,timeout):
        # This tests the transport's action/result round trip, not an OS command.
        event(self.vm.output/'SYNTHETIC_EXECUTIONS.jsonl','synthetic_execution',
                    code=code,executed_on_os=False,observation='TECHNICAL_MARKER=42')
        return _trace('TECHNICAL_MARKER=42\n')
    def close(self):
        self._closed=True

class VM:
    env=SimpleNamespace()
    def __init__(self,output):
        self.output=output
    def run_command(self,command,**kwargs):
        return 'TECHNICAL_MARKER=42'
    def query_env(self):
        return dict(home='/home/user',working_directory='/app',headless=True)
    def make_verifier_executor(self,vm,**kwargs):
        return Executor(vm,**kwargs)

class TechnicalClient:
    def __init__(self,client):
        self.client=client;self.cfg=client.cfg;self.n=0
    def generate(self,**kwargs):
        if self.n>=4:
            raise RuntimeError('Technical generation cap reached; no replay')
        self.n+=1
        if self.n==1:
            kwargs=dict(kwargs,tools=[])
        return self.client.generate(**kwargs)

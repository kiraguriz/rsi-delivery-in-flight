from types import SimpleNamespace
from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p
from rsi_share_v33 import lanes
from llm.client import install_transport

def test_preflight_scripted_model_reaches_original_verifier_program_boundary(tmp_path):
    from .preflight import framework_probe
    from verifier_evidence_20261102.technical import VM,Executor
    from core.verifier_runtime import _trace
    class ProbeExecutor(Executor):
        def _run_isolated(self,interpreter,extension,code,timeout):
            assert code=='rsi-calibration-probe \'{"op":"git_workflow"}\''
            self.vm.factory.probe_count+=1
            return _trace('Synthetic public workload response')
    class ProbeVM(VM):
        def make_verifier_executor(self,vm,**kwargs):return ProbeExecutor(vm,**kwargs)
    vm=ProbeVM(tmp_path);vm.factory=SimpleNamespace(probe_count=0)
    install_transport(lanes.Router())
    try:framework_probe(vm,tmp_path/'framework')
    finally:install_transport(None)
    assert p.read(tmp_path/'framework/RESULT.json')['passed'] is True

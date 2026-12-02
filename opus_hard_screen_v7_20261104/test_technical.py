import hashlib
import json
import time
from types import SimpleNamespace
import pytest
from rsiagent_return_v3.bootstrap import activate
activate()
from core.verifier_runtime import AgenticVerifierExecutor,_trace
from llm.client import install_transport
from rsi_share_v33 import lanes
from opus_static_value_20261102.test_lifecycle import FixtureRuntime,FixtureFactory,FixtureVM
from verifier_acceptance_ready_20261102.zero_model_validation import FakeClient
from . import technical as real_marker
from . import protocol as p
from . import technical

class Executor(AgenticVerifierExecutor):
    def _ensure_workspace(self,timeout):return None
    def _run_isolated(self,interpreter,extension,code,timeout):
        assert interpreter=='bash' and code=='cat '+real_marker.MARKER_PATH
        self.vm.observations.append(self.vm.marker)
        return _trace(self.vm.marker.decode())
    def close(self):self._closed=True

class VM(FixtureVM):
    def query_env(self):return dict(home='/home/user',working_directory='/app',headless=True)
    def make_verifier_executor(self,vm,**kwargs):return Executor(vm,**kwargs)
    def run_script(self,lang,code,**kwargs):
        if code.startswith('sha256sum '):return SimpleNamespace(stdout=hashlib.sha256(self.marker).hexdigest()+'\n',exit_code=0)
        assert code.startswith('test ! -e /tests');return SimpleNamespace(stdout='',exit_code=0)

class Factory(FixtureFactory):
    def __init__(self,*a):super().__init__(*a);self.docker=self
    def call(self,*args,**kwargs):
        if args[0]=='image':return SimpleNamespace(stdout=(real_marker.IMAGE+'\n').encode())
        assert args[:2]==('exec','-i') and args[-1]=='mkdir -p /app && cat > '+real_marker.MARKER_PATH
        self.vms[-1].marker=kwargs['data'];return SimpleNamespace(stdout=b'')
    def create(self,*a,**kwargs):
        vm=super().create(*a,**kwargs);vm.__class__=VM
        vm.name='synthetic-marker';vm.observations=[];return vm

def runtime(tmp_path):
    rt=FixtureRuntime(tmp_path);rt.finish('background-settlement','known')
    rt.operation_deadline=time.time()+1800
    def factory(position):
        f=Factory(rt,position);rt.factories.append(f);return f
    rt.factory=factory
    return rt

@pytest.mark.parametrize('marker,wanted',[(b'83\n','pass'),(b'84\n','wrong')])
def test_complete_framework_uses_distinct_file_observations(tmp_path,marker,wanted):
    rt=runtime(tmp_path);client=FakeClient();install_transport(lanes.Router())
    try:
        result=real_marker.one(rt,root=tmp_path/'technical',client=client,marker=marker,wanted=wanted,
                               real_model=False)
        assert result['passed'] and result['verdict']==wanted and result['generations']==3
        assert result['generation_cap']==p.TECHNICAL_GENERATIONS==6 and not result['synthetic_observation']
        assert rt.factories[0].vms[0].observations==[marker]
        assert rt.resources.snapshot()['leases']==[]
    finally:rt.close();install_transport(None)

def test_zero_model_control_failure_prevents_real_client(monkeypatch,tmp_path):
    rt=runtime(tmp_path);calls=[]
    def one(*args,**kwargs):
        calls.append(kwargs['real_model'])
        if kwargs['label']=='negative':raise RuntimeError('negative fixture not distinguished')
        return dict(passed=True)
    monkeypatch.setattr(real_marker,'one',one)
    try:
        with pytest.raises(RuntimeError,match='not distinguished'):real_marker.run(rt)
        assert calls==[False,False] and rt.operation_deadline is None
    finally:rt.close()

def test_the_gate_allows_six_generations_and_stops_at_the_cap():
    # The user widened the gate from four to six generations after opus-hard-screen4 ("放宽吧").
    client=technical.GateClient(FakeClient());client.n=p.TECHNICAL_GENERATIONS
    with pytest.raises(RuntimeError,match='cap'):client.generate()
    client.n=p.TECHNICAL_GENERATIONS-1
    with pytest.raises(ValueError,match='tools'):client.generate()
    assert client.client.calls==[] and p.TECHNICAL_GENERATIONS==6


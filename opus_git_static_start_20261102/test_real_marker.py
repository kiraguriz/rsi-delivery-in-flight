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
from . import real_marker,technical,real_launch,launch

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
        assert args[:2]==('exec','-i') and args[-1]=='cat > '+real_marker.MARKER_PATH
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
        assert result['generation_cap']==4 and not result['synthetic_observation']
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

def test_real_fixture_does_not_inherit_peer_proposed_six_call_limit():
    client=technical.TechnicalClient(FakeClient());client.n=4
    with pytest.raises(RuntimeError,match='cap'):client.generate()
    assert client.client.calls==[]

def test_real_launcher_preserves_conditional_gate_and_restores_binding(monkeypatch,tmp_path):
    saved=launch.technical;seen=[]
    (tmp_path/'FREEZE.real.json').write_text('{"synthetic":true}')
    auth=tmp_path/'auth.json';auth.write_text('{"synthetic":true}')
    monkeypatch.setattr(launch,'HERE',tmp_path);monkeypatch.setattr(launch,'AUTH',auth)
    monkeypatch.setattr(real_launch.p,'OUTPUT',tmp_path/'not-started')
    monkeypatch.setattr(real_launch,'check',lambda:seen.append('check'))
    def main():
        seen.append('run');assert launch.technical is real_marker;return 0
    monkeypatch.setattr(launch,'main',main)
    assert real_launch.main()==0 and seen==['check','run'] and launch.technical is saved

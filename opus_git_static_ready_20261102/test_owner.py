"""Owner state machine with local locks, fake subprocesses and no VM/API."""
from types import SimpleNamespace
import json
import pytest
from . import protocol as p,runner,runtime,preflight,technical,campaign,diagnostics
from opus_static_value_20261102.test_lifecycle import FixtureRuntime
from rsiagent_return_v3.records import claim

@pytest.mark.parametrize('failure',['none','preflight','technical','time_limit'])
def test_full_owner_cleanup_and_preflight_model_boundary(monkeypatch,tmp_path,failure):
    import opus_transfer_hybrid_20261102.transport as providers
    import shared_nrp_v1_49.pressure as pressure
    root=tmp_path/'run';monkeypatch.setattr(p,'OUTPUT',root)
    locks=[tmp_path/'lock1',tmp_path/'lock2']
    for f in locks:f.write_text('')
    monkeypatch.setattr(runner,'LOCKS',locks)
    monkeypatch.setattr(runner,'verify_package',lambda:'frozen')
    state={k:dict(own_calls=0,unresolved=[],historical=[]) for k in p.LEDGERS}
    monkeypatch.setattr(runner,'ledger_state',lambda:state)
    auth=tmp_path/'approved.json';auth.write_text(json.dumps(dict(approved_by_user=True,run_id=p.RUN_ID,
        plan_sha256=p.sha(p.HERE/'PLAN.json'),freeze_sha256='frozen',user_approval_text='Synthetic local test only',
        accepted_retained_unknown_ids=[])))
    calls=[];instances=[]
    def shell(args,**kwargs):
        calls.append(tuple(args))
        if args[1]=='status':return SimpleNamespace(returncode=1,stdout='',stderr='tb2 not running')
        return SimpleNamespace(returncode=0,stdout='',stderr='')
    monkeypatch.setattr(runner.subprocess,'run',shell)
    monkeypatch.setattr(runner.subprocess,'Popen',lambda *a,**k:SimpleNamespace(terminate=lambda:None,wait=lambda **k:None))
    monkeypatch.setattr(runner.signal,'signal',lambda *a:None)
    monkeypatch.setattr(pressure,'PressureMonitor',lambda *a:SimpleNamespace(start=lambda:None,close=lambda:None))
    def make(*args,**kw):
        rt=FixtureRuntime(args[0]);rt.finish('background-settlement','known');instances.append(rt);return rt
    monkeypatch.setattr(runtime,'Runtime',make)
    def qualify(rt):
        if failure=='preflight':raise RuntimeError('synthetic preflight failure')
        claim(rt.root/'PREFLIGHT.json',dict(passed=True,synthetic=True))
    monkeypatch.setattr(preflight,'run',qualify)
    constructed=[]
    monkeypatch.setattr(providers,'create_clients',lambda *a,**k:(constructed.append(True),SimpleNamespace(opener=None),None))
    monkeypatch.setattr(diagnostics,'install',lambda *a:None)
    def transport(rt):
        if failure=='technical':raise RuntimeError('synthetic transport failure')
    monkeypatch.setattr(technical,'run',transport)
    scientific=[]
    def run(rt):
        scientific.append(True)
        if failure=='time_limit':
            expired=runner.time.time()+p.WORK_SECONDS+p.CLEANUP_SECONDS+1
            monkeypatch.setattr(runner.time,'time',lambda:expired)
        return [x['id'] for x in p.positions()]
    monkeypatch.setattr(campaign,'run',run)
    code=runner.main(auth)
    assert code==(0 if failure=='none' else 1)
    assert bool(constructed)==(failure!='preflight')
    assert bool(scientific)==(failure in ('none','time_limit'))
    assert any(x[1]=='stop' for x in calls)
    assert p.read(root/'CLEANUP.json')['passed'] is (failure!='time_limit')
    if failure=='time_limit':assert 'allowance exceeded' in p.read(root/'CLEANUP.json')['errors'][-1]
    assert p.read(root/'TERMINAL.json')['locks_released'] is True
    assert instances[0].resources.snapshot()['leases']==[]
    assert instances[0].resources.snapshot()['runs']==[]

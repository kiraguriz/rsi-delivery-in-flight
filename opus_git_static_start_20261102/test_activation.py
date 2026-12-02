import copy
import json
from pathlib import Path
import pytest
from claude_platform_v1.client import Result,load_config
from opus_git_static_ready_20261102 import protocol as p
from opus_static_value_20261102.test_lifecycle import FixtureRuntime
from rsi_share_v33 import lanes
from llm.client import install_transport
from . import technical,launch

class Client:
    cfg=load_config(p.ROOT/'opus_transfer_hybrid_20261102/haiku-5-5.toml')
    def __init__(self):self.requests=[];self.prefix=None;self.tools=None;self.system=None;self.n=0
    def _request(self,path,body,*,stream=False):
        self.requests.append(copy.deepcopy(dict(path=path,body=body)))
        assert body['tools']
        if self.tools is None:self.tools=copy.deepcopy(body['tools']);self.system=copy.deepcopy(body['system'])
        assert body['tools']==self.tools and body['system']==self.system
        if self.prefix:assert body['messages'][:len(self.prefix)]==self.prefix,'Signed prior prefix changed'
        if path.endswith('count_tokens'):return 100
        self.n+=1
        if self.n==1:
            assert body['tool_choice']=={'type':'none'}
            content=[dict(type='thinking',thinking='',signature='SYNTHETIC_OPAQUE_1'),
                dict(type='text',text='Inspection pending; no observation yet.')];stop='end_turn'
        else:
            assert body['tool_choice']=={'type':'auto','disable_parallel_tool_use':True}
            action=dict(lang='bash',code='printf TECHNICAL_MARKER=42') if self.n==2 else dict(
                lang='verifier-report',code='VERDICT: PASS\nObserved marker 42.')
            content=[dict(type='thinking',thinking='',signature='SYNTHETIC_OPAQUE_'+str(self.n)),
                dict(type='tool_use',id='program'+str(self.n),name='program',input=action)];stop='tool_use'
        self.prefix=copy.deepcopy(body['messages'])+[dict(role='assistant',content=copy.deepcopy(content))]
        return Result(str(self.n),dict(cost={'estimated_usd':.001}),dict(stop_reason=stop,content=content))

def test_real_framework_fixed_tools_keeps_signed_prefix_in_count_and_generation(tmp_path):
    rt=FixtureRuntime(tmp_path);rt.finish('background-settlement','known');rt.haiku=Client()
    install_transport(lanes.Router())
    try:technical.run(rt)
    finally:rt.close();install_transport(None)
    result=p.read(tmp_path/'technical/RESULT.json')
    assert result['passed'] and result['generations']==3 and not result['thinking_history_stripped']
    assert len(rt.haiku.requests)==6
    assert [x['body']['tool_choice']['type'] for x in rt.haiku.requests]==['none','none','auto','auto','auto','auto']
    for index in (2,3,4,5):
        assert any(m['role']=='assistant' and m['content'][0].get('signature')=='SYNTHETIC_OPAQUE_1'
                   for m in rt.haiku.requests[index]['body']['messages'])

@pytest.mark.parametrize('fault',['no_tools','changed_tools','fifth_generation'])
def test_bad_technical_request_is_rejected_before_delegate(fault):
    client=Client();proxy=technical.TechnicalClient(client)
    kwargs=dict(system='Stable',messages=[dict(role='user',content='Fixture')],tools=[dict(name='program',input_schema=dict(type='object'))])
    if fault=='no_tools':kwargs['tools']=[]
    elif fault=='fifth_generation':proxy.n=4
    else:
        proxy.binding='different-signed-prefix'
    with pytest.raises((ValueError,RuntimeError)):proxy.generate(**kwargs)
    assert client.requests==[]

@pytest.mark.parametrize('fault',['missing','incomplete','drift','valid'])
def test_peer_gate_requires_actual_bound_acceptance(tmp_path,fault):
    path=tmp_path/'gate.json';evidence=tmp_path/'technical-result.json';evidence.write_text('{"passed":true}')
    if fault!='missing':
        obj=dict(passed=True,technical_chain_passed=True,peer_terminal=True,handoff_received=True,cleanup_verified=True,
            peer_thread_id='01a19e06-75c8-7542-81a0-3bfe083d17ff',evidence_files={str(evidence):p.sha(evidence)})
        if fault=='incomplete':obj['technical_chain_passed']=False
        path.write_text(json.dumps(obj))
        if fault=='drift':evidence.write_text('{"passed":false}')
    if fault=='valid':assert launch.peer_gate(path)['passed']
    else:
        with pytest.raises((RuntimeError,FileNotFoundError)):launch.peer_gate(path)

def test_launcher_only_rebinds_technical_phase_and_restores_it(monkeypatch,tmp_path):
    auth=tmp_path/'auth.json';auth.write_text('{"synthetic":true}')
    monkeypatch.setattr(launch,'AUTH',auth);monkeypatch.setattr(launch,'HERE',tmp_path)
    monkeypatch.setattr(p,'OUTPUT',tmp_path/'not-created')
    monkeypatch.setattr(launch,'check',lambda:dict(passed=True,run_id='synthetic'))
    saved=launch.prior_technical.run;seen=[]
    def call(path):
        seen.append(path);assert launch.prior_technical.run is technical.run
        return 0
    monkeypatch.setattr(launch.original,'main',call)
    assert launch.main()==0 and seen==[auth]
    assert launch.prior_technical.run is saved and not p.OUTPUT.exists()
    assert len(list((tmp_path/'activation_attempts').glob('*.json')))==1

def test_actual_native_client_accounts_fixed_tools_requests(monkeypatch,tmp_path):
    import sqlite3
    from claude_platform_v2.client import ClaudeClient
    from verifier_stream_diagnostics_20261102.test_observer import Response,stream
    monkeypatch.setenv('ANTHROPIC_API_KEY','FAKE_KEY_TEST_ONLY')
    class Opener:
        def __init__(self):self.bodies=[]
        def open(self,request,**kwargs):
            self.bodies.append(json.loads(request.data))
            return Response(b'{"input_tokens":10}' if request.full_url.endswith('count_tokens') else stream('complete'))
    opener=Opener();real=ClaudeClient(run_id='offline-fixed-tools',line='opus',**p.LIMITS,max_seconds=60,
        config=p.ROOT/'opus_transfer_hybrid_20261102/haiku-5-5.toml',ledger_path=tmp_path/'ledger.sqlite',opener=opener)
    proxy=technical.TechnicalClient(real);tools=[dict(name='program',input_schema=dict(type='object'))]
    messages=[dict(role='user',content='Synthetic marker')]
    result=proxy.generate(system='Stable system',messages=messages,tools=tools)
    messages+= [dict(role='assistant',content=result.message['content']),dict(role='user',content='Now inspect')]
    proxy.generate(system='Stable system',messages=messages,tools=tools)
    assert len(opener.bodies)==4 and all(b['tools']==tools for b in opener.bodies)
    assert [b['tool_choice']['type'] for b in opener.bodies]==['none','none','auto','auto']
    with sqlite3.connect(tmp_path/'ledger.sqlite') as db:
        rows=db.execute('SELECT state,actual_tokens FROM calls ORDER BY created').fetchall()
    assert len(rows)==4 and all(row[0]=='known' for row in rows) and sum(row[1] for row in rows)==30

"""Task-independent signed-history fake client; no runner or VM entry point."""
import copy
import hashlib
import json
import re
from pathlib import Path
from claude_platform_v1.client import Result,load_config
from . import fixture

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

class FakeClient:
    def __init__(self):
        self.cfg=load_config(Path(__file__).resolve().parents[1]/'verifier_pair_20261102/haiku.toml');self.n=0;self.calls=[];self.signatures={}
    def _request(self,path,body,*,stream=False):
        self.calls.append(dict(endpoint=path,tool_choice=copy.deepcopy(body.get('tool_choice')),
                               tools=[t['name'] for t in body.get('tools',[])],real_http=False))
        for i,message in enumerate(body['messages']):
            if isinstance(message['content'],list):
                for block in message['content']:
                    if block['type']=='thinking':
                        bound=[body['system'],body.get('tools'),body['messages'][:i]]
                        if self.signatures.get(block['signature'])!=digest(bound):
                            raise RuntimeError('Fake server rejected a changed signed prefix')
        if path=='/messages/count_tokens':return 100
        if path!='/messages':raise AssertionError('Unexpected fake endpoint')
        self.n+=1
        signature='FAKE_SIGNATURE_'+str(self.n)
        self.signatures[signature]=digest([body['system'],body.get('tools'),body['messages']])
        thinking=dict(type='thinking',thinking='FAKE_PRIVATE_SENTINEL',signature=signature)
        if self.n==1:
            if body.get('tool_choice')!={'type':'none'}:raise AssertionError('First turn must disable calls without removing tools')
            content=[thinking,dict(type='text',text='Inspection has not occurred yet.')];stop='end_turn'
        else:
            observed=body['messages'][-1]['content']
            has_result=isinstance(observed,list) and any(v.get('type')=='tool_result' for v in observed)
            if has_result:
                observation='\n'.join(v.get('content','') for v in observed if v.get('type')=='tool_result')
                verdict='PASS' if re.search(r'(?m)^83\s*$',observation) else 'FAIL'
                action=dict(lang='verifier-report',code='VERDICT: '+verdict+'\nVerdict follows the actual cat observation.')
            else:action=dict(lang='bash',code='cat '+fixture.MARKER_PATH)
            content=[thinking,dict(type='tool_use',id='fake_'+str(self.n),name='program',input=action)];stop='tool_use'
        return Result('fake_'+str(self.n),dict(simulation=True,real_http=False,
            cost=dict(estimated_usd=0,total_tokens=0)),dict(model=self.cfg['model'],stop_reason=stop,content=content))

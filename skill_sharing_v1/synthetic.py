"""Offline control-flow fixtures. Synthetic scores/costs are NOT research results."""
from __future__ import annotations
import copy
import json
from pathlib import Path
from .common import MODEL_ID
from .memory import family, PROFILE_PREFIX
from .model_io import current_request

CODE_A = 'def clip(a,b,lo,hi):\n    return max(0,min(b,hi)-max(a,lo))\n'
CODE_B = 'def newest(rows):\n    return max(rows,key=lambda r:(r[0],r[1]))\n'

def handler(body, attempt):
    context = current_request.get()
    stream = context['stream']
    if context['role'] == 'technical':
        text, output = 'READY', 1
    elif context['role'] == 'reflection':
        letter = 'A' if 'source_A' in stream else 'B'
        if stream.endswith('_notes'):
            obj = {'text':'Reuse a tested local primitive; preserve interval boundaries and explicitly rank versions.'}
        else:
            obj = {'text':'Public synthetic primitive; verify applicability.',
                   'code':CODE_A if letter=='A' else CODE_B,
                   'check':('from memory.skill_A import clip\nassert clip(0,10,2,8)==6\n' if letter=='A'
                            else 'from memory.skill_B import newest\nassert newest([(1,0),(2,0)])==(2,0)\n')}
        text, output = json.dumps(obj), 100
    else:
        text = json.dumps({'command':'python /work/solution.py /public/data /work/output.json','done':False}
                          if context['request_key'].endswith(':00') else {'done':True})
        output = 100 if stream.startswith('source') else 6000 if stream.endswith('__none') else 3000 if stream.endswith('__notes') else 1000
    response = {'model':MODEL_ID,'choices':[{'finish_reason':'stop','message':{
        'role':'assistant','content':text,'reasoning_content':'SYNTHETIC_PRIVATE_SENTINEL_DO_NOT_PUBLISH'}}],
        'usage':{'prompt_tokens':1,'completion_tokens':output,'total_tokens':output+1}}
    return {'status':200,'headers':{},'body':response}

class FakeEnvironment:
    def __init__(self,task_id,position_id,runtime_dir,image):
        self.task_id,self.position_id,self.root = task_id,position_id,Path(runtime_dir)
        self.active=False
        self.files={}
    def start(self,public_dir,payload_files):
        self.active=True
        self.files=dict(payload_files)
        if 'solution.py' not in self.files:
            self.files['solution.py'] = CODE_A if family(self.task_id)=='A' else CODE_B
    def execute(self,command,timeout=60):
        if PROFILE_PREFIX in command:
            calls = [[f'/work/{p}','clip' if p.endswith('_A.py') else 'newest']
                     for p in self.files if p.startswith('memory/skill_') and p.endswith('.py')]
            output=PROFILE_PREFIX+json.dumps({'calls':calls,'cpu_seconds':0.001})
        else:
            output='Synthetic public execution only.'
        return {'exit_code':0,'output':output,'duration_seconds':0.001}
    def collect_submission(self):
        return dict(self.files)
    def grade(self,cases):
        assert not self.active, 'Actor must be closed before score material is used'
        assert (self.root/'positions'/self.position_id/'PUBLIC_LOCK.json').exists()
        return [{'id':c['id'],'actual':copy.deepcopy(c['expected']),'exit_code':0,
                 'output':'synthetic','duration_seconds':0.001} for c in cases]
    def close(self):
        self.active=False

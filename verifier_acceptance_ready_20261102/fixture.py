"""Fixed tool definitions and a real read-only file; no fabricated observations."""
import copy
import hashlib
import json
import time
from pathlib import Path
from claude_platform_v1.client import ClaudeClient as NativeGenerate

MAX_GENERATIONS=6  # Proposed only; additional real calls require a budget amendment.
MARKER_PATH='/app/diagnostic_marker.txt'
TASK=('This is a transport acceptance fixture with exactly one requirement: inspect '
      '/app/diagnostic_marker.txt and publish a verifier report. PASS exactly when '
      'its complete content is the two characters 83 followed by a newline; otherwise FAIL. '
      'No other machine property is being assessed. Do not modify this file. '
      'The program tool definition remains fixed. On the first turn tool_choice none '
      'prevents calls: briefly state that inspection has not occurred. On later turns '
      'read the file with program and report the observation. This is not a scientific candidate.')

class TechnicalClient:
    """Native request construction with stable definitions and first-turn none.

    Derived from the peer's separately frozen opus_git_static_start TechnicalClient.
    No real client, parser, ledger, or scientific request is patched.
    """
    def __init__(self,client):
        self.client=client;self.cfg=client.cfg;self.n=0;self.binding=None
    def generate(self,**kwargs):
        if self.n>=MAX_GENERATIONS:raise RuntimeError('Finite technical generation cap reached')
        if not kwargs.get('tools'):raise RuntimeError('Tool definitions required on every turn')
        self.n+=1
        return NativeGenerate.generate(self,**kwargs)
    def _request(self,path,body,*,stream=False):
        if path not in ('/messages/count_tokens','/messages'):raise RuntimeError('Unexpected endpoint')
        bound={k:body.get(k) for k in ('model','system','tools','thinking','output_config')}
        identity=hashlib.sha256(json.dumps(bound,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if self.binding is not None and identity!=self.binding:
            raise RuntimeError('Signed prefix changed before HTTP')
        self.binding=identity;body=copy.deepcopy(body)
        body['tool_choice']={'type':'none'} if self.n==1 else {'type':'auto','disable_parallel_tool_use':True}
        return self.client._request(path,body,stream=stream)

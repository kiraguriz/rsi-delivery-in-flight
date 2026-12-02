"""Transparent response observer. Persist event shapes, never generated content.

Pass ObserverOpener(existing_opener, output_directory) as the existing client's
opener in a separately frozen future run. This does not replay, settle, recover,
or reinterpret any request. The stopped experiment remains untouched.
"""
import collections
import json
from pathlib import Path
import re
import time
import uuid

EVENTS={'message_start','message_delta','message_stop','content_block_start',
        'content_block_delta','content_block_stop','ping','error'}
DELTAS={'text_delta','thinking_delta','signature_delta','input_json_delta',
        'compaction_delta','citations_delta'}
STOPS={'end_turn','max_tokens','stop_sequence','tool_use','pause_turn','refusal',
       'model_context_window_exceeded'}

def identifier(value):
    return value if isinstance(value,str) and re.fullmatch(r'(req|msg)_[A-Za-z0-9_-]{1,120}',value) else None

class ObservedResponse:
    def __init__(self,response,output):
        self.response=response;self.output=Path(output);self.start=time.monotonic()
        self.pending=[];self.pending_size=0;self.discard=False
        self.record=dict(http_status=response.status,
                         provider_request_id=identifier(response.headers.get('request-id')),
                         event_counts={},delta_counts={},message_stop_seen=False,
                         usage_seen=False,observer_decode_errors=0,oversize_events=0,
                         raw_bytes_observed=0,body_or_reasoning_saved=False)
    def __getattr__(self,name):return getattr(self.response,name)
    def __enter__(self):self.response.__enter__();return self
    def __exit__(self,typ,value,tb):
        self.record['exception_type']=typ.__name__ if typ else None
        self.record['elapsed_seconds']=round(time.monotonic()-self.start,6)
        self.record['unterminated_data_event']=bool(self.pending_size)
        try:
            return self.response.__exit__(typ,value,tb)
        finally:
            self.persist()
    def persist(self):
        # Diagnostics must not turn a successful provider request into an error.
        try:
            self.output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            with self.output.open('x') as f:json.dump(self.record,f,sort_keys=True)
            self.output.chmod(0o600)
        except OSError:
            pass
    def observe(self,raw):
        self.record['raw_bytes_observed']+=len(raw)
        line=raw.decode('utf-8').rstrip('\r\n')
        if line.startswith('data:'):
            self.pending_size+=len(line)
            if self.pending_size>65536:
                self.pending=[];self.discard=True
            elif not self.discard:self.pending.append(line[5:].lstrip())
        elif not line and self.pending_size:
            if self.discard:self.record['oversize_events']+=1
            else:self.event(json.loads('\n'.join(self.pending)))
            self.pending=[];self.pending_size=0;self.discard=False
    def event(self,event):
        typ=event.get('type');name=typ if typ in EVENTS else 'other'
        counts=self.record['event_counts'];counts[name]=counts.get(name,0)+1
        self.record['last_event_type']=name
        if typ=='content_block_delta':
            delta=(event.get('delta') or {}).get('type')
            name=delta if delta in DELTAS else 'other'
            counts=self.record['delta_counts'];counts[name]=counts.get(name,0)+1
            self.record['last_delta_type']=name
        if typ=='message_start':
            self.record['provider_message_id']=identifier((event.get('message') or {}).get('id'))
        if typ=='message_delta':
            stop=(event.get('delta') or {}).get('stop_reason')
            if stop is not None:self.record['stop_reason']=stop if stop in STOPS else 'other'
            if isinstance(event.get('usage'),dict):self.record['usage_seen']=True
        if typ=='message_stop':self.record['message_stop_seen']=True
    def __iter__(self):
        for raw in self.response:
            try:self.observe(raw)
            except Exception:
                self.record['observer_decode_errors']+=1
                self.pending=[];self.pending_size=0;self.discard=False
            yield raw

class ObserverOpener:
    def __init__(self,opener,output):self.opener=opener;self.output=Path(output)
    def open(self,request,**kwargs):
        # Count requests are already separately receipted by the unchanged client.
        response=self.opener.open(request,**kwargs)
        if request.full_url.rstrip('/').endswith('/messages'):
            return ObservedResponse(response,self.output/(uuid.uuid4().hex+'.json'))
        return response

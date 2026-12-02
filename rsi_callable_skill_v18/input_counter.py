"""Measured input admission through the real Responses token-count endpoint.

A count has no model-generation usage. HTTP attempts and unknown cash are kept
separate. The Backend owns lane/Flight lifecycle; this class never retries.
"""
import copy
import hashlib
import time
import uuid
from pathlib import Path
from model_providers_v2.http import Broken, NotSent
from rsiagent_return_v3.records import claim, encoded, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from .flight import AuditClient

FIELDS = frozenset(('conversation','input','instructions','model','parallel_tool_calls',
    'personality','previous_response_id','reasoning','text','tool_choice','tools','truncation'))
PATH = '/responses/input_tokens'


def count_body(body):
    """Copy official input_token_count_params fields; never mutate generation."""
    if not isinstance(body,dict) or not isinstance(body.get('model'),str):
        raise ValueError('A complete Responses generation body with a model is required')
    return copy.deepcopy({k:v for k,v in body.items() if k in FIELDS})


class InputCounter:
    def __init__(self,client,budget,output,*,guard=lambda:None,deadline_seconds=60):
        if not 0<deadline_seconds<=60:raise ValueError('Count timeout must fit 60 seconds')
        self.client,self.budget,self.output=client,budget,Path(output)
        self.guard,self.deadline_seconds=guard,float(deadline_seconds)

    def __call__(self,body,*,phase,position,role,purpose):
        self.guard()
        wire=count_body(body);identity=uuid.uuid4().hex
        root=self.output/'counts'/identity
        started=time.monotonic();timeout=self.deadline_seconds
        if self.budget is not None:
            self.budget.guard();timeout=min(timeout,self.budget.remaining_seconds())
        if timeout<=0:raise NotSent('No remaining work time for input count')
        request=dict(schema='skill-continuous-input-count/1',utc=utc(),operation='input_count',
            phase=phase,position=position,role=role,purpose=purpose,
            generation_body_sha256=hashlib.sha256(encoded(body)).hexdigest(),
            count_body_sha256=hashlib.sha256(encoded(wire)).hexdigest(),body=wire,
            endpoint=PATH,timeout_seconds=timeout,model_generation=False)
        claim(root/'COUNTREQUEST.json',request)
        audit=AuditClient(self.client,root,self.budget)
        try:
            reply=audit.call('POST',PATH,wire,timeout=timeout,stream=False)
            outcome=dict(utc=utc(),elapsed=time.monotonic()-started,http_attempt_count=audit.calls,
                status=reply.status,response=reply.record(),api_request_id=reply.headers.get('x-request-id'),
                model_generation=False,model_usage=None,cash_usd=None,cash_status='unknown',
                retry_allowed=False)
            if reply.status!=200:
                outcome.update(state='known_http_error',reason='Count HTTP failure; stop for review')
            elif (not isinstance(reply.body,dict) or reply.body.get('object')!='response.input_tokens'
                    or type(reply.body.get('input_tokens')) is not int or reply.body['input_tokens']<0):
                outcome.update(state='invalid_count',reason='Invalid count result schema')
            else:outcome.update(state='known',input_tokens=reply.body['input_tokens'])
            claim(root/'OUTCOME.json',outcome)
            if outcome['state']!='known':raise InfrastructureFailure(outcome['reason'])
            self.guard()
            return outcome['input_tokens']
        except Exception as exc:
            if not (root/'OUTCOME.json').exists():
                claim(root/'OUTCOME.json',dict(utc=utc(),elapsed=time.monotonic()-started,
                    state='not_sent' if isinstance(exc,NotSent) else 'unknown',
                    error=type(exc).__name__,reason=str(exc),http_attempt_count=audit.calls,
                    model_generation=False,model_usage=None,cash_usd=None,cash_status='unknown',retry_allowed=False))
            if isinstance(exc,(InfrastructureFailure,NotSent)):raise
            raise InfrastructureFailure('Input-count result is unknown; preserved, do not retry') from exc

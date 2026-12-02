"""Shared model provider integration; experiments own roles and public receipts."""
import contextlib
import contextvars
import contextlib
import copy
import dataclasses
import hashlib
import json
import threading
import time
import uuid
from pathlib import Path
from model_providers_v2 import responses
from model_providers_v2.http import Client
from model_providers_v2.usage import normalize, cash, problems, UsageError
from rsiagent_return_v3.records import claim, event, encoded, utc
from rsiagent_return_v3.transport import _scope, InfrastructureFailure, estimator
from .chain import Chains
from .native import kind as native_kind, system_prompt, observation
from model_providers_v2.native_tools import request_options, decode, validate_history, ToolProtocolError
from .model import profile as default_profile
from .flight import Flights,AuditClient
from .budget import BudgetExpired, BudgetStop
from .pricing import overlay, validate_request, response_issue, PricingError

TRUNCATED = ('The previous completion was cut by the per-response service envelope. '
    'No program or final action from it was executed. Send a shorter, '
    'complete action; your task and environment remain active.')


@contextlib.contextmanager
def request_scope(phase, position, seed):
    token=_scope.set((phase,position,seed))
    try:yield
    finally:_scope.reset(token)


class Capacity:
    def __init__(self, profile, guard=lambda:None):
        self.cv=threading.Condition();self.count=self.tokens=0;self.guard=guard
        self.lanes=profile.concurrency
        self.pool=profile.token_pool
    @contextlib.contextmanager
    def reserve(self,tokens):
        if self.pool is not None and tokens>self.pool:raise InfrastructureFailure('Single request exceeds configured admission pool')
        with self.cv:
            while self.count>=self.lanes or (self.pool is not None and self.tokens+tokens>self.pool):
                self.guard();self.cv.wait(.25)
            self.guard();self.count+=1;self.tokens+=tokens
        try:yield
        finally:
            with self.cv:
                self.count-=1;self.tokens-=tokens;self.cv.notify_all()


class Backend:
    def __init__(self, client, estimator, output, *, profile=None, guard=lambda:None, sleep=time.sleep, compact_deadline_seconds=2250, drain_seconds=2400,budget=None,failure_callback=None,calibration_compact_selector=None,input_counter=None):
        self.profile=overlay(profile or default_profile())
        if self.profile.dialect!='responses':raise InfrastructureFailure('This round requires Responses API')
        self.client,self.estimator,self.output=client,estimator,Path(output)
        self.guard,self.sleep=guard,sleep;self.fatal=threading.Event()
        self.capacity=Capacity(self.profile,self.admission_guard)
        self.last_request_id=contextvars.ContextVar('skill_request_id',default=None)
        self.chains=Chains(self.output,self.profile.compaction_item_types)
        if not 0<compact_deadline_seconds<=2400 or not compact_deadline_seconds<=drain_seconds:
            raise ValueError('Compact must fit the child drain and core closeout envelope')
        self.compact_deadline_seconds=compact_deadline_seconds;self.drain_seconds=drain_seconds
        self.flights=Flights(self.output);self.budget=budget;self.failure_callback=failure_callback
        self.failure_signal_errors=[]
        self.calibration_compact_selector=calibration_compact_selector
        self.input_counter=input_counter
        self._admission_cv=threading.Condition();self._admission_pauses=0
        self._watch_stop=threading.Event()
        self._deadline_watch=None
        if budget is not None and hasattr(budget,'remaining'):
            self._deadline_watch=threading.Thread(target=self._watch_deadline,daemon=True,name='skill-model-deadline')
            self._deadline_watch.start()
    def _watch_deadline(self):
        while not self._watch_stop.wait(.1):
            try:
                self.flights.expire_positions()
                if self.budget.remaining('grade')<=0 and self.flights.active:
                    self.request_drain(dict(reason='normal_model_deadline'))
            except Exception:
                self.fatal.set();self.request_drain(dict(reason='deadline_enforcement_error'));return
    def reset_group(self):
        if self.capacity.count or self.flights.active:raise InfrastructureFailure('Previous group has not drained')
        if self.fatal.is_set():raise InfrastructureFailure('Unsafe previous group cannot restart')
        self.flights=Flights(self.output)

    @contextlib.contextmanager
    def pause_admission(self):
        with self._admission_cv:self._admission_pauses+=1
        try:yield
        finally:
            with self._admission_cv:self._admission_pauses-=1;self._admission_cv.notify_all()

    def admission_guard(self):
        while True:
            with self._admission_cv:
                if not self._admission_pauses:break
                self._admission_cv.wait(.05)
            self.guard()
            if self.fatal.is_set():raise InfrastructureFailure('Accounting reconciliation failed')
            if self.budget is not None:self.budget.guard_model()
        self.guard()
        if self.budget is not None and hasattr(self.budget,'guard_model'):self.budget.guard_model()
        if self.fatal.is_set():raise InfrastructureFailure('A prior request requires reconciliation; no new send')
        self.flights.guard()
    def signal_failure(self,reason,*,position=None):
        # Local execution exceptions do not pass through _exchange. Close new
        # admission and wake sibling Flights before logging/VM cleanup/waiting.
        self.fatal.set()
        record=dict(reason=reason,position=position)
        self.request_drain(record)
        # IPC/logging failures cannot undo the already-started transport drain
        # or replace the original Actor exception.
        for action in (lambda:self.failure_callback(record) if self.failure_callback else None,
                       lambda:event(self.output/'LOCAL_FAILURES.jsonl','campaign_exception',**record)):
            try:action()
            except Exception as exc:self.failure_signal_errors.append(type(exc).__name__)
    def request_drain(self,request=None):
        left=self.budget.remaining('closeout') if self.budget is not None and hasattr(self.budget,'remaining') else self.drain_seconds
        self.flights.request(request,budget=min(self.drain_seconds,left))
    def drain(self,reason='adapter exit',budget=None):
        seconds=self.drain_seconds if budget is None else budget
        if self.budget is not None and hasattr(self.budget,'remaining'):seconds=min(seconds,self.budget.remaining('closeout'))
        return self.flights.drain(reason,seconds)
    def install(self):
        from rsiagent_return_v3.bootstrap import activate
        activate()
        from .model import install_verifier_config
        install_verifier_config()
        from llm.client import install_transport
        install_transport(self.chat)
    def close(self):
        self._watch_stop.set()
        if self._deadline_watch:self._deadline_watch.join(timeout=1)
        from .model import restore_verifier_config
        restore_verifier_config()
        from llm.client import install_transport
        install_transport(None)
    def actor_boundary(self,model,system):
        # Only the runtime wrapper knows which exact Actor system is active.
        # A target alias on its own can also mean the framework summarizer.
        return False
    def reminder(self,phase,*,actor=False):
        if not actor:return ''
        from .campaign import config
        from core.loop import _memory_revisit
        original=_memory_revisit(config(),'fold')
        if phase=='none':return original
        tools='rsi-skill list and rsi-skill show'
        if phase=='skills_live':tools+=', and rsi-skill run'
        return original+'\nSome earlier context was compacted. Optional peer artifacts remain available through '+tools+'.'
    def _deadline_get(self,audit,path,timeout,deadline):
        # Keep the shared HTTP implementation, but interrupt a slow JSON body
        # at this reconciliation's absolute deadline, like the Flight SSE path.
        from model_providers_v2.http import Client,Stream
        base=audit.base
        if hasattr(base,'call_with_deadline'):
            previous=getattr(audit,'operation_deadline',None);audit.operation_deadline=deadline
            try:return audit.call('GET',path,timeout=timeout,stream=False)
            finally:audit.operation_deadline=previous
        if not isinstance(base,Client):return audit.call('GET',path,timeout=timeout,stream=False)
        class Opener:
            def open(self,request,timeout):
                response=base.opener.open(request,timeout=min(timeout,max(.001,deadline-time.monotonic())))
                timer=threading.Timer(max(0.,deadline-time.monotonic()),lambda:Stream(response,base.key,time.monotonic(),time.monotonic).interrupt())
                timer.daemon=True;timer.start()
                class Response:
                    status=response.status;headers=response.headers
                    def read(self,*args):
                        try:return response.read(*args)
                        finally:timer.cancel()
                    def __enter__(self):return self
                    def __exit__(self,*args):timer.cancel();response.close()
                return Response()
        audit.base=Client(base.base_url,base.key,opener=Opener())
        try:return audit.call('GET',path,timeout=timeout,stream=False)
        finally:audit.base=base

    def _reconcile_cancelled(self,result,audit,root):
        response=result.response
        if not (result.state=='known' and isinstance(response,dict) and response.get('status') in ('cancelled','failed') and response.get('usage') is None):
            return result
        # No new model/count/compact admission while a known cancellation's
        # final accounting is checked. Never execute its output or replay it.
        with self.pause_admission():
            resolved=self._lookup_cancelled_usage(result,audit,root)
            if resolved.response.get('usage') is None:
                # Close globally before releasing the temporary pause: a peer
                # must not squeeze a new generation into unresolved accounting.
                self.fatal.set();self.request_drain(dict(reason='cancelled_usage_unresolved'))
            return resolved

    def _lookup_cancelled_usage(self,result,audit,root):
        response=result.response
        left=30.
        if self.budget is not None:
            left=min(left,self.budget.remaining('grade'),self.budget.remaining('closeout'))
        deadline=time.monotonic()+max(0.,left);attempts=[]
        for index in range(2):
            remaining=deadline-time.monotonic()
            if remaining<=0:break
            try:
                reply=self._deadline_get(audit,'/responses/'+result.response_id,min(15.,remaining),deadline)
                value=reply.body if isinstance(reply.body,dict) else {}
                public={k:value.get(k) for k in ('id','model','status','usage','service_tier')}
                identity_ok=(reply.status==200 and value.get('id')==result.response_id and value.get('model')==self.profile.model
                    and value.get('status') in ('cancelled','completed','failed') and value.get('service_tier')=='default')
                row=dict(index=index,http_status=reply.status,response=public,accepted=False)
                if reply.status==200 and not identity_ok:
                    row['error']='response identity/model/tier mismatch'
                    attempts.append(row);claim(root/'RECONCILIATION'/f'GET-{index+1}.json',row);break
                if identity_ok and isinstance(value.get('usage'),dict):
                    normalized=normalize(value['usage'],self.profile.usage,strict=True,cache_write_in_input=self.profile.cache_write_in_input)
                    if problems(normalized) or normalized['input']+normalized['output']<=0 or any(normalized.get(k) is None for k in ('input','output','cached_input','cache_write')):
                        raise ValueError('Retrieved usage remains incomplete or invalid')
                    row['accepted']=True;attempts.append(row);claim(root/'RECONCILIATION'/f'GET-{index+1}.json',row)
                    claim(root/'RECONCILIATION'/'RESULT.json',dict(passed=True,attempts=len(attempts),response_id=result.response_id,
                        original_receipt_unchanged=True,normalized_usage=normalized,read_only_get=True,canonical_terminal_status=value['status'],output_executable=False))
                    return dataclasses.replace(result,response=dict(response,usage=value['usage']))
                attempts.append(row);claim(root/'RECONCILIATION'/f'GET-{index+1}.json',row)
            except Exception as exc:
                row=dict(index=index,error=type(exc).__name__,accepted=False)
                if attempts and attempts[-1]['index']==index:attempts[-1].update(row)
                else:attempts.append(row)
                path=root/'RECONCILIATION'/f'GET-{index+1}.json'
                if not path.exists():claim(path,row)
                break
            if index==0 and deadline-time.monotonic()>.25:self.sleep(.25)
        claim(root/'RECONCILIATION'/'RESULT.json',dict(passed=False,attempts=len(attempts),response_id=result.response_id,
            original_receipt_unchanged=True,retained_risk_required=True,read_only_get=True))
        return result

    def _exchange(self,body,*,phase,position,role,count,compact=False,metadata=None):
        from .protocol import safety_identifier
        if compact:
            if 'safety_identifier' in body:
                raise InfrastructureFailure('Compact body contains an unsupported safety identifier')
        elif body.get('safety_identifier')!=safety_identifier():
            raise InfrastructureFailure('Generation requires the fixed skill safety identifier')
        try:validate_request(body)
        except PricingError as exc:
            return self._reject(body,phase=phase,position=position,role=role,count=count,reason=str(exc),metadata=metadata)
        # Endpoint compaction also defaults to auto unless set explicitly.
        # Keep every billable operation within the frozen Standard price table.
        body['service_tier']='default'
        self.admission_guard();request_id=uuid.uuid4().hex
        self.last_request_id.set(request_id);root=self.output/'requests'/request_id
        claim(root/'REQUEST.json',dict(body=body,phase=phase,position=position,role=role,
            provider=self.profile.summary(),input_reservation=count,output_reservation=self.profile.output_cap,
            operation='compact' if compact else 'response',**(metadata or {})))
        attempts=[];attempt_lock=threading.Lock();invoked=False;started=time.monotonic();raw=None
        audit=AuditClient(self.client,root,self.budget)
        effective=dataclasses.replace(self.profile,request_deadline_seconds=min(self.profile.request_deadline_seconds,
            self.compact_deadline_seconds)) if compact else self.profile
        def record(kind,**fields):
            with attempt_lock:
                row=dict(kind=kind,**fields);attempts.append(row)
                claim(root/'attempts'/f'{len(attempts):04d}.json',row)
        try:
            if self.budget is not None and hasattr(self.budget,'timeout'):
                left=self.budget.timeout(effective.request_deadline_seconds)
                effective=dataclasses.replace(effective,request_deadline_seconds=left,
                    idle_seconds=min(effective.idle_seconds,left),retry_wait_total_seconds=min(effective.retry_wait_total_seconds,left))
            with self.capacity.reserve(count+self.profile.output_cap):
                self.admission_guard()
                deadline=self.budget.position_deadline(position) if self.budget is not None and hasattr(self.budget,'position_deadline') else None
                flight=self.flights.enter(request_id,position=position,deadline=deadline,
                    clock=self.budget.clock if deadline is not None else time.time);invoked=True
                dispatch_started=time.monotonic();dispatch_started_utc=utc()
                event(self.output/'REQUESTS.jsonl','send',request_id=request_id,phase=phase,position=position,
                    role=role,body_sha256=hashlib.sha256(encoded(body)).hexdigest(),dispatch_started_monotonic=dispatch_started)
                method=responses.compact if compact else responses.exchange
                result=method(audit,effective,body,record=record,sleep=self.sleep,flight=flight)
                dispatch_finished=time.monotonic();dispatch_finished_utc=utc()
                self.flights.returned(request_id)
                receipt=dataclasses.asdict(result)
                claim(root/'RECEIPT.json',receipt)
                result=self._reconcile_cancelled(result,audit,root)
                raw=result.response.get('usage') if isinstance(result.response,dict) else None
                normalized=None;estimate=None;issues=[];usage_error=None;cash_error=None
                answer=None
                if result.state=='known':
                    if compact:
                        if not isinstance(result.response.get('output'),list):raise ValueError('Invalid compact window')
                        output=result.response['output']
                    else:
                        answer=responses.read(self.profile,result.response)
                        if not answer.model.startswith(self.profile.model_prefix):raise ValueError('Model prefix mismatch')
                        output=answer.output
                    try:
                        normalized=normalize(raw,self.profile.usage,strict=False,
                            cache_write_in_input=self.profile.cache_write_in_input)
                        if normalized['input']==0 and normalized['output']==0:
                            usage_error='all-zero usage is not measured zero consumption'
                        else:issues=problems(normalized)
                    except UsageError as exc:usage_error=str(exc)
                    if normalized is not None and not usage_error:
                        try:estimate=cash(normalized,self.profile.prices)
                        except Exception as exc:
                            cash_error=type(exc).__name__
                accounting_issues=list(issues)
                written=normalized.get('cache_write') if normalized else None
                input_complete=(self.profile.cache_write_in_input is True or (written is not None
                    and (self.profile.cache_write_in_input is False or written==0)))
                if not input_complete:accounting_issues.append('cache_write inclusion or amount is unconfirmed')
                tier_issue=response_issue(result.response)
                if tier_issue:accounting_issues.append(tier_issue)
                if cash_error:accounting_issues.append('cash calculation failed: '+cash_error)
                actual_cash=(estimate['amount'] if estimate and not accounting_issues and not usage_error
                    and all(normalized.get(k) is not None for k in ('input','output','cached_input','cache_write')) else None)
                physical_events=[]
                for a in attempts:
                    if (physical_events and a.get('outcome')=='http_error'
                            and physical_events[-1].get('outcome')=='rate_limited_final'
                            and (a.get('kind'),a.get('status'))==(physical_events[-1].get('kind'),physical_events[-1].get('status'))):
                        continue
                    physical_events.append(a)
                physical=[dict(**a,http_status=a.get('status'),
                    model_generation_attempt=a.get('kind') in ('compact','create'),
                    usage_known=bool(normalized and not usage_error and a.get('kind')==('compact' if compact else 'create')
                        and a.get('outcome') in ('terminal','answered'))) for a in physical_events]
                outcome=dict(state=result.state,raw_usage=raw,normalized_usage=normalized if not usage_error else None,
                    cash_usd=actual_cash,cash_estimate=estimate,provider_attempts=physical,
                    response_id=result.response_id,recovered=result.recovered,reason=result.reason,
                    last_sequence=result.last_sequence,rate_limited_attempts=result.rate_limited,
                    rate_limit_wait=result.rate_limit_wait,include_dropped=result.include_dropped,
                    http_attempt_count=audit.calls,provider_http_attempt_count=result.attempts,provider_events=attempts,
                    stopped=result.stopped or self.flights.halted.is_set(),effective_request_deadline_seconds=effective.request_deadline_seconds,usage_inconsistent=issues,
                    cache_write_in_input=self.profile.cache_write_in_input,accounting_issues=accounting_issues,
                    usage_accounting_complete=result.state=='known' and normalized is not None and not usage_error and not accounting_issues and input_complete,
                    returned_service_tier=result.response.get('service_tier') if isinstance(result.response,dict) else None,
                    requested_service_tier='default',
                    cash_error=cash_error,elapsed=time.monotonic()-started,phase=phase,position=position,role=role,
                    dispatch_started_utc=dispatch_started_utc,dispatch_finished_utc=dispatch_finished_utc,
                    dispatch_started_monotonic=dispatch_started,dispatch_finished_monotonic=dispatch_finished,
                    **(metadata or {}))
                if result.reply is not None:outcome['status']=result.reply.status
                if self.budget is not None and hasattr(self.budget,'settle_request'):
                    try:self.budget.settle_request(root,outcome)
                    except BudgetStop as exc:
                        if usage_error:outcome.update(state='known_no_usage',usage_error=usage_error,usage_reported=normalized)
                        outcome['budget_stop_detail']=str(exc)
                        claim(root/'OUTCOME.json',outcome)
                        raise
                if result.state!='known':
                    self.fatal.set();claim(root/'OUTCOME.json',outcome)
                    raise InfrastructureFailure('No usable provider result; receipt retained, do not resend')
                if tier_issue:
                    claim(root/'OUTCOME.json',outcome);self.fatal.set()
                    raise InfrastructureFailure(tier_issue)
                if usage_error:
                    outcome.update(state='known_no_usage',usage_error=usage_error,usage_reported=normalized)
                    claim(root/'OUTCOME.json',outcome);self.fatal.set()
                    raise InfrastructureFailure('Known response without usable usage; preserved, not executed')
                if self.budget is not None and hasattr(self.budget,'guard_model'):self.budget.guard_model()
                if compact:
                    outcome['finish_reason']='compact';claim(root/'OUTCOME.json',outcome)
                    return request_id,output,normalized
                cut=answer.status=='incomplete' and answer.incomplete_reason in self.profile.truncation_reasons
                outcome['finish_reason']='length' if cut else answer.status
                outcome['model_outcome_usable']=answer.status=='completed' or cut
                outcome['encrypted_reasoning_missing']=result.include_dropped or any(
                    item.get('type')=='reasoning' and not item.get('encrypted_content') for item in answer.output)
                claim(root/'OUTCOME.json',outcome)
                if answer.status!='completed' and not cut:
                    self.fatal.set();raise InfrastructureFailure('Provider returned an unusable terminal state')
                returned=TRUNCATED if cut else answer.text
                tool_kind=(metadata or {}).get('native_tool_kind')
                if tool_kind:
                    try:
                        if cut:raise ToolProtocolError('Incomplete native action is not executable')
                        decoded=decode(answer.output,tool_kind)
                        returned=decoded.action_json
                    except ToolProtocolError as exc:
                        outcome['native_tool_error']=str(exc)
                        outcome['model_outcome_usable']=False
                        # Accounting is already complete; invalid action is known,
                        # is never executed, and cannot fall back to assistant text.
                        from rsiagent_return_v3.records import save
                        save(root/'OUTCOME.json',outcome)
                        raise InfrastructureFailure('Known response has no valid native action') from exc
                carried=([item for item in answer.output if responses.is_compaction(self.profile,item)]
                    +[responses.message('assistant',returned)]) if cut else [item for item in answer.output if responses.carriable(item)]
                return request_id,returned,carried,normalized
        except Exception as exc:
            self.flights.returned(request_id)
            if isinstance(exc,BudgetExpired):
                # Known accounting already settled, or refused before send.
                # An active unknown result still follows the fatal path below.
                if self.budget is not None and hasattr(self.budget,'settle_request'):
                    try:self.budget.settle_request(root,locals().get('outcome',{}))
                    except BudgetStop:
                        self.fatal.set();self.request_drain(dict(reason='unknown_at_deadline'));raise
                if not (root/'OUTCOME.json').exists():claim(root/'OUTCOME.json',dict(locals().get('outcome',{'state':'not_sent','http_attempt_count':audit.calls,'normalized_usage':None,'cash_usd':None}),normal_deadline=True,unfinished=True))
                raise
            self.fatal.set()
            if self.budget is not None and hasattr(self.budget,'settle_request'):
                try:self.budget.settle_request(root,locals().get('outcome',{}))
                except BudgetStop:pass
            if not (root/'OUTCOME.json').exists() and locals().get('outcome',{}).get('usage_accounting_complete') is True:
                outcome.update(execution_aborted=True,model_outcome_usable=False,exception=type(exc).__name__)
                claim(root/'OUTCOME.json',outcome)
            if not (root/'OUTCOME.json').exists():
                claim(root/'OUTCOME.json',dict(state='invalid_receipt' if audit.calls else 'not_sent',http_attempt_count=audit.calls,
                    exception=type(exc).__name__,provider_attempts=[dict(**a,http_status=a.get('status'),usage_known=False) for a in attempts],
                    cash_usd=None,raw_usage=raw,normalized_usage=None))
            if invoked:self.request_drain(dict(reason='request outcome requires reconciliation'))
            if isinstance(exc,InfrastructureFailure):raise
            raise InfrastructureFailure('Invalid provider result; preserve receipts without replay') from exc
        finally:
            self.flights.land(request_id)
    def _estimate(self,prepared,system,user):
        previous=prepared['previous_usage']
        if previous and not prepared['compaction_reminder']:
            extra=prepared['history'][len(prepared['state']['history']):]
            return max(0,previous['input']+previous['output']-prepared['previous_injected'])+self.estimator.count(
                [dict(role='system',content=system)]+extra+[dict(role='user',content=user)])
        return self.estimator.count([dict(role='system',content=system),dict(role='user',
            content=json.dumps(prepared['input'],ensure_ascii=False)),dict(role='user',content=user)])

    def _reject(self,body,*,phase,position,role,count,reason,metadata=None):
        request_id=uuid.uuid4().hex;self.last_request_id.set(request_id)
        root=self.output/'requests'/request_id
        claim(root/'REQUEST.json',dict(body=body,phase=phase,position=position,role=role,
            provider=self.profile.summary(),operation='response',input_reservation=count,
            output_reservation=self.profile.output_cap,**(metadata or {})))
        claim(root/'OUTCOME.json',dict(state='not_sent',reason=reason,hard_cap=self.profile.input_hard_cap,
            provider_attempts=[],http_attempt_count=0,normalized_usage=None,raw_usage=None,cash_usd=None,
            **(metadata or {})))
        event(self.output/'REQUESTS.jsonl','not_sent',request_id=request_id,reason=reason)
        raise InfrastructureFailure(reason+'; request not sent')

    def _prepared_call(self,model,system,user,*,history=None,image=None,durable_user=None):
        self.admission_guard()
        if not model.startswith('provider/') or image:raise InfrastructureFailure('Unfrozen role or unsupported visual endpoint')
        if not isinstance(user,str) or not isinstance(system,str):raise InfrastructureFailure('Text-only deployment')
        phase,position,seed=_scope.get();role=model.split('/',1)[1]
        tool_kind=native_kind(self,model,system)
        wire_system=system_prompt(system,tool_kind)
        durable=user if durable_user is None else durable_user
        # Convert only authored framework prose. Ephemeral peer cards follow the
        # raw observation and must not be swallowed by contract replacement.
        suffix=user[len(durable):] if user.startswith(durable) else None
        wire_user=observation(durable,tool_kind)+suffix if suffix is not None else observation(user,tool_kind)
        options=request_options(tool_kind) if tool_kind else {}
        try:tool_tokens=self.estimator.count([dict(role='user',content=json.dumps(options,ensure_ascii=False))]) if options else 0
        except Exception:
            if self.input_counter is None:raise
            tool_tokens=None
        fold_reminder=self.reminder(phase,actor=self.actor_boundary(model,system))
        try:prepared=self.chains.prepare(identity=[phase,position,role],system=system,
            history=history,user=wire_user,durable_user=durable,tool_kind=tool_kind)
        except (ValueError,OSError,KeyError) as exc:raise InfrastructureFailure('Invalid durable conversation chain') from exc
        return dict(phase=phase,position=position,seed=seed,role=role,tool_kind=tool_kind,
            wire_system=wire_system,wire_user=wire_user,options=options,tool_tokens=tool_tokens,
            fold_reminder=fold_reminder,durable=durable,prepared=prepared)

    def _wire_body(self,call,items,notice='',*,temperature=None,top_p=None):
        prepared=call['prepared']
        current_items=copy.deepcopy(prepared['current_items'])
        if notice:
            field='output' if current_items[-1].get('type')=='function_call_output' else 'content'
            current_items[-1][field]+=notice
        validate_history(items+current_items,allow_pending=False)
        result=responses.body(self.profile,call['wire_system'],items+current_items,
            seed=call['seed'],temperature=temperature,top_p=top_p)
        result.update(call['options'])
        from .protocol import safety_identifier
        result['safety_identifier']=safety_identifier()
        result['service_tier']='default'
        validate_request(result)
        return result

    def _exact_count(self,body,*,phase,position,role,purpose,estimate):
        """A count occupies a lane and a drain-visible lifecycle, never a generation."""
        if self.input_counter is None:raise InfrastructureFailure('Exact input counter is not configured')
        self.admission_guard()
        identity=uuid.uuid4().hex;root=self.output/'input_counts'/identity
        digest=hashlib.sha256(encoded(body)).hexdigest()
        claim(root/'REQUEST.json',dict(body_sha256=digest,phase=phase,position=position,role=role,
            purpose=purpose,legacy_estimate=estimate,operation='input_tokens',generation=False))
        started=time.monotonic();entered=False
        try:
            # The count service performs no generation, but shares the request
            # lanes. Its own HTTP client must impose a bounded timeout.
            with self.capacity.reserve(0):
                self.admission_guard();self.flights.enter(identity);entered=True
                counted_body=copy.deepcopy(body)
                count=self.input_counter(counted_body,phase=phase,position=position,role=role,purpose=purpose)
                if hashlib.sha256(encoded(counted_body)).hexdigest()!=digest:
                    raise ValueError('Input counter changed the measured body')
                if type(count) is not int or count<0:raise ValueError('Invalid exact full input token count')
                self.admission_guard()
                claim(root/'OUTCOME.json',dict(state='known',input_tokens=count,body_sha256=digest,
                    legacy_estimate=estimate,estimate_minus_exact=estimate-count if estimate is not None else None,
                    estimate_to_exact_ratio=estimate/count if estimate is not None and count else None,
                    phase=phase,position=position,role=role,purpose=purpose,generation=False,
                    elapsed=time.monotonic()-started))
                return count,identity
        except Exception as exc:
            if not (root/'OUTCOME.json').exists():
                claim(root/'OUTCOME.json',dict(state='count_failed',error=type(exc).__name__,
                    body_sha256=digest,purpose=purpose,generation=False,elapsed=time.monotonic()-started))
            if isinstance(exc,BudgetExpired):raise
            self.signal_failure('input_token_count_failed',position=position)
            raise InfrastructureFailure('Exact input count failed; no generation dispatched') from exc
        finally:
            if entered:self.flights.returned(identity);self.flights.land(identity)

    def _legacy_estimate(self,prepared,wire_system,user,tool_tokens):
        try:return self._estimate(prepared,wire_system,user)+tool_tokens
        except Exception:
            if self.input_counter is None:raise
            # The legacy tokenizer is a diagnostic in exact mode. Its failure
            # cannot veto an otherwise measurable full request.
            return None

    def preview_count(self,model,system,user,*,history=None,temperature=None,top_p=None,image=None,
                      _durable_user=None,**kwargs):
        """Measure the exact next full request without generation or chain commit."""
        call=self._prepared_call(model,system,user,history=history,image=image,durable_user=_durable_user)
        prepared=call['prepared'];notice=call['fold_reminder'] if prepared['compaction_reminder'] else ''
        body=self._wire_body(call,prepared['input'],notice,temperature=temperature,top_p=top_p)
        estimate=self._legacy_estimate(prepared,call['wire_system'],call['wire_user']+notice,call['tool_tokens'])
        count,_=self._exact_count(body,phase=call['phase'],position=call['position'],role=call['role'],
            purpose='pressure_preview',estimate=estimate)
        return count

    def chat(self,model,system,user,max_tokens=None,temperature=None,reasoning_effort=None,
             history=None,image=None,top_p=None,_durable_user=None,**kwargs):
        call=self._prepared_call(model,system,user,history=history,image=image,durable_user=_durable_user)
        phase,position,seed,role=(call[k] for k in ('phase','position','seed','role'))
        prepared=call['prepared'];wire_system=call['wire_system'];wire_user=call['wire_user']
        tool_kind=call['tool_kind'];tool_tokens=call['tool_tokens'];fold_reminder=call['fold_reminder'];durable=call['durable']
        notice=fold_reminder if prepared['compaction_reminder'] else ''
        estimate=self._legacy_estimate(prepared,wire_system,wire_user+notice,tool_tokens)
        count=estimate;count_id=None
        items=prepared['input'];endpoint_window=None;compact_request=None;reason=None
        pinned=[responses.message('user',prepared['first_wire_user'])] if prepared['history'] else []
        irreducible=None
        if self.input_counter is None:
            irreducible=self.estimator.count([dict(role='system',content=wire_system)]+pinned+
                [dict(role='user',content=wire_user+fold_reminder)])+tool_tokens
        def body(current):
            return self._wire_body(call,current,notice,temperature=temperature,top_p=top_p)
        if self.input_counter is not None:
            count,count_id=self._exact_count(body(items),phase=phase,position=position,role=role,
                purpose='generation_admission',estimate=estimate)
        elif irreducible>self.profile.input_hard_cap:
            self._reject(body(items),phase=phase,position=position,role=role,count=count,
                reason='Current content and pinned task exceed frozen input hard cap')
        if count>self.profile.input_hard_cap:
            reason='safety'
        elif self.profile.compaction_mode=='endpoint':
            previous=prepared['previous_usage']
            if self.input_counter is not None:context=count
            else:
                context=(max(0,previous['input']+previous['output']-prepared['previous_injected']) if previous
                    and not prepared['compaction_reminder'] else self.estimator.count([
                        dict(role='system',content=system),dict(role='user',content=json.dumps(items,ensure_ascii=False))]))
            if context>self.profile.compaction_threshold:reason='threshold'
        if self.calibration_compact_selector is not None and self.calibration_compact_selector(prepared,phase,position,role):
            reason='calibration_forced_endpoint'
        if reason and items:
            tail=prepared['compact_tail'];compact_items=items[:-len(tail)] if tail else items
            validate_history(compact_items,allow_pending=False)
            if self.input_counter is not None and not compact_items:
                self._reject(body(items),phase=phase,position=position,role=role,count=count,
                    reason='No complete earlier context is available for safe compaction',
                    metadata=dict(input_count_id=count_id,input_count_source='official_full_body'))
            metadata=dict(compact_reason=reason,safety_compaction=reason=='safety')
            compact_request,endpoint_window,_=self._exchange(responses.compact_body(self.profile,compact_items),
                phase=phase,position=position,role=role+'_compact',count=count,compact=True,metadata=metadata)
            endpoint_window=endpoint_window+tail
            items=[responses.message('user',prepared['first_wire_user'])]+endpoint_window
            prepared['input']=items;prepared['compaction_reminder']=True;prepared['endpoint_window']=endpoint_window
            prepared['endpoint_prefix_length']=len(endpoint_window)+len(prepared['current_items'])
            notice=fold_reminder
            estimate=self._legacy_estimate(prepared,wire_system,wire_user+notice,tool_tokens)
            count=estimate
            if self.input_counter is not None:
                count,count_id=self._exact_count(body(items),phase=phase,position=position,role=role,
                    purpose='generation_admission_after_compact',estimate=estimate)
            event(self.output/'CHAIN_EVENTS.jsonl','safety_compaction' if reason=='safety' else 'endpoint_compaction',
                chain=prepared['key'],request_id=compact_request,current_user_excluded=True)
        metadata=dict(safety_compaction=reason=='safety',compact_reason=reason,compaction_request_id=compact_request,native_tool_kind=tool_kind,tool_declaration_reservation=tool_tokens)
        if self.input_counter is not None:
            metadata.update(input_count_id=count_id,input_count_source='official_full_body',legacy_input_estimate=estimate)
        if count>self.profile.input_hard_cap:
            self._reject(body(items),phase=phase,position=position,role=role,count=count,
                reason='Retained context exceeds frozen input hard cap after compaction',metadata=metadata)
        request_id,text,output,usage=self._exchange(body(items),phase=phase,position=position,role=role,count=count,metadata=metadata)
        try:
            injected=max(0,self.estimator.count([dict(role='user',content=user+notice)])-
                self.estimator.count([dict(role='user',content=durable)]))
        except Exception:
            if self.input_counter is None:raise
            injected=0
        durable_items=[dict(item) for item in prepared['current_items']]
        durable_field='output' if durable_items[-1].get('type')=='function_call_output' else 'content'
        durable_items[-1][durable_field]=observation(durable,tool_kind)
        self.chains.commit(prepared,request_id=request_id,text=text,
            output=((endpoint_window+durable_items) if endpoint_window else [])+output,
            usage=usage,injected_estimate=injected)
        return text

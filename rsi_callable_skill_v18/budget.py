"""Campaign-wide durable, atomic actual-usage accounting and wall deadlines.

Constructing does not begin the authorization clock. The first real preflight
must call start_preflight(), using a path shared by all repair/run successors.
"""
import contextlib
import contextvars
import fcntl
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path
from model_providers_v2.usage import tier
from model_providers_v2.http import NotSent
from .pricing import overlay


class BudgetExpired(NotSent):
    """Normal time exhaustion: retain unfinished status, lock, grade, clean up."""


class AdmissionClosed(BudgetExpired):
    """The last 120 seconds accept in-flight work/tools, but no new model POST."""


NEW_SEND_MARGIN_SECONDS=120


class BudgetStop(NotSent):
    """Unsafe accounting, enforcement failure or a non-time campaign ceiling."""


LIMITS = dict(work_seconds=16200, closeout_seconds=1800, preflight_seconds=1200,
              group_seconds=3000, model_seconds=900, max_model_attempts=800,
              max_http_attempts=2000, max_tokens=30000000, max_cash_usd=None,
              max_groups=4, cancel_headroom=16)
_POSITION = contextvars.ContextVar('stream_position', default=None)
_STAGE = contextvars.ContextVar('skill_budget_stage', default='model')


class Budget:
    def __init__(self, path, profile=None, *, clock=time.time, limits=None, callback=None):
        self.path=Path(path); self.profile=overlay(profile) if profile is not None else None; self.clock=clock; self.callback=callback
        self.limits=dict(LIMITS)
        if limits:
            for k,v in limits.items():
                if k not in LIMITS or LIMITS[k] is None or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0 or v>LIMITS[k]:
                    raise ValueError('Only smaller positive test bounds are allowed: '+k)
            self.limits.update(limits)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock(); self.group=None
        with self._state() as s:
            if s and s.get('limits')!=self.limits:raise BudgetStop('Campaign policy changed across restart')
            if not s:s.update(schema='skill-stream12-budget/1',limits=self.limits,origin=None,
                preflight_finished=False,groups={},positions={},http_attempts=0,model_attempts=0,
                actual_tokens=0,actual_cash_usd=0.,tickets={},halted=None,input_count_cash='unknown')
            if any(t['state']=='pending' and t.get('owner_pid')!=os.getpid() for t in s.get('tickets',{}).values()):
                s['halted']=s['halted'] or 'Prior-process pending attempts require reconciliation; no replay'

    @contextlib.contextmanager
    def _state(self):
        with self.lock, self.path.with_suffix(self.path.suffix+'.lock').open('a+b') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            try:
                s=json.loads(self.path.read_text()) if self.path.exists() else {}
                before=json.dumps(s,sort_keys=True)
                yield s
                # Deadline polls/guards are read-only: do not rewrite/fsync a
                # growing authorization ledger ten times every second.
                after=json.dumps(s,sort_keys=True)
                if after!=before:
                    tmp=self.path.with_name(self.path.name+'.'+uuid.uuid4().hex+'.tmp')
                    with tmp.open('w') as f:
                        f.write(after+'\n');f.flush();os.fsync(f.fileno())
                    os.replace(tmp,self.path)
            finally:fcntl.flock(lock,fcntl.LOCK_UN)

    def snapshot(self):
        with self._state() as s:
            return json.loads(json.dumps(s))

    def start_preflight(self):
        with self._state() as s:
            if s['origin'] is None:s['origin']=self.clock()
            self._guard(s,'model' if s['preflight_finished'] else 'preflight')
        return self.snapshot()['origin']

    def finish_preflight(self):
        with self._state() as s:
            self._guard(s,'model' if s['preflight_finished'] else 'preflight');s['preflight_finished']=True

    def _remaining(self,s,stage):
        if s['origin'] is None:raise BudgetStop('First real preflight has not started campaign clock')
        now=self.clock(); end=s['origin']+self.limits['work_seconds']
        if stage=='closeout':end+=self.limits['closeout_seconds']
        elif stage=='preflight' or not s['preflight_finished']:
            end=min(end,s['origin']+self.limits['preflight_seconds'])
        elif self.group is not None:
            group=s['groups'][self.group]
            end=min(end,group['origin']+self.limits['group_seconds'])
            position=s['positions'].get(_POSITION.get())
            if position and stage=='model':end=min(end,position['origin']+self.limits['model_seconds'])
            elif position and stage=='grade' and position.get('grade_origin') is not None:
                end=min(end,position['grade_origin']+900)
        return max(0.,end-now)

    def _guard(self,s,stage):
        if s['halted'] and stage not in ('closeout',):raise BudgetStop(s['halted'])
        if self._remaining(s,stage)<=0:raise BudgetExpired(stage+' deadline reached')

    def position_deadline(self,pid):
        with self._state() as s:
            position=s['positions'].get(pid)
            if position is None:raise BudgetStop('Flight has no admitted position')
            group=s['groups'][position['group']]
            return min(s['origin']+self.limits['work_seconds'],group['origin']+self.limits['group_seconds'],
                position['origin']+self.limits['model_seconds'])

    def remaining(self,stage=None):
        with self._state() as s:return self._remaining(s,stage or _STAGE.get())
    remaining_seconds=remaining

    def timeout(self,default,stage=None):
        left=self.remaining(stage)
        if left<=0:raise BudgetExpired((stage or _STAGE.get())+' deadline reached')
        return max(.001,min(float(default),left))

    def guard(self):
        with self._state() as s:self._guard(s,'model')
    guard_model=guard

    def current_stage(self):return _STAGE.get()

    def guard_environment(self,stage=None):
        with self._state() as s:self._guard(s,stage or _STAGE.get())

    @contextlib.contextmanager
    def stage(self,stage):
        if stage not in ('model','grade','closeout','preflight'):raise ValueError(stage)
        token=_STAGE.set(stage)
        try:yield
        finally:_STAGE.reset(token)

    def admit_group(self,gid=None):
        with self._state() as s:
            self._guard(s,'model')
            if not s['preflight_finished']:raise BudgetStop('Preflight must finish before groups')
            if gid is not None and gid in s['groups']:raise BudgetStop('Started group cannot be replayed or reset')
            if len(s['groups'])>=self.limits['max_groups']:
                raise BudgetStop('No second round or extra group is authorized')
            if self._remaining(s,'model')<self.limits['group_seconds']:
                raise BudgetExpired('Insufficient remaining work time for a complete group')
        return True

    def start_group(self,gid):
        self.admit_group(gid)
        with self._state() as s:
            if gid in s['groups']:
                if s['groups'][gid].get('finished'):raise BudgetStop('Group already ended; do not replay')
            else:s['groups'][gid]=dict(origin=self.clock(),finished=False)
        self.group=gid;self.guard()

    def end_group(self):
        if self.group is not None:
            with self._state() as s:s['groups'][self.group]['finished']=True
            self.group=None

    def admit_position(self,pid):
        with self._state() as s:
            self._guard(s,'grade')
            if pid in s['positions']:raise BudgetStop('Started position cannot be replayed')
            if self._remaining(s,'grade')<self.limits['model_seconds']+900:
                raise BudgetExpired('Insufficient flow/work time for task phase plus native grading reserve')

    @contextlib.contextmanager
    def position(self,pid):
        self.admit_position(pid)
        with self._state() as s:s['positions'][pid]=dict(origin=self.clock(),finished=False,group=self.group)
        token=_POSITION.set(pid)
        try:yield
        finally:
            with self._state() as s:s['positions'][pid]['finished']=True
            _POSITION.reset(token)

    @contextlib.contextmanager
    def grading(self,pid):
        with self._state() as s:s['positions'][pid]['grade_origin']=self.clock()
        token=_POSITION.set(pid)
        try:
            with self.stage('grade'):yield
        finally:_POSITION.reset(token)

    @staticmethod
    def is_normal_expiry(exc):return isinstance(exc,BudgetExpired)

    def halt(self,reason):
        with self._state() as s:s['halted']=s['halted'] or reason
        if self.callback:self.callback(dict(reason=reason))

    def _pending(self,s):
        pending=[t for t in s['tickets'].values() if t['state'] in ('pending','known_terminal_unmetered')]
        return sum(t['tokens'] for t in pending),sum(t['cash'] for t in pending)

    def _guard_new_send(self,s,kind):
        allowed=('generation','response','count','input_tokens','compact',
                 '/responses','/responses/compact','/responses/input_tokens')
        if kind not in allowed:raise ValueError('Unrecognized new-send operation: '+str(kind))
        self._guard(s,'model')
        if self._remaining(s,'model')<=NEW_SEND_MARGIN_SECONDS:
            raise AdmissionClosed('New model/count/compact POST admission closed for 120-second completion margin')

    def guard_new_send(self,kind):
        # This is deliberately separate from guard_model(): already-dispatched
        # responses, Verifiers and local tools keep their original 900s window.
        with self._state() as s:self._guard_new_send(s,kind)

    def reserve_http(self,method,path,*,request=None):
        cancel=method=='POST' and path.endswith('/cancel')
        reconciliation=cancel or method=='GET'
        generation=method=='POST' and path in ('/responses','/responses/compact')
        with self._state() as s:
            if method=='POST' and path in ('/responses','/responses/compact','/responses/input_tokens'):
                self._guard_new_send(s,path)
            elif not cancel:self._guard(s,'closeout' if reconciliation else 'model')
            http_limit=self.limits['max_http_attempts']-(0 if cancel else self.limits['cancel_headroom'])
            if s['http_attempts']>=http_limit and not cancel:raise BudgetStop('HTTP budget reserved for cancellation')
            if generation and s['model_attempts']>=self.limits['max_model_attempts']:raise BudgetStop('Generation attempt budget exhausted')
            tokens=0;cost=0.
            if generation:
                if self.profile is None:raise BudgetStop('Generation requires frozen prices and profile')
                # Exact-count admission is diagnostic. Billing is settled from
                # provider input/output totals; never substitute count here.
                inp=max(self.profile.max_input,getattr(self.profile,'context_window',self.profile.max_input))
                tokens=inp+self.profile.output_cap
                prices=self.profile.prices
                rates=prices.get(tier(inp,prices))
                # Cache-write input may cost more than uncached input. Reserve
                # the most expensive possible input classification.
                cost=None
                if rates and all(rates.get(k) is not None for k in ('input','cached_input','cache_write','output')):
                    cost=(inp*max(rates[k] for k in ('input','cached_input','cache_write'))+
                        self.profile.output_cap*rates['output'])/prices['per_tokens']
                if cost is None:raise BudgetStop('Unknown maximum model cash reservation')
                pt,pc=self._pending(s)
                if s['actual_tokens']+pt+tokens>self.limits['max_tokens']:raise BudgetStop('Token budget exhausted')
                if self.limits['max_cash_usd'] is not None and s['actual_cash_usd']+pc+cost>self.limits['max_cash_usd']:raise BudgetStop('Model cash budget exhausted')
            ticket=uuid.uuid4().hex;s['http_attempts']+=1;s['model_attempts']+=int(generation)
            s['tickets'][ticket]=dict(method=method,path=path,request=request,generation=generation,
                tokens=tokens,cash=cost,state='pending',started=self.clock(),owner_pid=os.getpid())
            if cancel and s['http_attempts']>self.limits['max_http_attempts']:
                s['halted']='Safety cancellation exceeded reserved HTTP headroom'
        return ticket

    def http_result(self,ticket,*,status=None,not_sent=False,error=None):
        with self._state() as s:
            t=s['tickets'][ticket]
            # Only definite no-generation answers free a generation reservation.
            if not_sent or (status is not None and status>=400 and status not in (408,) and status<500):
                t['state']='not_sent' if not_sent else 'known_http_error'
            elif not t['generation']:t['state']='unknown' if error else 'known'
            t.update(http_status=status,error=error)

    def settle_request(self,request,outcome):
        """Idempotent settlement of the one accepted attempt; unknown keeps reserve."""
        failure=None
        with self._state() as s:
            pending=[t for t in s['tickets'].values() if t['request']==str(request) and t['generation'] and t['state']=='pending']
            if not pending:return
            usage=outcome.get('normalized_usage');cost=outcome.get('cash_usd')
            complete=outcome.get('usage_accounting_complete') and usage is not None and cost is not None
            if len(pending)!=1 or not complete:
                failure='Unknown or incomplete generation accounting; reservations retained'
            else:
                t=pending[0];actual=usage['input']+usage['output']
                if actual<0 or not math.isfinite(cost) or cost<0:failure='Invalid settlement'
                else:
                    if actual>t['tokens'] or cost>t['cash']:
                        failure='Actual billing exceeded individual conservative reservation'
                    t.update(state='settled',actual_tokens=actual,actual_cash_usd=cost)
                    s['actual_tokens']+=actual;s['actual_cash_usd']+=cost
                    pt,pc=self._pending(s)
                    if s['actual_tokens']+pt>self.limits['max_tokens'] or (self.limits['max_cash_usd'] is not None and s['actual_cash_usd']+pc>self.limits['max_cash_usd']):
                        failure='Actual billing exceeded authorization including pending reservations'
            if failure:s['halted']=s['halted'] or failure
        if failure:
            if self.callback:self.callback(dict(reason=failure))
            raise BudgetStop(failure)

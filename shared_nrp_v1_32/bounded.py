"""Read-only campaign deadline and watchdog boundary for this direct-only core."""
import contextlib
import contextvars
from datetime import datetime
import json
import math
import os
import time
from pathlib import Path
from rsi_callable_skill_v18.budget import LIMITS
from rsi_callable_skill_v18.protocol import BUDGET_PATH, RUN_ID, OUTPUT

CLEANUP_SECONDS=300
TERMINATE_SECONDS=30
WATCH_FRESH_SECONDS=5
EXPECTED_ORIGIN=1793380057.128442
_STAGE=contextvars.ContextVar('core32_stage',default='preflight')
EXPECTED_LIMITS=dict(work_seconds=16200,closeout_seconds=1800,preflight_seconds=1200,
    group_seconds=3000,model_seconds=900,max_model_attempts=800,max_http_attempts=2000,
    max_tokens=30000000,max_cash_usd=None,max_groups=4,cancel_headroom=16)


class BoundaryStop(RuntimeError):pass


def _read(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file():raise BoundaryStop('Missing regular boundary file: '+str(path))
    try:return json.loads(path.read_text())
    except (OSError,ValueError) as exc:raise BoundaryStop('Unreadable boundary file') from exc


def validate_binding(cfg):
    if LIMITS!=EXPECTED_LIMITS:raise BoundaryStop('Runner limits differ from authorized stream12 policy')
    if cfg.get('multitask_budget_path')!=str(BUDGET_PATH):raise BoundaryStop('Core must bind the fixed shared campaign budget')
    if cfg.get('multitask_run_id')!=RUN_ID:raise BoundaryStop('Core is limited to this stream12 continuation run')
    if cfg.get('direct_model_provider_allowed') is not True or cfg.get('multitask_direct_only') is not True:
        raise BoundaryStop('Core32 is direct-provider only')


class Boundary:
    def __init__(self,cfg,*,clock=time.time):
        validate_binding(cfg);self.cfg=cfg;self.clock=clock;self.shutdown_started=None;self.origin=None
    def state(self):
        state=_read(self.cfg['multitask_budget_path'])
        if state.get('schema')!='skill-stream12-budget/1' or state.get('limits')!=LIMITS:
            raise BoundaryStop('Campaign policy changed')
        origin=state.get('origin')
        if type(origin) not in (int,float) or not math.isfinite(origin) or origin>self.clock()+1:
            raise BoundaryStop('Real-preflight campaign clock has not been started')
        if origin!=EXPECTED_ORIGIN or state.get('preflight_finished') is not True:
            raise BoundaryStop('Continuation must preserve original clock and completed preflight')
        if self.origin is not None and origin!=self.origin:raise BoundaryStop('Durable campaign origin changed')
        self.origin=origin
        return state
    def remaining(self,stage=None):
        stage=stage or _STAGE.get()
        try:s=self.state()
        except BoundaryStop:
            if stage!='closeout' or self.origin is None:raise
            # A failed budget-file read stops work, but cannot strand owned
            # containers: cleanup keeps the previously verified earlier clock.
            s={'origin':self.origin}
        end=s['origin']+LIMITS['work_seconds']
        if stage=='closeout':
            end+=LIMITS['closeout_seconds']
            if self.shutdown_started is not None:end=min(end,self.shutdown_started+LIMITS['closeout_seconds'])
        elif not s['preflight_finished']:end=min(end,s['origin']+LIMITS['preflight_seconds'])
        return max(0.,end-self.clock())
    def current_stage(self):return _STAGE.get()
    def timeout(self,seconds,stage=None):
        left=self.remaining(stage)
        if left<=0:raise BoundaryStop('Campaign '+str(stage or _STAGE.get())+' deadline')
        return max(.001,min(float(seconds),left))
    @contextlib.contextmanager
    def stage(self,value):
        token=_STAGE.set(value)
        try:yield
        finally:_STAGE.reset(token)
    def watch(self):
        for name in ('WATCH_READY.json','WATCH_HEARTBEAT.json'):
            row=_read(OUTPUT/name)
            if (row.get('schema'),row.get('session_id'),row.get('run_id'),row.get('budget_path'))!=('skill-multitask-watch/1',self.cfg['session_id'],RUN_ID,str(BUDGET_PATH)):
                raise BoundaryStop('Watch identity or campaign binding changed')
            pid=row.get('pid')
            if type(pid) is not int or pid<1:raise BoundaryStop('Watch PID invalid')
            try:os.kill(pid,0)
            except OSError as exc:raise BoundaryStop('Independent watch is not alive') from exc
            if self.cfg.get('multitask_activation_path') and row.get('coordinator_config')!=self.cfg['multitask_activation_path']:
                raise BoundaryStop('Watch activation binding changed')
            if name=='WATCH_HEARTBEAT.json':
                try:age=self.clock()-datetime.fromisoformat(row['utc']).timestamp()
                except (ValueError,KeyError,TypeError) as exc:raise BoundaryStop('Watch heartbeat timestamp invalid') from exc
                if not -1<=age<=WATCH_FRESH_SECONDS:raise BoundaryStop('Watch heartbeat is stale')
                if row.get('request_stop') or row.get('stage') in ('unreadable','closed','closeout_deadline'):
                    raise BoundaryStop('Independent watch requests stop')
        return True
    def stop_ipc(self):
        path=Path(self.cfg['runtime'])/'BOUNDED_STOP_REQUEST.json'
        if not path.exists():return None
        row=_read(path)
        if (row.get('schema'),row.get('session_id'),row.get('run_id'))==('skill-multitask-watch-stop/1',self.cfg['session_id'],RUN_ID):
            return row.get('reason') or 'independent_watch_stop'
        return None
    def guard(self,stage=None,*,watch=True):
        stage=stage or _STAGE.get()
        if stage!='closeout':
            if self.state().get('halted'):raise BoundaryStop('Campaign accounting/enforcement halted')
            reason=self.stop_ipc()
            if reason:raise BoundaryStop(reason)
            if watch:self.watch()
        self.timeout(1,stage)
    def begin_closeout(self):
        from .common import claim
        path=Path(self.cfg['runtime'])/'BOUNDED_CLOSEOUT.json'
        record=dict(schema='core32-bounded-closeout/1',session_id=self.cfg['session_id'],run_id=RUN_ID,started=self.clock())
        try:claim(path,record)
        except FileExistsError:record=_read(path)
        if (record.get('schema'),record.get('session_id'),record.get('run_id'))!=('core32-bounded-closeout/1',self.cfg['session_id'],RUN_ID):
            raise BoundaryStop('Closeout origin identity changed')
        started=record.get('started')
        if type(started) not in (int,float) or not math.isfinite(started) or started>self.clock()+1:
            raise BoundaryStop('Closeout origin invalid')
        self.shutdown_started=started
        return started
    def child_grace(self,maximum=1200):
        return max(0.,min(maximum,self.remaining('closeout')-CLEANUP_SECONDS-TERMINATE_SECONDS))
    def child_monotonic_deadline(self):
        return time.monotonic()+self.child_grace()
    def sleep(self,seconds):
        left=max(0.,float(seconds))
        while left:
            self.guard();step=min(.1,left,self.remaining());time.sleep(step);left-=step

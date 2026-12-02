"""Process-local lifecycle for the shared provider's existing Flight API."""
import threading
import time
from pathlib import Path
from model_providers_v2 import responses
from rsiagent_return_v3.records import claim,event,utc
from shared_nrp_v1_23.shutdown import StopRequested
from model_providers_v2.http import NotSent


class AuditClient:
    def __init__(self,base,root,budget=None):
        self.base,self.root,self.budget=base,Path(root),budget
        self.lock=threading.Lock();self.calls=0
    def call(self,method,path,body=None,*,timeout,stream=False):
        ticket=None
        if self.budget is not None and hasattr(self.budget,'reserve_http'):
            # Cancellation always remains possible; all other reconciliation
            # uses the fixed closeout deadline rather than resetting a timer.
            stage='closeout' if method=='GET' or path.endswith('/cancel') else 'model'
            if path.endswith('/cancel'):
                timeout=max(.001,min(timeout,self.budget.remaining('closeout')))
            else:timeout=self.budget.timeout(timeout,stage)
            ticket=self.budget.reserve_http(method,path,request=str(self.root))
        elif self.budget is not None and method=='POST':
            if path.endswith('/cancel'):self.budget.admit_reconciliation(path)
            elif path in ('/responses','/responses/compact','/responses/input_tokens'):self.budget.admit(path)
        with self.lock:
            self.calls+=1;number=self.calls
            claim(self.root/'http_attempts'/f'{number:05d}.START.json',dict(method=method,path=path,timeout=timeout,utc=utc(),monotonic=time.monotonic()))
        try:
            if hasattr(self.base,'call_with_deadline') and (self.budget is not None or getattr(self,'operation_deadline',None) is not None):
                # Stream lifetime follows the original position deadline, not
                # time since response.created. Non-stream operations also keep
                # their own bounded count/compact/cancel timeout.
                stage='closeout' if method=='GET' or path.endswith('/cancel') else 'model'
                left=self.budget.remaining(stage) if self.budget is not None else timeout
                if not stream:left=min(left,timeout)
                deadline=time.monotonic()+max(.001,left)
                override=getattr(self,'operation_deadline',None)
                if override is not None:deadline=min(deadline,override)
                reply=self.base.call_with_deadline(method,path,body,timeout=timeout,stream=stream,absolute_deadline=deadline)
            else:reply=self.base.call(method,path,body,timeout=timeout,stream=stream)
        except Exception as exc:
            if ticket:self.budget.http_result(ticket,not_sent=isinstance(exc,NotSent),error=type(exc).__name__)
            claim(self.root/'http_attempts'/f'{number:05d}.END.json',dict(error=type(exc).__name__,utc=utc(),monotonic=time.monotonic()))
            raise
        if ticket:self.budget.http_result(ticket,status=reply.status)
        claim(self.root/'http_attempts'/f'{number:05d}.END.json',dict(status=reply.status,utc=utc(),monotonic=time.monotonic()))
        return reply


class Flights:
    def __init__(self,output):
        self.output=Path(output);self.halted=threading.Event();self.cv=threading.Condition()
        self.active={};self.cancel_threads={};self.interrupted_without_id=set();self.worker=None
    def guard(self):
        if self.halted.is_set():raise StopRequested('Child transport is cooperatively draining')
    def enter(self,request_id,*,position=None,deadline=None,clock=time.time):
        with self.cv:
            self.guard()
            expired=threading.Event()
            flight=responses.Flight(lambda:self.halted.is_set() or expired.is_set() or (deadline is not None and clock()>=deadline))
            self.active[request_id]=dict(flight=flight,phase='running',position=position,deadline=deadline,clock=clock,expired=expired)
            return flight
    def expire_positions(self):
        """Expire only original task windows; never stop a healthy sibling."""
        with self.cv:
            for request_id,item in list(self.active.items()):
                if item['phase']!='running' or item['deadline'] is None or item['clock']()<item['deadline']:continue
                item['expired'].set();flight=item['flight']
                if flight.response_id and request_id not in self.cancel_threads:
                    def cancel(rid=request_id,flight=flight):
                        try:flight.cancel(timeout=responses.STOP_CANCEL_SECONDS)
                        finally:flight.interrupt()
                    worker=threading.Thread(target=cancel,daemon=True,name='skill-position-cancel-'+request_id[:8])
                    self.cancel_threads[request_id]=worker;worker.start()
                else:flight.interrupt()

    def returned(self,request_id):
        with self.cv:
            if request_id in self.active:self.active[request_id]['phase']='settling'
            worker=self.cancel_threads.get(request_id)
        # An already-started cancel records its HTTP receipt before the main
        # OUTCOME snapshot. A later worker observes settling and sends nothing.
        if worker and worker is not threading.current_thread():worker.join()
    def land(self,request_id):
        with self.cv:
            self.active.pop(request_id,None);self.cv.notify_all()
    def request(self,request=None,*,budget=2400):
        self.halted.set()
        with self.cv:
            if self.worker is not None:return
            reason=(request or {}).get('reason','requested') if isinstance(request,dict) else str(request or 'requested')
            self.worker=threading.Thread(target=self.drain,args=(reason,budget),daemon=True,name='skill-flight-drain')
            self.worker.start()
    def drain(self,reason='adapter exit',budget=2400):
        self.halted.set();started=time.monotonic()
        while True:
            with self.cv:
                active=dict(self.active)
                left=budget-(time.monotonic()-started)
                if not active or left<=0:break
                for request_id,item in active.items():
                    flight=item['flight']
                    if item['phase']!='running':continue
                    if not flight.response_id:
                        if flight.stream is not None and request_id not in self.interrupted_without_id:
                            self.interrupted_without_id.add(request_id)
                            # No recoverable ID: wake the local read, retain an
                            # unknown receipt. This is not a remote cancel.
                            flight.interrupt()
                        continue
                    if request_id in self.cancel_threads:continue
                    def cancel(rid=request_id,flight=flight,left=left):
                        with self.cv:
                            current=self.active.get(rid)
                            if current is None or current['phase']!='running':return
                        try:flight.cancel(timeout=max(.1,min(responses.STOP_CANCEL_SECONDS,left)))
                        finally:flight.interrupt()
                    worker=threading.Thread(target=cancel,daemon=True,name='skill-cancel-'+request_id[:8])
                    self.cancel_threads[request_id]=worker;worker.start()
                self.cv.wait(min(.1,max(0,left)))
        with self.cv:
            pending=[dict(request_id=rid,response_id=item['flight'].response_id,phase=item['phase'],
                cancel_sent=item['flight'].cancel_sent) for rid,item in self.active.items()]
        result=dict(reason=reason,seconds=time.monotonic()-started,budget=budget,unsettled=pending,
            drained=not pending,cancel_workers_scheduled=sorted(self.cancel_threads),
            streams_interrupted_without_id=sorted(self.interrupted_without_id))
        event(self.output/'DRAINS.jsonl','drain',**result)
        return result

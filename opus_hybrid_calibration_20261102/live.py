"""One source plus one N/L receiver. No retries, end-only notes or added positions."""
from concurrent.futures import ThreadPoolExecutor
import dataclasses
import hashlib
import json
from pathlib import Path
import threading
import time

from . import protocol as p
from .runtime import preserve_rootfs
from .runner import status,own_unsettled,read
from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_transfer_live_20261102.mechanism import Board,Delivery,CURRENT,WRITER_SYSTEM,public_source,validate_note
from rsiagent_return_v3.records import claim,event,sha,tree,utc
from rsi_share_v33 import lanes,tb2
from rsi_share_v33.client import ROUTE
from model_providers_v2 import responses
from core.actor import build_system
from core.loop import run_with_resume
from core.trace import ArtifactSink


class LiveDelivery(Delivery):
    def inject(self,user):
        # Same-task mechanism qualification is disclosed; no false cross-task claim.
        self.requests+=1
        notes=[n for n in self.board.snapshot() if n['id'] not in self.sent] if self.row['arm']=='L' else []
        if notes:
            user+='\n\nSOURCE EXPERIENCE (public observations from a concurrent independent attempt of this same task; verify before use):\n'+'\n\n'.join(n['text'] for n in notes)
            self.sent.update(n['id'] for n in notes)
        event(self.root/'DELIVERY.jsonl','actor_request',arm=self.row['arm'],ordinal=self.requests,
            note_ids=[n['id'] for n in notes],note_hashes=[n['sha256'] for n in notes],
            source_ended=self.board.source_ended,sent_at=time.time(),
            public_user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user


class LiveSink(ArtifactSink):
    def __init__(self,root,delivery,controller,source):
        super().__init__(str(root));self.delivery=delivery;self.controller=controller;self.source=source;self.observed=0
    def save_program(self,n,lang,code):
        super().save_program(n,lang,code)
        if lang!='verifier-report':
            self.delivery.program(n,code,lang)
            # Observable decision markers only; semantic adoption requires public review.
            markers=[s for s in ('log_format','limit_req_zone','limit_req ','error_page','benchmark-site.conf') if s in code]
            event(self.delivery.root/'DECISIONS.jsonl','public_program',number=n,epoch=time.time(),markers=markers,
                note_ids_available=sorted(self.delivery.sent),code_sha256=hashlib.sha256(code.encode()).hexdigest())
    def save_trace(self,n,trace):
        super().save_trace(n,trace)
        if self.source:
            self.observed+=1
            if self.observed in p.NOTE_CHECKPOINTS:self.controller.submit_note(self.observed)


class LiveController:
    def __init__(self,runtime):
        self.runtime=runtime;self.board=Board(p.ROOT);self.source_started=threading.Event()
        self.source_started_epoch=None;self.writer=ThreadPoolExecutor(max_workers=1);self.notes=[]
        self.vms={};self.outcomes={};self.lock=threading.RLock()
    def submit_note(self,checkpoint):
        text,manifest=public_source(p.ROOT/'positions/source')
        evidence=dict(checkpoint=checkpoint,captured_at=time.time(),text=text,public_files=manifest,
            source_instruction=p.public_task(p.TASKS[1])['instruction'],prior_notes='\n\n'.join(n['text'] for n in self.board.snapshot()))
        root=p.ROOT/'writer'/str(checkpoint);claim(root/'PUBLIC_INPUT.json',evidence)
        self.notes.append(self.writer.submit(self.write_note,evidence,root))
    def write_note(self,evidence,root):
        try:
            self.runtime.guard()
            token=ROUTE.set(dict(lane='writer',phase='source_distillation',position='source',framework_role='writer'))
            try:
                result=self.runtime.luna.generate(system=WRITER_SYSTEM,
                    items=[responses.message('user',json.dumps(evidence,ensure_ascii=False))],operation='source_distillation')
            finally:ROUTE.reset(token)
            claim(root/'USAGE.json',result.receipt)
            claim(root/'PUBLIC_RESPONSE.json',dict(text=result.text,request_id=result.request_id))
            note=json.loads(result.text)['note'];validate_note(note,p.MAX_NOTE_CHARS)
            with self.board.lock:
                if self.board.source_ended:
                    claim(root/'LATE_NOTE.json',dict(utc=utc(),source_ended_at=self.board.source_ended_at,never_published=True))
                    return
                validate_note('\n\n'.join(n['text'] for n in self.board.notes)+('\n\n' if self.board.notes else '')+note,p.MAX_TOTAL_NOTE_CHARS)
                self.board.append(note,dict(checkpoint=evidence['checkpoint'],input_sha256=sha(root/'PUBLIC_INPUT.json'),request_id=result.request_id))
        except (ValueError,KeyError,TypeError) as exc:
            claim(root/'NOTE_REJECTED.json',dict(utc=utc(),error=type(exc).__name__,detail=str(exc)[:800],retry=False))
        except BaseException as exc:
            self.runtime.stop.set()
            claim(root/'TECHNICAL_FAILURE.json',dict(utc=utc(),error=type(exc).__name__,detail=str(exc)[:800],retry=False))
            raise
    def actor(self,row):
        root=p.ROOT/'positions'/row['id'];vm=None;sessions={};history=[]
        delivery=LiveDelivery(row,root,self.board);token=CURRENT.set(delivery)
        started=time.time();outcome=None
        claim(root/'START.json',dict(utc=utc(),epoch=started,position=row,source_start=self.source_started_epoch,
            source_lead_seconds=p.SOURCE_LEAD_SECONDS))
        factory=self.runtime.factory(row['id'],task=row['task']);lane=self.runtime.backend(row['id'])
        try:
            vm=factory.create(p.IMAGE_IDS[row['task']],role='source' if row['arm']=='source' else 'target')
            self.vms[row['id']]=vm
            if row['arm']=='source':
                self.source_started_epoch=time.time();self.source_started.set()
                claim(p.ROOT/'SOURCE_START.json',dict(utc=utc(),epoch=self.source_started_epoch))
            cfg=configure_actor();sink=LiveSink(root/'actor',delivery,self,row['arm']=='source')
            with lanes.scope(lane,'source' if row['arm']=='source' else 'assessment',row['id'],2026110201):
                result,history=run_with_resume(p.public_task(row['task'])['instruction'],vm,cfg,sink,
                    opening_extra='',verifier_sessions=sessions,ask_user=lambda q:'Use the public task requirements; no extra hints.')
            sink.save_transcript(build_system(cfg),history);sink.save_result(dataclasses.asdict(result))
            outcome=dict(state='actor_ended',actor_status=result.status)
        except BaseException as exc:
            outcome=dict(state='interrupted',error=type(exc).__name__,detail=str(exc)[:1600]);self.runtime.stop.set()
            claim(root/'INTERRUPTION.json',dict(utc=utc(),**outcome))
        finally:
            for session in sessions.values():session.close_executor()
            if row['arm']=='source':self.board.finish()
            delivery.lock()
            if vm is not None:preserve_rootfs(vm,root/'candidate','BEFORE_GRADING')
            claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),epoch=time.time(),position=row,outcome=outcome,
                public_artifacts=tree(root/'actor'),active_seconds=time.time()-started,
                delivery_lock_sha256=sha(root/'PUBLIC_DELIVERY_LOCK.json'),official_score_read=False))
            CURRENT.reset(token)
            self.outcomes[row['id']]=outcome
        if own_unsettled(self.runtime):raise RuntimeError('Own unresolved request; no replay')
        if outcome['state']=='interrupted':raise RuntimeError('Live position interrupted; no replacement')


def run_live(runtime):
    if read(p.ROOT/'GATE.json').get('passed') is not True:raise RuntimeError('Checker gate has not passed')
    controller=LiveController(runtime)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            source=pool.submit(controller.actor,p.LIVE[0])
            while not controller.source_started.wait(.2):runtime.guard()
            while time.time()<controller.source_started_epoch+p.SOURCE_LEAD_SECONDS:
                runtime.guard();time.sleep(.2)
            receivers=[pool.submit(controller.actor,row) for row in p.LIVE[1:]]
            source.result()
            for future in receivers:future.result()
        for future in controller.notes:future.result()
        status('awaiting_live_public_review',outcomes=controller.outcomes)
        while not (p.ROOT/'LIVE_PUBLIC_REVIEW.json').exists():runtime.guard();time.sleep(1)
        review=read(p.ROOT/'LIVE_PUBLIC_REVIEW.json')
        if review.get('scores_read') is not False:raise RuntimeError('Public mechanism review must precede scores')
        for row in p.LIVE[1:]:
            runtime.guard();root=p.ROOT/'positions'/row['id']
            score=tb2.grade(controller.vms[row['id']],root/'grading',root/'PUBLIC_LOCK.json',p.public_task(row['task']))
            claim(root/'RESULT.json',dict(utc=utc(),position=row,score=score,public_review_sha256=sha(p.ROOT/'LIVE_PUBLIC_REVIEW.json')))
    finally:
        controller.writer.shutdown(wait=True,cancel_futures=False)

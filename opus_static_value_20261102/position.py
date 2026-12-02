"""Actual unchanged RSIAgent loop behind the new completion/drain barrier.

Task selection and authorization remain a separate prerequisite. This module
has no CLI and does not start a model, container or run on import.
"""
import dataclasses
import hashlib
import time
from pathlib import Path

from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_transfer_live_20261102.mechanism import CURRENT
from rsiagent_return_v3.records import claim, event, tree, utc
from rsi_share_v33 import lanes
from core.actor import build_system
from core.loop import run_with_resume
from core.trace import ArtifactSink


class FixedDelivery:
    def __init__(self,row,root,material):
        self.row,self.root,self.material=row,Path(root),dict(material) if material else None
        if row['arm']=='M' and (not self.material or not self.material.get('text','').strip()):
            raise ValueError('Memory receiver requires a nonempty frozen source package')
        self.requests=0;self.sent=False;self.visible=[]
    def inject(self,user):
        self.requests+=1
        if self.row['arm']=='M' and self.material and not self.sent:
            if self.material['frozen_at']>time.time():raise RuntimeError('Memory cannot come from the future')
            if hashlib.sha256(self.material['text'].encode()).hexdigest()!=self.material['sha256']:
                raise RuntimeError('Frozen experience changed')
            user+='\n\nSOURCE EXPERIENCE (observed on other source tasks; verify applicability):\n'+self.material['text']
            self.visible=[self.material['sha256']];self.sent=True
        event(self.root/'DELIVERY.jsonl','request_input',ordinal=self.requests,arm=self.row['arm'],
            epoch=time.time(),visible_note_hashes=self.visible,first_injection=self.sent and self.requests==1,
            user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user
    def program(self,number,code,lang):
        event(self.root/'DECISIONS.jsonl','program',epoch=time.time(),number=number,
            available_from_prior_request=list(self.visible),code_sha256=hashlib.sha256(code.encode()).hexdigest())


class Sink(ArtifactSink):
    def __init__(self,path,delivery):super().__init__(str(path));self.delivery=delivery
    def save_program(self,n,lang,code):
        super().save_program(n,lang,code)
        if lang!='verifier-report':self.delivery.program(n,code,lang)


class Positions:
    def __init__(self,runtime,tasks,images,*,material=None,archive=preserve_rootfs):
        self.runtime,self.tasks,self.images=runtime,tasks,images
        self.material,self.archive=material,archive;self.vms={}
    def __call__(self,row):
        root=self.runtime.root/'positions'/row['id'];started=time.time()
        claim(root/'START.json',dict(utc=utc(),epoch=started,row=row))
        delivery=FixedDelivery(row,root,self.material);token=CURRENT.set(delivery)
        sessions={};vm=None;outcome=None
        try:
            factory=self.runtime.factory(row['id'])
            vm=factory.create(self.images[row['task']],role='source' if row['arm']=='source' else 'target')
            self.vms[row['id']]=vm
            config=configure_actor(self.tasks[row['task']]['actor_seconds']);sink=Sink(root/'actor',delivery)
            lane=self.runtime.backend(row['id'])
            with lanes.scope(lane,'source' if row['arm']=='source' else 'assessment',row['id'],row['seed_label']):
                result,history=run_with_resume(self.tasks[row['task']]['instruction'],vm,config,sink,
                    opening_extra='',verifier_sessions=sessions,ask_user=lambda q:'Use the public task requirements.')
            sink.save_transcript(build_system(config),history);sink.save_result(dataclasses.asdict(result))
            outcome=dict(state='actor_ended',actor_status=result.status)
            return outcome
        except BaseException as exc:
            outcome=dict(state='interrupted',error=type(exc).__name__,detail=str(exc));raise
        finally:
            try:
                for session in sessions.values():session.close_executor()
                if vm is not None:self.archive(vm,root/'candidate','BEFORE_GRADING')
                public={k:v for k,v in tree(root/'actor').items()
                    if Path(k).name in ('program.sh','program.py','program.md','trace.txt','trace_meta.json')}
                claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),outcome=outcome,public_artifacts=public,
                    active_seconds=time.time()-started,scores_read=False))
            finally:CURRENT.reset(token)

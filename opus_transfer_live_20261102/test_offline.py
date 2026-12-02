import dataclasses
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from model_providers_v2.profile import load_profile
from rsi_share_v33.client import Result
from rsi_share_v33 import lanes
from rsiagent_return_v3.records import claim, sha
from . import protocol as p
from .mechanism import Board, Delivery, CURRENT, public_source, review_material, validate_note
from . import runner as r
from claude_platform_v1.accounting import Ledger, BudgetError


class FakeClient:
    profile=load_profile(p.PROFILE)
    cfg=dict(max_output_tokens=128000)
    def __init__(self,*args,**kwargs): self.calls=[]; self.lock=threading.Lock()
    def body(self,system,items,tools=None,cache_key=None): return dict(input=items)
    def generate(self,**kw):
        with self.lock:
            self.calls.append(kw)
            n=len(self.calls)
        rid=uuid.uuid4().hex
        if kw.get('operation')=='source_distillation':
            output=[dict(type='message',role='assistant',content=[dict(type='output_text',
                    text=json.dumps({'note':f'Observed synthetic command {n}; verify conditions before reuse.'}))])]
        else:
            output=[dict(type='function_call',call_id='c'+rid,name='program',
                         arguments=json.dumps(dict(lang='bash',code='printf observed')),status='completed')]
        return Result(rid,dict(request_id=rid,operation=kw.get('operation','generation'),
            usage=dict(input_tokens=20,output_tokens=5),cost=dict(amount=.001)),
            dict(id='resp_'+rid,model='gpt-6-luna',status='completed',output=output))


class Offline(unittest.TestCase):
    def test_fixed_scope_and_public_tasks(self):
        rows=p.positions()
        self.assertEqual(len(rows),13)
        self.assertEqual(len({x['id'] for x in rows}),13)
        for arm in p.ARMS: self.assertEqual(sum(x['arm']==arm for x in rows),3)
        for name in p.TASK_DIRS: self.assertEqual(p.task(name)['metadata']['environment']['memory'],'2G')
        self.assertEqual(p.plan()['limits']['max_requests'],2000)
        self.assertFalse(p.plan()['provider_seeds_sent'])

    def test_note_limits_and_append_only(self):
        with tempfile.TemporaryDirectory() as d:
            b=Board(d)
            with self.assertRaises(ValueError):b.append('x'*601,{})
            with self.assertRaises(ValueError):b.append('read /tests/hidden.py',{})
            b.append('Observed configuration syntax check.',{})
            b.finish()
            with self.assertRaises(ValueError):b.append('late',{})
            self.assertEqual(len(b.snapshot()),1)
            with self.assertRaises(ValueError):validate_note('x'*2001)

    def test_actual_native_chain_preserves_injected_text_without_framework_history_drift(self):
        with tempfile.TemporaryDirectory() as d:
            b=Board(Path(d)/'board')
            row=next(x for x in p.positions() if x['arm']=='L')
            delivery=Delivery(row,Path(d)/'position',b)
            client=FakeClient()
            backend=r.InjectBackend(Path(d)/'backend',client=client,run_id='offline',**p.LIMITS,
                                    max_seconds=60,lane=row['id'])
            lane=lanes.Lane(row['id'],backend.chat)
            history=[]
            token=CURRENT.set(delivery)
            try:
                with lanes.scope(lane,'assessment',row['id'],1):
                    b.append('Distinctive source observation alpha.',{})
                    answer=lane(model='rsi/target',system='SYSTEM',user='public task',history=history)
                    history += [dict(role='user',content='public task'),dict(role='assistant',content=answer)]
                    b.append('Distinctive later observation beta.',{})
                    lane(model='rsi/target',system='SYSTEM',user='observed result',history=history)
            finally: CURRENT.reset(token)
            self.assertIn('observation alpha',json.dumps(client.calls[0]['items']))
            self.assertIn('observation alpha',json.dumps(client.calls[1]['items']))
            self.assertIn('observation beta',json.dumps(client.calls[1]['items']))
            self.assertEqual(delivery.sent,{'n1','n2'})
            self.assertFalse(backend.fatal.is_set())

    def test_arms_and_late_delivery(self):
        with tempfile.TemporaryDirectory() as d:
            b=Board(Path(d)/'board');b.append('same final content',{});b.finish()
            for arm in p.ARMS:
                row=next(x for x in p.positions() if x['arm']==arm)
                obj=Delivery(row,Path(d)/arm,b,'same final content' if arm in ('A','H') else '')
                first=obj.inject('task');second=obj.inject('next')
                self.assertEqual('same final content' in first,arm!='N')
                self.assertNotIn('same final content',second)
                obj.program(1,'echo observed','bash');obj.lock()
            self.assertEqual(b.snapshot()[0]['text'],'same final content')

    def test_public_allowlist_and_review_binding(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'positions/source-1';f=src/'actor/iter_01/program.sh'
            f.parent.mkdir(parents=True);f.write_text('echo public')
            (f.parent/'trace.txt').write_text('public')
            (f.parent/'turn.txt').write_text('DO NOT READ')
            (src/'actor/transcript.json').write_text('DO NOT READ')
            public,manifest=public_source(src)
            self.assertNotIn('DO NOT READ',public)
            self.assertEqual(len(manifest),2)
            claim(src/'PUBLIC_LOCK.json',dict(public=True))
            data=dict(text='Observed echo public.',reviewer='primary_codex_agent',source_scores_read=False,
                source_public_lock_sha256=sha(src/'PUBLIC_LOCK.json'),
                evidence=[dict(path='actor/iter_01/program.sh',sha256=sha(f))])
            claim(root/'REVIEWED_NOTES.json',data)
            self.assertEqual(review_material(root),data)
            f.write_text('changed')
            with self.assertRaises(ValueError):review_material(root)

    def test_admission_stop_and_clock(self):
        with tempfile.TemporaryDirectory() as d:
            c=r.Controller(d);c.guard();c.deadline=time.time()+899
            with self.assertRaises(RuntimeError):c.guard()
            c.deadline=time.time()+10000;c.stop.set()
            with self.assertRaises(RuntimeError):c.guard()

    def test_six_api_ceiling_keeps_old_unknown_and_cost_reservations(self):
        budget=load_profile(p.PROFILE).raw['budget']
        self.assertEqual((budget['max_inflight'],budget['max_inflight_per_line']),(6,6))
        with tempfile.TemporaryDirectory() as d:
            ledger=Ledger(Path(d)/'budget.sqlite',budget)
            ledger.register('old','opus',3,2000,30000000,60,'offline')
            old=ledger.reserve('old','generation',.306,1178000)
            ledger.finish(old,'unknown',{})
            ledger.register('new','opus',3,2000,30000000,60,'offline')
            calls=[ledger.reserve('new','generation',.306,1178000) for _ in range(5)]
            with self.assertRaises(BudgetError):ledger.reserve('new','generation',.306,1178000)
            ledger.finish(calls[0],'known',{},usd=.001,tokens=100)
            ledger.reserve('new','generation',.306,1178000)
            with self.assertRaises(BudgetError):ledger.reserve('new','generation',.306,1178000)

    def test_complete_thirteen_position_fake_campaign_and_pregrade_locks(self):
        @dataclasses.dataclass
        class Finished:
            status:str='done'
        class VM:
            def close(self):pass
        class Factory:
            def __init__(self,*args,**kwargs):pass
            def create(self,*args,**kwargs):return VM()
            def close(self):pass
        def loop(instruction,vm,cfg,sink,**kw):
            history=[]
            for i in range(1,4):
                user=instruction if i==1 else 'observed tool result'
                answer=lanes.Router()(model='rsi/target',system='SYSTEM',user=user,history=history)
                history += [dict(role='user',content=user),dict(role='assistant',content=answer)]
                sink.save_program(i,'bash','printf observed')
                sink.save_trace(i,SimpleNamespace(stdout='observed',exit_code=0,secs=.01,timed_out=False))
                time.sleep(.01)
            return Finished(),history
        scored=[]
        def grade(vm,root,lock,task):
            self.assertTrue(Path(lock).exists())
            self.assertTrue((Path(lock).parent/'PUBLIC_DELIVERY_LOCK.json').exists())
            scored.append(str(root))
            return dict(rewards=dict(reward=1))
        with tempfile.TemporaryDirectory() as d:
            c=r.Controller(d);c.resources=object()
            def reviewer():
                while not (Path(d)/'REVIEW_READY.json').exists():
                    if c.stop.is_set():return
                    time.sleep(.01)
                src=Path(d)/'positions/source-1';file=src/'actor/iter_01/program.sh'
                claim(Path(d)/'REVIEWED_NOTES.json',dict(text='Synthetic reviewed observation.',
                    reviewer='primary_codex_agent',source_scores_read=False,
                    source_public_lock_sha256=sha(src/'PUBLIC_LOCK.json'),
                    evidence=[dict(path='actor/iter_01/program.sh',sha256=sha(file))]))
            thread=threading.Thread(target=reviewer,daemon=True);thread.start()
            with patch.object(r,'Client',FakeClient),patch.object(r,'TransferFactory',Factory),\
                 patch.object(r,'run_with_resume',loop),patch.object(r.tb2,'grade',grade):
                r.run_campaign(c)
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(c.states),13);self.assertEqual(len(scored),12)
            self.assertEqual(sum(x['state']=='source_ended' for x in c.states.values()),1)
            self.assertTrue((Path(d)/'PUBLIC_LOCK.json').exists())
            self.assertEqual(len(c.board.snapshot()),3)
            self.assertEqual(len(c.client.calls),42)
            self.assertEqual(list(Path(d).glob('writer/*/NOTE_REJECTED.json')),[])


if __name__=='__main__':unittest.main()

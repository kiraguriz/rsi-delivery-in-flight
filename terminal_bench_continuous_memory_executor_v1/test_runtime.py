"""Offline runtime contracts using real memory store and fake transport/Harbor I/O.

No model construction, network, task, image, hidden verifier, or score is used.
AST extraction tests the adapter's methods without importing the heavy harness.
"""
import ast
import asyncio
import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch
from enum import Enum

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
pkg=HERE.name
rt=importlib.import_module(pkg+'.runtime')
mem=importlib.import_module(pkg+'.memory')
sel=importlib.import_module(pkg+'.selection')
common=importlib.import_module(pkg+'.common')
TransportStopped=importlib.import_module(pkg+'.transport').TransportStopped


class Estimator:
    tokenizer=SimpleNamespace(encode=lambda text,**kw:SimpleNamespace(ids=list(text.encode())))
    def count(self,messages):return len(json.dumps(messages,ensure_ascii=False).encode())+32


class FakeTransport:
    def __init__(self,replies=None,mode=None):
        self.estimator=Estimator()
        self.budget=SimpleNamespace(deadline=time.monotonic()+3600,poisoned=None,records={})
        self.calls=[];self.replies=list(replies or []);self.mode=mode
        self.before_prepare=None;self.entered=asyncio.Event();self.release=asyncio.Event()

    async def complete(self,messages=None,*,role,request_key,prepare=None,
                       on_attempt=None,on_result=None,**kwargs):
        if self.budget.poisoned:
            raise TransportStopped('synthetic shared admission stopped',not_sent=True)
        if self.before_prepare:
            fn,self.before_prepare=self.before_prepare,None
            fn()
        if self.budget.poisoned:
            raise TransportStopped('synthetic queued admission stopped',not_sent=True)
        if self.mode=='cancel_before':
            if prepare:prepare()
            self.entered.set();await self.release.wait()
        messages=prepare() if prepare else copy.deepcopy(messages)
        body={'model':'minimax-m2','messages':copy.deepcopy(messages),'max_tokens':8192}
        self.calls.append(dict(role=role,request_key=request_key,body=body))
        self.budget.records[request_key]={'phase':'submitted','role':role}
        rid='fake-'+str(len(self.calls))
        if on_attempt:on_attempt(request_key,common.digest(body),rid,body)
        if self.mode=='cancel_after':
            self.entered.set();await self.release.wait()
        if self.mode=='unknown':
            self.budget.poisoned='fake_remote_unknown'
            self.budget.records[request_key]['phase']='unknown'
            if on_result:on_result(request_key,{'outcome':'unknown'})
            raise TransportStopped('fake unknown',outcome_unknown=True)
        reply=self.replies.pop(0) if self.replies else {'operations':[],'checks':[]}
        outcome='known_stop'
        if isinstance(reply,tuple):outcome,reply=reply
        content=reply if isinstance(reply,str) else json.dumps(reply)
        receipt={'request_id':rid,'outcome':outcome,'response':{
            'model':'MiniMaxAI/MiniMax-M2.7','id':rid,
            'choices':[{'finish_reason':'length' if outcome=='known_length' else 'stop',
                        'message':{'role':'assistant','content':content,'reasoning_content':'own-private-state'}}],
            'usage':{'prompt_tokens':50,'completion_tokens':10,'total_tokens':60}}}
        self.budget.records[request_key]['phase']='known_length' if outcome=='known_length' else 'known'
        if on_result:on_result(request_key,receipt)
        return receipt

    def snapshot(self):
        return {'calls':len(self.calls),'role_calls':{r:sum(c['role']==r for c in self.calls)
                 for r in ['actor','reflection','verification','evaluation']},
                'poisoned':self.budget.poisoned,'actual_lower':0,'commitment_upper':len(self.calls)*23552}


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='cm-runtime-offline-')
        self.addCleanup(self.tmp.cleanup)
        self.manifest={'task_manifest':sel.build_manifest(),'memory_payload_tokens_max':2048}
        self.transport=FakeTransport()
        self.ctx=rt.Context(Path(self.tmp.name)/'run',self.manifest,self.transport,synthetic=True)
        rt.CURRENT=self.ctx

    def key(self,arm='A-live',index=0):
        run=next(r for r in self.manifest['task_manifest']['runs'] if r['replicate']==1 and r['arm']==arm)
        return run['practice_position_ids'][index]

    def rows(self):
        return [json.loads(x) for x in self.ctx.events.path.read_text().splitlines()]

    def publish(self,arm='A-live',index=0,suffix='base'):
        key=self.key(arm,index);rid=self.ctx.positions[key]['run_id'];m=self.ctx.memories[rid]
        eid=self.ctx.public_event(key,'observation','public output '+suffix)
        op=dict(op='add',claim_key='portable-'+suffix,claim='conditional public fact '+suffix,
                procedure='check the local environment '+suffix,check='inspect public output',
                scope={'benchmark':'terminal-bench-2','platform':'linux'},
                evidence_refs=[eid],evidence_quotes={eid:'public output'},
                semantic_verified=True,tags=['public'],dependencies=[])
        m.commit(dict(source_id=key,idempotency_key='publish-'+suffix,operations=[op]),m.version)
        return m

    async def test_own_actual_context_empty_reflection_closes_source(self):
        key=self.key();await self.ctx.actor_call(key,[{'role':'user','content':'original-public'}],
                                              'current-public')
        self.ctx.actor_stop[key]='actor_returned'
        self.ctx.actor_ended(key)
        await self.ctx.maintenance[key]
        call=next(x for x in self.transport.calls if x['role']=='reflection')
        alltext=json.dumps(call['body']['messages'])
        self.assertIn('original-public',alltext);self.assertIn('current-public',alltext)
        self.assertIn('own-private-state',alltext) # same actor continuation only
        self.assertEqual(sum(x['role']=='verification' for x in self.transport.calls),0)
        self.assertIn(key,self.ctx.memories[self.ctx.positions[key]['run_id']].audit()['closed'])
        self.assertTrue(any(x['kind']=='reflection_empty' for x in self.rows()))

    async def test_N_source_closes_without_maintenance(self):
        key=self.key('N');self.ctx.actor_stop[key]='actor_returned'
        self.ctx.actor_ended(key)
        self.assertNotIn(key,self.ctx.maintenance)
        self.assertIn(key,self.ctx.memories[self.ctx.positions[key]['run_id']].audit()['closed'])

    async def test_four_arm_dispatch_snapshot_boundaries(self):
        for arm in ['S','A-new','A-live','N']:
            key=self.key(arm,3)
            await self.ctx.actor_call(key,[],'public query')
            m=self.publish(arm) if arm!='N' else None
            if arm=='S':
                for k in self.ctx.source_ids[self.ctx.positions[key]['run_id']][:3]:
                    m.close_source(k,'completed')
            await self.ctx.actor_call(key,[],'public query')
            body=self.transport.calls[-1]['body']['messages'][-1]['content']
            self.assertEqual('Public practice memory' in body,arm=='A-live')
            if arm in {'S','A-new'}:
                await self.ctx.actor_call(self.key(arm,4),[],'public query')
                new_body=self.transport.calls[-1]['body']['messages'][-1]['content']
                self.assertIn('Public practice memory',new_body)

    async def test_publish_during_queue_before_prepare_is_visible(self):
        key=self.key('A-live',3)
        self.transport.before_prepare=lambda:self.publish('A-live')
        await self.ctx.actor_call(key,[],'public')
        self.assertIn('Public practice memory',self.transport.calls[-1]['body']['messages'][-1]['content'])

    async def test_withdrawal_is_explicit_in_live_and_not_a_hidden_frozen_overlay(self):
        for arm in ['A-live','A-new']:
            m=self.publish(arm);key=self.key(arm,3)
            await self.ctx.actor_call(key,[],'public query')
            entry=m.snapshot().entries[0]
            source=self.key(arm,1)
            eid=self.ctx.public_event(source,'observation','public counterexample')
            op={'op':'retract','entry_id':entry['id'],'expected_revision':entry['revision_id'],
                'evidence_refs':[eid],'evidence_quotes':{eid:'public counterexample'},
                'semantic_verified':True}
            m.commit({'source_id':source,'idempotency_key':'withdraw-test','operations':[op]},m.version)
            await self.ctx.actor_call(key,[],'public query')
            body=self.transport.calls[-1]['body']['messages'][-1]['content']
            self.assertEqual('do not rely on it' in body,arm=='A-live')

    async def test_memory_payload_cannot_stop_base_that_fits(self):
        self.publish();key=self.key('A-live',3)
        base='b'*15100
        await self.ctx.actor_call(key,[],base)
        body=self.transport.calls[-1]['body']['messages']
        self.assertLessEqual(self.transport.estimator.count(body),15360)
        self.assertTrue(body[-1]['content'].startswith(base))
        self.assertIsNone(self.ctx.fatal)

    async def test_cancel_before_dispatch_has_no_exposure(self):
        m=self.publish();key=self.key('A-live',3);self.transport.mode='cancel_before'
        task=asyncio.create_task(self.ctx.actor_call(key,[],'public'))
        await self.transport.entered.wait();task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertFalse(m.audit()['exposures'])
        self.assertFalse(any(t['state']=='active' for t in m.audit()['tickets'].values()))
        self.assertIsNone(self.ctx.fatal)

    async def test_cancel_after_dispatch_is_global_fault_with_possible_exposure(self):
        m=self.publish();key=self.key('A-live',3);self.transport.mode='cancel_after'
        task=asyncio.create_task(self.ctx.actor_call(key,[],'public'))
        await self.transport.entered.wait();task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(self.ctx.fatal,'actor_cancelled_after_dispatch')
        self.assertTrue(m.audit()['exposures'])
        self.assertTrue(any(t['state']=='active' for t in m.audit()['tickets'].values()))

    async def test_remote_unknown_stops_followup_no_replay(self):
        m=self.publish();key=self.key('A-live',3);self.transport.mode='unknown'
        with self.assertRaises(rt.TaskStop):await self.ctx.actor_call(key,[],'public')
        with self.assertRaises(rt.TaskStop):await self.ctx.actor_call(key,[],'public')
        self.assertEqual(len(self.transport.calls),1)
        self.assertTrue(self.ctx.fatal)
        self.assertTrue(all(e['delivery']=='unknown' for e in m.audit()['exposures'].values()))

    async def test_global_fault_blocks_new_maintenance(self):
        key=self.key();self.ctx.fail('synthetic_resource_guard')
        await self.ctx.learn(key,[{'role':'user','content':'own public context'}],[])
        self.assertEqual(self.transport.calls,[])

    async def test_global_fault_while_maintenance_queues_blocks_dispatch(self):
        key=self.key()
        self.transport.before_prepare=lambda:self.ctx.fail('synthetic_queued_resource_guard')
        await self.ctx.learn(key,[{'role':'user','content':'own public context'}],[])
        self.assertEqual(self.transport.calls,[])

    async def test_two_evaluation_snapshots_and_no_feedback_from_evaluation(self):
        rid=self.ctx.positions[self.key('N')]['run_id'];self.ctx.learning_started[rid]=time.monotonic()
        self.ctx.capture(rid,'mid');self.ctx.capture(rid,'final')
        self.assertEqual(set(self.ctx.snapshots),{(rid,'mid'),(rid,'final')})
        ev=next(p for p in self.manifest['task_manifest']['positions'] if p['run_id']==rid and p['phase']=='evaluation')
        await self.ctx.actor_call(ev['position_id'],[],'development instruction')
        self.assertEqual(self.transport.calls[-1]['role'],'evaluation')
        self.ctx.actor_ended(ev['position_id'])
        self.assertNotIn(ev['position_id'],self.ctx.maintenance)

    async def test_roles_route_to_three_accounting_categories(self):
        key=self.key()
        await self.ctx.actor_call(key,[],'public')
        self.transport.replies=[{'operations':[],'checks':[{'claim_key':'x'}]},
                                {'accepted_operations':[],'accepted_checks':[]}]
        await self.ctx.learn(key,self.ctx.last_context[key],[])
        ev=next(p for p in self.manifest['task_manifest']['positions'] if p['phase']=='zero')
        await self.ctx.actor_call(ev['position_id'],[],'development')
        snap=self.transport.snapshot()['role_calls']
        self.assertEqual(snap,dict(actor=1,reflection=1,verification=1,evaluation=1))

    async def test_long_public_evidence_is_bounded_and_loss_is_logged(self):
        key=self.key();await self.ctx.actor_call(key,[],'public')
        public=[]
        for i in range(20):
            eid=self.ctx.public_event(key,'observation',str(i)+'x'*3000)
            public.append(copy.deepcopy(self.ctx.public[key][-1]))
        await self.ctx.learn(key,self.ctx.last_context[key],public)
        reflection=next(x for x in self.transport.calls if x['role']=='reflection')
        self.assertLessEqual(self.transport.estimator.count(reflection['body']['messages']),15360)
        log=next(x for x in self.rows() if x['kind']=='reflection_context')
        self.assertTrue(log['evidence_omitted'])

    def test_coordinator_resume_restores_only_journalled_known_sources(self):
        runner=importlib.import_module(pkg+'.run')
        output=Path(self.tmp.name)/'coordinator-resume'
        c=runner.Coordinator(output,self.manifest,FakeTransport())
        ids=c.ctx.source_ids['r01_N']
        c.ctx.actor_stop[ids[0]]='actor_returned'
        c.ctx.actor_ended(ids[0])
        c.state['positions'][ids[0]]['status']='finished'
        c.state['positions'][ids[1]]['status']='finished' # never journalled source_known
        common.save(c.state_path,c.state)
        restored=runner.Coordinator(output,self.manifest,FakeTransport(),resume=True)
        self.assertEqual(restored.ctx.source_terminal['r01_N'],{ids[0]})
        self.assertFalse((output/'snapshots/r01_N_mid.json').exists())

    async def test_coordinator_native_swallowed_exception_stops_without_reading_reward(self):
        runner=importlib.import_module(pkg+'.run')
        class Event(Enum):
            AGENT_START='agent-start';AGENT_END='agent-end';VERIFICATION_START='verification-start'
        class Config:
            def __init__(self,**kw):self.kw=kw
            def model_dump(self,**kw):
                def convert(v):
                    if isinstance(v,Config):return {k:convert(x) for k,x in v.kw.items()}
                    if isinstance(v,Path):return str(v)
                    if isinstance(v,dict):return {k:convert(x) for k,x in v.items()}
                    if isinstance(v,list):return [convert(x) for x in v]
                    return v
                return convert(self)
        class FakeTrial:
            @classmethod
            async def create(cls,config):return cls()
            def add_hook(self,event,hook):pass
            async def run(self):
                return SimpleNamespace(exception_info=SimpleNamespace(exception_type='EnvironmentStartError'),
                                       verifier_result=None)
        config_module=ModuleType('harbor.models.trial.config')
        for name in ['TrialConfig','TaskConfig','AgentConfig','EnvironmentConfig','VerifierConfig']:
            setattr(config_module,name,Config)
        trial_module=ModuleType('harbor.trial.trial');trial_module.Trial=FakeTrial
        hooks_module=ModuleType('harbor.trial.hooks');hooks_module.TrialEvent=Event
        modules={'harbor.models.trial.config':config_module,
                 'harbor.trial.trial':trial_module,'harbor.trial.hooks':hooks_module}
        output=Path(self.tmp.name)/'coordinator-metadata'
        c=runner.Coordinator(output,self.manifest,FakeTransport())
        c.resources_ok=lambda:None
        c.status=lambda *a,**kw:None # Never write repo MONITOR_STATE in this fixture.
        key=next(p['position_id'] for p in c.ctx.positions.values() if p['phase']=='zero')
        with patch.dict(sys.modules,modules):await c.one(key)
        self.assertEqual(c.state['positions'][key]['status'],'interrupted_unknown')
        self.assertEqual(c.ctx.fatal,'trial_infrastructure_error')

    def adapter_classes(self):
        class Base:
            def _limit_output_length(self,text,max_bytes=10000):return text[:10]
            async def _execute_commands(self,commands,session):return False,'fake raw result'
        class Response:
            def __init__(self,**kw):self.__dict__.update(kw)
        tree=ast.parse((HERE/'agent.py').read_text())
        nodes=[n for n in tree.body if isinstance(n,ast.ClassDef) and n.name in {'ContinuousTerminus','Backend'}]
        ns=dict(Terminus2=Base,Options=object,BaseLLM=object,LLMResponse=Response,
                UsageInfo=lambda **kw:SimpleNamespace(**kw),runtime=rt,asyncio=asyncio,
                time=time,json=json)
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(HERE/'agent.py'),'exec'),ns)
        return ns

    async def test_adapter_known_length_discards_partial_actions_and_preserves_usage(self):
        key=self.key();self.transport.replies=[('known_length','{"commands":[{"keystrokes":"PARTIAL')] 
        ns=self.adapter_classes();response=await ns['Backend'](self.ctx,key).call('public')
        parsed=json.loads(response.content)
        self.assertEqual(parsed['commands'],[]);self.assertFalse(parsed['task_complete'])
        self.assertNotIn('PARTIAL',response.content)
        self.assertTrue(response.extra['known_length'])
        self.assertEqual(response.usage.completion_tokens,10)
        self.assertIsNone(self.ctx.fatal)

    async def test_adapter_public_raw_and_action_duration_are_preserved(self):
        key=self.key();ns=self.adapter_classes()
        agent=object.__new__(ns['ContinuousTerminus']);agent.key=key
        raw='> beta\n'+('middle-error\n'*30)+'tail'
        self.assertEqual(agent._limit_output_length(raw),raw[:10])
        await agent._execute_commands([SimpleNamespace(keystrokes='make\n',duration_sec=2.5)],None)
        observations=[e for e in self.ctx.public[key] if e['kind']=='observation']
        self.assertEqual(observations[0]['text'],raw)
        actions=[e for e in self.ctx.public[key] if e['kind']=='action']
        self.assertIn('2.5',actions[0]['text'])


if __name__=='__main__':unittest.main(verbosity=2)

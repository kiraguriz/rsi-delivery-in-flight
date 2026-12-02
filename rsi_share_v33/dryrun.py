"""Whole real RSIAgent loop with scripted text outputs and directory guests only.
No HTTP, external model, Docker/VM, native benchmark grade or shared ledger.
"""
import copy
import importlib
import multiprocessing
import dataclasses
import hashlib
import json
from pathlib import Path
import re
import shutil
import threading
import time
from types import SimpleNamespace
import uuid
from rsiagent_return_v3.records import claim,sha,tree
from rsiagent_return_v3.transport import _scope
from rsi_share_v17.dryrun import LocalGuest as OldGuest,LocalFactory as OldFactory,FakeModel,action,FAKE_ANSWER
from . import protocol as p,runner,lanes,tb2,transport,aggregate
from .client import Result,Client,ROUTE,KnownIncompleteAssessment


class Guest(OldGuest):
    def reset(self,task_config=None):
        result=super().reset(task_config)
        if self.role in tb2.PRACTICE_ROLES:tb2.prepare_practice(self)
        return result


class Factory(OldFactory):
    def __init__(self,work,images,*,resources,flow):
        super().__init__(work,images,limit=6)
        self.resources,self.flow,self.peak_roles=resources,flow,dict(actor=0,writer=0,verifier=0)
        self.peak_total=0
    def create(self,image,*,role='actor',readonly=False,private_paths=(),workspace=None,memory_volume=None,
               volume_readonly=True,restoring=False):
        assigned=tb2.lease_role(role,readonly);name=f'{role}-{uuid.uuid4().hex[:16]}'
        lease=self.resources.acquire('native-dry',name,2048,cpu=1,timeout=60,role=assigned,flow=self.flow)
        self.acquire()
        try:
            vm=Guest(self,name,self.images.get(image,image),role);vm.role_lease=lease
            if memory_volume:shutil.copytree(memory_volume,vm.root/'home/user/.memory',dirs_exist_ok=True)
            for path in private_paths if readonly else ():shutil.rmtree(vm.guest(path),ignore_errors=True)
            if workspace:vm.guest(workspace).mkdir(parents=True,exist_ok=True)
            if role in tb2.PRACTICE_ROLES:tb2.prepare_practice(vm,restoring=restoring)
            original_present={path:vm.guest(path).exists() for path in p.TARGET_INPUTS}
            snapshot=self.resources.snapshot();self.peak_total=max(self.peak_total,snapshot['containers'])
            for kind in self.peak_roles:
                n=sum(r['role']==kind for r in snapshot['leases']);self.peak_roles[kind]=max(self.peak_roles[kind],n)
            assert snapshot['containers']<=6
            assert all(sum(r['role']==kind for r in snapshot['leases'])<=cap
                       for kind,cap in [('actor',4),('writer',1),('verifier',1)])
            self.log.append(dict(role=role,inputs=original_present,held=self.held,lease_role=assigned))
            self.active[vm.name]=vm
            return vm
        except BaseException:
            self.resources.release(lease);self.held-=1
            raise
    def release(self,vm):
        self.resources.release(vm.role_lease)
        super().release(vm)
    def close(self):
        for vm in list(self.active.values()):vm.close()


class Model(FakeModel):
    WAVE=FakeModel.WAVE[:3]
    def actor(self,turn,prompt):
        pid=re.search(r'Project (p\d+)',prompt).group(1)
        if turn==0:return action('bash','ls /home/user/evolution_project; cat /home/user/evolution_project/input.txt')
        if turn==1:return action('bash',f'share fact "condition: text input; observation: {pid} input.txt is readable; next: validate line count"\nwc -l /home/user/evolution_project/input.txt')
        if turn==2:return action('bash',f'printf done > /home/user/evolution_project/result.txt\nprintf "STATUS: SUBMIT\\nresult written\\n" > /home/user/actor_handoff.md')
        return action(done=[])
    def distill(self,turn,prompt):
        if turn==0:return action('bash','mkdir -p /home/user/.memory; printf "Observed: read input.txt before checking output; not a grading claim.\\n" > /home/user/.memory/public-lesson.md')
        return action(done=[])


def fake_grade(vm,root,public_lock):
    if not Path(public_lock).is_file():raise AssertionError('Fake grade before public lock')
    assert all(vm.guest(path).exists() for path in p.TARGET_INPUTS),'Fresh exam lost its original fixture'
    reward=int(vm.guest('/app/output.txt').read_text()==FAKE_ANSWER)
    result=dict(rewards=dict(reward=reward),synthetic=True)
    claim(Path(root)/'SCORE.json',result)
    return result


def _stage(config,api,active,api_peak,api_lock):
    output=Path(config['output']);plan=json.loads((output/'PLAN.json').read_text())
    block=next(b for b in plan['blocks'] if b['id']==config['block'])
    sid=runner.stage_id(config['stage'],config['arm'])
    resources=importlib.import_module(p.CORE+'.resources').Resources(output/'roles.sqlite3','native-dry-session')
    # Explicitly synthetic SQL role fixture: no manager/VM/pressure observation.
    resources.guard=lambda **kw:None
    images=json.loads((output/'IMAGES.json').read_text())
    factory=Factory(output/'guest_runtime'/f"b{block['id']:02d}"/sid,images,resources=resources,flow=f"b{block['id']:02d}")
    factory.preserve_grade_candidates=bool(config.get('repair'))
    model=Model();counter=0;lock=threading.Lock();names=set()
    run_root=output/'run'
    local=threading.local()
    class NativeClient:
        profile=p.PROFILE;cfg=dict(max_output_tokens=128000)
        body=Client.body
        def generate(self,**kwargs):
            with api:
                with api_lock:
                    active.value+=1;api_peak.value=max(api_peak.value,active.value)
                    assert active.value<=config['api_cap']
                try:return self._generate(**kwargs)
                finally:
                    with api_lock:active.value-=1
        def _generate(self,*,system,items,tools=None,operation='generation',cache_key=None):
            nonlocal counter
            with lock:counter+=1;n=counter
            if config.get('fail_after') and n>=config['fail_after']:raise RuntimeError('Injected known offline failure; never retried')
            kwargs=local.kwargs
            phase,position,_=_scope.get()
            if config.get('known_incomplete') and phase=='assessment' and not getattr(local,'incomplete_injected',False):
                local.incomplete_injected=True;rid=uuid.uuid4().hex;route=dict(ROUTE.get() or {})
                receipt=dict(request_id=rid,normalized_usage=dict(input=100,output=20),cost=dict(amount=.001),operation=operation,synthetic=True,**route)
                claim(run_root/'transport/requests'/rid/'ROUTE.json',dict(request_id=rid,**route))
                claim(run_root/'transport/requests'/rid/'CLIENT_RECEIPT.json',receipt)
                raise KnownIncompleteAssessment(rid,position)
            if operation=='summary':
                out=[dict(type='message',role='assistant',content=[dict(type='output_text',text='Retain current task and latest tool result.')])]
                answer='synthetic public summary'
            else:
                if phase.startswith('phase1-') and kwargs['model']=='rsi/actor' and not getattr(local,'empty_injected',False):
                    local.empty_injected=True
                    answer=json.dumps(dict(program=dict(lang='bash',code='')))
                else:
                    answer=model.answer(role=kwargs['model'][4:],system=kwargs['system'],user=kwargs['user'],
                        history=kwargs.get('history',[]),phase=phase,position=position)
                parsed=json.loads(answer);name=next(iter(parsed))
                out=[dict(type='function_call',name=name,call_id='call_'+uuid.uuid4().hex,
                          arguments=json.dumps(parsed[name]),status='completed')]
            rid=uuid.uuid4().hex;route=dict(ROUTE.get() or {})
            receipt=dict(request_id=rid,normalized_usage=dict(input=len(json.dumps(items).encode()),output=len(answer.encode())),
                         cost=dict(amount=0.001),operation=operation,synthetic=True,**route)
            claim(run_root/'transport/requests'/rid/'ROUTE.json',dict(request_id=rid,**route))
            claim(run_root/'transport/requests'/rid/'CLIENT_RECEIPT.json',receipt)
            return Result(rid,receipt,dict(id='resp_'+rid,model='gpt-6-luna',status='completed',output=out))
    client=NativeClient()
    class NativeBackend(transport.Backend):
        def chat(self,*args,**kwargs):
            local.kwargs=kwargs
            return super().chat(*args,**kwargs)
    def make_lane(name):
        if name in names:raise AssertionError('Reused transport lane')
        names.add(name)
        backend=NativeBackend(run_root/'transport/lanes'/name,client=client,run_id='offline',
                             **plan['limits'],guard=lambda:None,lane=name)
        if config.get('known_incomplete'):
            def forbidden_abort():raise AssertionError('Known assessment failure escalated globally')
            backend.on_failure=forbidden_abort
        lane=lanes.Lane(name,backend.chat);lane.fatal=backend.fatal;lane.backend=backend
        return lane
    try:
        result=runner.run_stage(run_root,plan,block,config['stage'],config['arm'],factory=factory,
            make_lane=make_lane,estimator=transport.Estimator(),grader=fake_grade,repair=config.get('repair'))
        assert not factory.active and factory.held==0
        assert not any(any(row['inputs'].values()) for row in factory.log if row['role'] in tb2.PRACTICE_ROLES)
        claim(run_root/'workers'/f"b{block['id']:02d}"/'stages'/sid/'DRY_WORKER.json',dict(
            passed=True,pid=__import__('os').getpid(),task=p.TASK,stage=sid,scripted_calls=counter,
            peak_role_leases=factory.peak_roles,peak_total_leases=factory.peak_total,
            writer_guests=sum(row['role']=='writer' for row in factory.log),
            practice_guests=sum(row['role']=='practice' for row in factory.log)))
    finally:factory.close()


def run(output,*,blocks=2,fail_after=None,known_incomplete=False,api_cap=4):
    from . import mechanism
    output=Path(output).resolve()
    if output.exists():raise RuntimeError('Fresh offline output required')
    output.mkdir(parents=True)
    if blocks!=2:raise ValueError('Native isolation fixture runs exactly one two-task cohort')
    plan=copy.deepcopy(p.load_plan());images={}
    for task in plan['tasks']:
        directory=output/'public_tasks'/task['task'];directory.mkdir(parents=True)
        (directory/'instruction.md').write_text('Synthetic offline fixture: write the fixed text to /app/output.txt.')
        (directory/'task.toml').write_bytes((Path(task['dir'])/'task.toml').read_bytes())
        task['dir']=str(directory);task['instruction_sha256']=sha(directory/'instruction.md')
        image=output/'images'/task['task'];image.mkdir(parents=True)
        for path in task['target_inputs']:
            f=image/path.lstrip('/');f.parent.mkdir(parents=True,exist_ok=True);f.write_text('SYNTHETIC_ORIGINAL_INPUT')
        images[task['image']]=str(image)
    claim(output/'PLAN.json',plan);claim(output/'IMAGES.json',images)
    resources=importlib.import_module(p.CORE+'.resources').Resources(output/'roles.sqlite3','native-dry-session')
    resources.guard=lambda **kw:None
    resources.register('native-dry','opus',2048)
    ctx=multiprocessing.get_context('spawn');api=ctx.BoundedSemaphore(api_cap)
    active=ctx.Value('i',0);peak=ctx.Value('i',0);lock=ctx.Lock();stopped=False
    cohort=plan['cohorts'][0]
    for stage,arm in [('curriculum',None),*[('arm',a) for a in cohort['arm_order']],('empty',None)]:
        children=[]
        for bid in cohort['block_ids']:
            config=dict(output=str(output),block=bid,stage=stage,arm=arm,
                        fail_after=fail_after if stage=='arm' else None,api_cap=api_cap,known_incomplete=bool(known_incomplete and bid==cohort['block_ids'][0] and arm=='sync'))
            proc=ctx.Process(target=_stage,args=(config,api,active,peak,lock));proc.start();children.append(proc)
        for proc in children:proc.join(240)
        if any(proc.is_alive() for proc in children):
            for proc in children:
                if proc.is_alive():proc.terminate();proc.join(5)
            raise AssertionError('Offline native stage deadlocked')
        assert not resources.snapshot()['leases'],'Stage returned with helper lease'
        if any(proc.exitcode!=0 for proc in children):
            if fail_after is None:raise AssertionError('Native worker failed')
            stopped=True;break
    root=output/'run';mechanism.lock(root,plan['waves'])
    claim(root/'PUBLIC_LOCK.json',dict(locked=True,scores_read=False,
        locks={str(f.relative_to(root)):sha(f) for f in root.rglob('*LOCK.json')}))
    safe=aggregate.build(root,plan);claim(root/'SAFE_AGGREGATE.json',safe)
    workers=[json.loads(f.read_text()) for f in root.glob('workers/*/stages/*/DRY_WORKER.json')]
    if not stopped:
        assert len(workers)==10
        assert {row['task'] for row in workers}==set(plan['task_order'])
        assert len({row['pid'] for row in workers})==10
        for b in safe['blocks'][:2]:
            for arm,row in b['arms'].items():
                assert row['practice_positions']['completed']==6,(arm,row)
                if known_incomplete and b['block_id']=='b01' and arm=='sync':
                    assert row['positions']['interrupted']==1 and row['positions']['scored']==0 and not row['integrity_ok'],(arm,row)
                    assert not (root/'blocks/b01/exams/b01-sync-w2-e1/RESULT.json').exists()
                else:assert row['positions']['scored']==1,(arm,row)
                assert row['tokens']['sharing']>0
                for w in (1,2):
                    result=json.loads((root/'blocks'/b['block_id']/'arms'/arm/'waves'/f'wave_{w:03d}'/'PHASE1_RESULT.json').read_text())
                    assert tree(result['journal_dir'])==result['journal_manifest']
        assert len(list(root.glob('blocks/*/exams/*/START.json')))==8
        assert all('-w2-' in f.parent.name for f in root.glob('blocks/*/exams/*/START.json'))
        assert sum(r['writer_guests'] for r in workers)==36
    report=dict(passed=True,synthetic=True,real_model_calls=0,http_calls=0,vm_starts=0,real_containers=0,
        native_scores=0,shared_ledger_mutations=0,blocks=2,stopped=stopped,spawn_workers=len(workers),
        scripted_calls=sum(w['scripted_calls'] for w in workers),peak_api_calls=peak.value,active_api_capacity=api_cap,
        peak_total_leases=max((w['peak_total_leases'] for w in workers),default=0),
        peak_role_leases={r:max((w['peak_role_leases'][r] for w in workers),default=0) for r in ('actor','writer','verifier')},
        real_core49_atomic_role_sql=True,known_incomplete_assessment_contained=known_incomplete,all_stage_helpers_drained=True)
    report['known_empty_actions_recovered']=sum(1 for f in root.glob('transport/lanes/*/EVENTS.jsonl') for line in f.read_text().splitlines() if json.loads(line).get('kind')=='known_empty_program_forwarded_to_framework')
    assert report['known_empty_actions_recovered']>0
    claim(output/'AUDIT.json',report);return report


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);parser.add_argument('--blocks',type=int,default=2)
    parser.add_argument('--fail-after',type=int);parser.add_argument('--known-incomplete',action='store_true');parser.add_argument('--api-cap',type=int,default=4)
    args=parser.parse_args();print(json.dumps(run(args.output,blocks=args.blocks,fail_after=args.fail_after,known_incomplete=args.known_incomplete,api_cap=args.api_cap),indent=2))

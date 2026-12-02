"""Two isolated flow processes, same-arm cohort barriers, one budget and API gate.

Import is inert. Only adapter.run may call execute after signed admission and
zero-model environment checks. Children never register coordinator runs.
"""
from __future__ import annotations
import importlib
import json
import multiprocessing
from pathlib import Path
import time
from rsiagent_return_v3.records import claim, event, utc
from . import protocol as p


def stage_id(stage,arm=None):
    if stage=='arm':
        if arm not in p.ARMS:raise ValueError('Unknown arm')
        return 'arm-'+arm
    if stage not in ('curriculum','empty') or arm is not None:raise ValueError('Unknown stage')
    return stage


def api_capacity(approval):
    reserved=approval.get('retained_unknown_api_slots',0)
    active=approval.get('api_active_capacity',4-reserved)
    if type(reserved) is not int or not 0<=reserved<4 or type(active) is not int or active!=4-reserved:
        raise RuntimeError('Unknown request capacity must remain reserved within the original four slots')
    return active


def jobs(plan):
    by_id={b['id']:b for b in plan['blocks']}
    used=[]
    for cohort in plan['cohorts']:
        ids=cohort['block_ids']
        if len(ids)!=2 or len(set(ids))!=2:raise ValueError('Exactly two blocks per cohort')
        pair=[by_id[i] for i in ids]
        if any(b['arm_order']!=cohort['arm_order'] for b in pair):raise ValueError('Cohort must share arm order')
        if len({b['task'] for b in pair})!=2:raise ValueError('Two task strata per cohort')
        for stage,arm in [('curriculum',None),*[('arm',a) for a in cohort['arm_order']],('empty',None)]:
            yield cohort,stage,arm,pair
        used+=ids
    if sorted(used)!=sorted(by_id):raise ValueError('Each block belongs to exactly one cohort')


def worker_main(config,admission,abort):
    """Spawn target: imports and mutable framework hooks belong to this child."""
    from . import runner,tb2,transport
    from .client import Client
    output=Path(config['output']);block=config['block'];sid=stage_id(config['stage'],config['arm'])
    root=output/'workers'/f"b{block['id']:02d}"/'stages'/sid
    root.mkdir(parents=True,exist_ok=True)
    resources=importlib.import_module(p.CORE+'.resources').Resources(config['approval']['resources_db'],
                                                                    config['approval']['session_id'])
    factory=pool=None;failed=False;errors=[];drained=False
    def guard():
        if abort.is_set():raise RuntimeError('Cohort stopped; no new work may start')
        if time.time()>=config['work_deadline']:
            abort.set();raise RuntimeError('Original campaign work deadline reached')
        resources.guard()
    try:
        guard()
        factory=tb2.PilotFactory(resources,config['approval']['run_id'],output,
                                flow=f"b{block['id']:02d}",guard=guard)
        pool=transport.Pool(output,config['approval'],guard,admission=admission,attach=True,on_failure=abort.set)
        runner.run_stage(output,config['plan'],block,config['stage'],config['arm'],factory=factory,
                         make_lane=pool.lane,estimator=transport.Estimator(),guard=guard)
    except BaseException as exc:
        abort.set();failed=True;errors.append(dict(phase='stage',type=type(exc).__name__,detail=str(exc)[:1000]))
    finally:
        if pool:
            try:drained=pool.drain()
            except BaseException as exc:failed=True;errors.append(dict(phase='drain',type=type(exc).__name__))
        else:drained=True
        if factory:
            try:factory.close()
            except BaseException as exc:failed=True;errors.append(dict(phase='cleanup',type=type(exc).__name__,detail=str(exc)[:1000]))
        if not drained:failed=True
        if failed:abort.set()
        claim(root/'WORKER_EXIT.json',dict(utc=utc(),stage_id=sid,block=block['id'],status='failed' if failed else 'complete',
             transport_drained=drained,errors=errors,helpers_cleanup_complete=not failed))
    if failed:raise SystemExit(1)


class SpawnExecutor:
    def __init__(self,output,plan,approval,work_deadline,cleanup_deadline,guard,resources,abort=None,admission=None):
        self.output=Path(output);self.plan=plan;self.approval=approval;self.guard=guard;self.resources=resources
        self.work_deadline=work_deadline;self.cleanup_deadline=cleanup_deadline
        self.ctx=multiprocessing.get_context('spawn')
        self.abort=abort or self.ctx.Event();self.api_capacity=api_capacity(approval)
        self.admission=(self.ctx.BoundedSemaphore(self.api_capacity) if approval.get('retained_unknown_api_slots')
                        else admission or self.ctx.BoundedSemaphore(self.api_capacity))
        self.active=[]

    def stop(self,*args):self.abort.set()

    def _clear(self):
        snapshot=self.resources.snapshot()
        return not [x for x in snapshot['leases'] if x.get('run_id')==self.approval['run_id']]

    def __call__(self,cohort,stage,arm,pair):
        self.guard();sid=stage_id(stage,arm);record=self.output/'cohorts'/cohort['cohort_id']/'stages'/sid
        record.mkdir(parents=True,exist_ok=False)
        claim(record/'START.json',dict(utc=utc(),started_unix=time.time(),block_ids=[b['id'] for b in pair],
                                      same_arm=arm,stage=stage,api_cap=self.api_capacity,
                                      api_total_limit=4,retained_unknown_api_slots=self.approval.get('retained_unknown_api_slots',0)))
        self.active=[];failed=False;reason=None
        try:
            for block in pair:
                config=dict(output=str(self.output),plan=self.plan,approval=self.approval,block=block,
                            stage=stage,arm=arm,work_deadline=self.work_deadline)
                proc=self.ctx.Process(target=worker_main,args=(config,self.admission,self.abort),
                                      name=f"opus-{cohort['cohort_id']}-b{block['id']:02d}-{sid}")
                proc.start();self.active.append(proc)
            while any(x.is_alive() for x in self.active):
                try:self.guard()
                except BaseException as exc:
                    self.stop();failed=True;reason=type(exc).__name__
                if any(x.exitcode not in (None,0) for x in self.active):
                    self.stop();failed=True;reason=reason or 'flow_worker_failed'
                # Cooperatively drain already-sent requests. Never terminate an
                # in-flight request simply because another flow stopped.
                if time.time()>=self.cleanup_deadline:
                    self.stop();failed=True;reason='original_cleanup_deadline_reached'
                    break
                for proc in self.active:proc.join(timeout=.1)
                time.sleep(.1)
            alive=[x.pid for x in self.active if x.is_alive()]
            if alive:
                # Preserve leases/pending ledger rows for the sole manager's
                # bounded shutdown; do not fabricate completion or free slots.
                raise RuntimeError('Child processes remain at original cleanup deadline')
            exits=[];assessment_interruptions=[]
            for block,proc in zip(pair,self.active):
                path=self.output/'workers'/f"b{block['id']:02d}"/'stages'/sid/'WORKER_EXIT.json'
                row=json.loads(path.read_text()) if path.is_file() else {}
                if proc.exitcode!=0 or row.get('status')!='complete' or not row.get('transport_drained'):
                    failed=True
                terminal=path.parent/'RESULT.json'
                if terminal.is_file():
                    assessment_interruptions.extend(json.loads(terminal.read_text()).get('assessment_interruptions',[]))
                exits.append(dict(block=block['id'],pid=proc.pid,exitcode=proc.exitcode,receipt=str(path),status=row.get('status')))
            clear=self._clear()
            if failed or not clear:raise RuntimeError(reason or 'Stage failed or auxiliary resources not drained')
            result=dict(utc=utc(),status='complete',stage=stage,arm=arm,block_ids=[b['id'] for b in pair],
                        helpers_drained=True,barrier_ok=True,workers=exits,completed_unix=time.time(),
                        scientific_complete=not assessment_interruptions,assessment_interruptions=assessment_interruptions)
            claim(record/'RESULT.json',result)
            return result
        except BaseException as exc:
            self.stop()
            # A failure to spawn the second flow must still drain the first.
            # Request deadlines remain unchanged; no accepted HTTP is cancelled.
            while any(x.is_alive() for x in self.active) and time.time()<self.cleanup_deadline:
                for proc in self.active:proc.join(timeout=.1)
                time.sleep(.1)
            if not (record/'INTERRUPTION.json').exists():
                claim(record/'INTERRUPTION.json',dict(utc=utc(),error_type=type(exc).__name__,
                    helpers_drained=self._clear(),pending_workers=[x.pid for x in self.active if x.is_alive()]))
            raise
        finally:
            for proc in self.active:
                if not proc.is_alive():proc.join()


def execute(output,plan,execute_stage,guard=lambda:None,continuation=None):
    """Pure scheduling boundary; tests use a deterministic fake stage executor."""
    from . import continuation as retention
    scheduled=list(jobs(plan))  # Reject malformed cohort membership before any artifact or work.
    output=Path(output);output.mkdir(parents=True,exist_ok=True);begun=time.monotonic();current=None;start=None;receipts=[];new_incomplete={}
    claim(output/'EXPERIMENT.json',dict(utc=utc(),runner=p.RUNNER,plan=plan,hidden_material_read=False,
          zero_initial_library_per_block_task_arm=True,no_unknown_replay=True,resource_cohorts=6,
          actor_per_flow=2,flows=2,shared_writer=1,shared_verifier=1,
          api_inflight_cap=(continuation or {}).get('api_active_capacity',4),api_total_limit=4,
          retained_unknown_api_slots=(continuation or {}).get('retained_unknown_api_slots',0)))
    retained={(r['cohort_id'],r['stage_id']):r for r in (continuation or {}).get('skipped_stages',[])}
    for cohort,stage,arm,pair in scheduled:
        guard()
        if current!=cohort['cohort_id']:
            current=cohort['cohort_id'];start=time.monotonic()
        old=retained.get((current,stage_id(stage,arm)))
        if old is not None:
            claim(output/'cohorts'/current/'retained'/f'{stage_id(stage,arm)}.json',
                  dict(utc=utc(),source=old,no_replay=True,scores_read=False))
            if stage=='empty':
                row=retention.retained_cohort(continuation,current)
                claim(output/'cohorts'/current/'COHORT_RESULT.json',row);receipts.append(row)
            continue
        result=execute_stage(cohort,stage,arm,pair)
        if result.get('status')!='complete' or not result.get('helpers_drained') or not result.get('barrier_ok'):
            raise RuntimeError('Stage barrier must be complete before the next condition')
        if result.get('scientific_complete') is False:
            if not result.get('assessment_interruptions'):raise RuntimeError('Unattributed scientific incompleteness')
            new_incomplete.setdefault(current,[]).append(arm or stage)
        event(output/'EVENTS.jsonl','COHORT_STAGE_COMPLETE',cohort_id=current,stage=stage,arm=arm,
              blocks=[b['id'] for b in pair],scores_read=False)
        if stage=='empty':
            row=dict(utc=utc(),cohort_id=current,block_ids=[f"b{b['id']:02d}" for b in pair],
                     arm_order=cohort['arm_order'],barrier_ok=True,helpers_drained=True,
                     elapsed_wall_seconds=time.monotonic()-start)
            if continuation and current in continuation['incomplete_cohorts']:
                row.update(status='interrupted',barrier_ok=False,interrupted_arm=continuation['incomplete_cohorts'][current],
                           remaining_stages_completed=True)
            if current in new_incomplete:
                bad_arms=list(dict.fromkeys([a for a in row.get('interrupted_arm','').split(',') if a]+new_incomplete[current]))
                row.update(status='interrupted',barrier_ok=False,interrupted_arm=','.join(bad_arms),
                           remaining_stages_completed=True)
            claim(output/'cohorts'/current/'COHORT_RESULT.json',row);receipts.append(row)
    return dict(stage='finished',cohorts=receipts,blocks=[dict(block=b['id'],task=b['task'],
                  state='terminal_with_interruption' if b['id'] in (continuation or {}).get('incomplete_blocks',[]) or any(b['id'] in c['block_ids'] and c['cohort_id'] in new_incomplete for c in plan['cohorts']) else 'complete')
                  for b in plan['blocks']],all_positions_complete=not bool(continuation) and not new_incomplete,
                  elapsed_wall_seconds=(time.time()-continuation['original_clock']['started_unix']
                     if continuation else time.monotonic()-begun))

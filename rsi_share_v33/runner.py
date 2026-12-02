"""Isolated one-block stage API; the parent alone schedules cohort barriers.

No master experiment/report/public lock is written here. Each invocation installs
its own mutable framework hooks and releases every guest/image/volume before its
stage completion receipt. Call in a clean spawn process, never across tasks in a
shared interpreter. No transport, ledger or coordinator is constructed here.
"""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import time
from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim,event,tree,sha,utc,save
from . import protocol as p,assessment,fence,lanes,sharing,tb2,wave
from . import continuation


def seed(*parts):
    return int.from_bytes(hashlib.sha256(':'.join(map(str,parts)).encode()).digest()[:4],'big')&0x7fffffff


def freeze_bank(source,target):
    from explore.practice_loop import _read_memory_tree,_atomic_install_memory
    source=Path(source);target=Path(target)
    _atomic_install_memory(str(target),_read_memory_tree(str(source)))
    claim(target.parent/(target.name+'_LOCK.json'),dict(utc=utc(),files=tree(target),
          source_manifest=tree(source),exam_writeback_allowed=False))
    return target


def scope_for(lane,block_seed,wave_index):
    def scope(phase,position):
        return lanes.scope(lane,phase,position,seed(block_seed,wave_index,phase,position))
    return scope


def stage_id(stage,arm=None):
    if stage not in {'curriculum','arm','empty'}:raise ValueError('Unknown stage')
    if stage=='arm':
        if arm not in p.ARMS:raise ValueError('Arm stage requires a frozen arm')
        return 'arm-'+arm
    if arm is not None:raise ValueError('Only an arm stage takes arm')
    return stage


def _select_block(plan,block):
    bid=block.get('id') if isinstance(block,dict) else block
    selected=next((b for b in plan['blocks'] if b['id']==bid),None)
    if selected is None or isinstance(block,dict) and block!=selected:
        raise ValueError('Stage block differs from the frozen plan')
    return selected


def _courses(root,plan):
    record=json.loads((root/'CURRICULUM_LOCK.json').read_text())
    if record.get('training_started') is not False or record.get('all_arms_same_courses') is not True:
        raise RuntimeError('Shared courses were not locked before training')
    for name,digest in record['files'].items():
        if sha(root/name)!=digest:raise RuntimeError('Locked curriculum changed')
    courses=[wave.load_wave(root/'curriculum'/f'w{w}'/'shared_wave')[1] for w in range(1,plan['waves']+1)]
    counts=[len(c) for c in courses]
    if counts!=record['projects_per_wave'] or any(not 2<=n<=3 for n in counts):
        raise RuntimeError('Locked course count changed')
    return courses


def run_stage(output,plan,block,stage='curriculum',arm=None,*,factory,make_lane,estimator,
              guard=lambda:None,grader=tb2.grade,hooks_factory=None,author=wave.author,
              practice=wave.run,exam=assessment.evaluate,repair=None):
    activate()
    from explore.practice_loop import _read_memory_tree,_atomic_install_memory
    from llm.client import install_transport
    from .memory import install as install_memory_path
    plan=p.validate_plan(plan);block=_select_block(plan,block);sid=stage_id(stage,arm)
    output=Path(output);root=output/'blocks'/f"b{block['id']:02d}"
    meta=output/'workers'/f"b{block['id']:02d}"/'stages'/sid
    started=time.monotonic();claim(meta/'START.json',dict(utc=utc(),pid=os.getpid(),stage_id=sid,
          block=block,flow=f"b{block['id']:02d}",scores_read=False))
    spec=next(t for t in plan['tasks'] if t['task']==block['task']);p.bind_task(spec)
    install_memory_path();fence.install_program_guard();tb2.install_guest_checks()
    sharing.install(lanes.Router(),estimator,input_upper=p.INPUT_CAP)
    closed=False;arm_result=None;shared_seconds=0.0;assessment_interruptions=[]
    def emit(kind,**fields):event(meta/'EVENTS.jsonl',kind,**fields)
    def assess(which,bank):
        jobs=[];rows=[];w=plan['waves']
        count=plan['empty_exams'] if which=='empty' else plan['exams_per_checkpoint']
        def evaluate_repair(row):
            from .repair_assessment import run
            return run(factory,root/'exams',row,bank,make_lane,attempt_tag=repair['attempt_tag'],
                       grader=grader,guard=guard,evaluate=exam,max_attempts=2)
        with concurrent.futures.ThreadPoolExecutor(max_workers=plan['exam_parallel']) as pool:
            for k in range(1,count+1):
                guard();pid=f"b{block['id']:02d}-{which}-w{w}-e{k}"
                row=dict(id=pid,block=block['id'],task=spec['task'],arm=which,wave=w,test=k,
                         seed=seed(block['seed'],'exam',w,k))
                if repair:
                    jobs.append(pool.submit(evaluate_repair,row))
                else:
                    lane=make_lane(pid)
                    jobs.append(pool.submit(exam,factory,root/'exams'/pid,row,bank,lane,grader=grader,guard=guard))
            for job in concurrent.futures.as_completed(jobs):
                row=job.result();rows.append(row)
                if row.get('state')=='interrupted' and row.get('request_outcome')=='known_incomplete_assessment':
                    assessment_interruptions.append(row['id'])
                elif row.get('state')!='scored':
                    raise RuntimeError('Assessment returned an unsupported terminal state')
        return rows
    try:
        guard()
        if stage=='curriculum':
            root.mkdir(parents=True,exist_ok=False)
            claim(root/'BLOCK.json',dict(block=block,task=spec,started=time.time()))
            gate=fence.Fence.prepare(root/'PUBLIC_FENCE.json',roots=tuple(Path(t['dir']).parent for t in plan['tasks']))
            hooks=hooks_factory(gate) if hooks_factory else gate.hooks();courses=[]
            for w in range(1,plan['waves']+1):
                guard();lane=make_lane(f"b{block['id']:02d}-curriculum-w{w}")
                _,assignments=author(root=root/'curriculum'/f'w{w}',target_direction=p.public_task()['instruction'],
                    curriculum_cfg=p.role_config('curriculum'),vm_factory=tb2.practice_vms(factory,role='curriculum'),
                    hooks=hooks,emit=emit,order_seed=seed(block['seed'],'order',w),
                    scope=scope_for(lane,block['seed'],w),wave_index=w)
                if not 2<=len(assignments)<=3:raise RuntimeError('Curriculum requires 2-3 projects; no padding or retry')
                courses.append(assignments)
            files={str(x.relative_to(root)):sha(x) for w in range(1,plan['waves']+1)
                   for x in (root/'curriculum'/f'w{w}'/'shared_wave').rglob('*') if x.is_file()}
            claim(root/'CURRICULUM_LOCK.json',dict(utc=utc(),files=files,projects_per_wave=[len(c) for c in courses],
                                                all_arms_same_courses=True,training_started=False))
            _atomic_install_memory(str(root/'empty_memory'),{})
        elif stage=='arm':
            courses=_courses(root,plan);index=block['arm_order'].index(arm)
            for previous in block['arm_order'][:index]:
                if not repair and not ((root/'arms'/previous/'RESULT.json').is_file() or continuation.retained_arm(root,previous)):
                    raise RuntimeError('Earlier arm stage has not completed')
            gate=fence.Fence(root/'PUBLIC_FENCE.json');hooks=hooks_factory(gate) if hooks_factory else gate.hooks()
            ar=root/'arms'/arm;ar.mkdir(parents=True,exist_ok=False)
            claim(ar/'START.json',dict(utc=utc(),monotonic=started,initial_memory={}))
            bank={};results=[];first_wave=repair['first_wave'] if repair else 1
            if repair:
                if repair['block']!=block['id'] or repair['arm']!=arm or first_wave not in (1,2,3):
                    raise RuntimeError('Repair block/arm boundary changed')
                claim(ar/'REPAIR_BOUNDARY.json',dict(utc=utc(),repair=repair,original_completion_not_overwritten=True))
                if first_wave>1:
                    from .checkpoints import restore
                    initial=restore(repair['initial_bank'],ar/'retained_input'/f'wave_{first_wave-1:03d}')
                    bank=_read_memory_tree(str(initial))
            for w,assignments in enumerate(courses,1):
                if w<first_wave:continue
                guard();_courses(root,plan)
                lane=make_lane(f"b{block['id']:02d}-{arm}-train-w{w}")
                result=practice(arm=arm,root=root/'arms',assignments=assignments,
                    target_direction=p.public_task()['instruction'],actor_cfg=p.role_config('actor'),
                    memory_cfg=p.role_config('memory'),verifier_control_cfg=p.role_config('actor'),
                    vm_factory=tb2.practice_vms(factory),memory_vm_factory=tb2.practice_vms(factory,role='writer'),
                    corpus_path=str(gate.path),hooks=hooks,emit=emit,lane=lane,
                    scope=scope_for(lane,block['seed'],w),wave_index=w,initial_memory=bank)
                bank=_read_memory_tree(result['memory_dir']);results.append(result)
                frozen=freeze_bank(result['memory_dir'],ar/'checkpoints'/f'wave_{w:03d}')
                if repair:
                    from .checkpoints import publish
                    publish(ar,w,len(assignments),frozen)
                if w in plan['checkpoints']:assess(arm,frozen)
                if _read_memory_tree(result['memory_dir'])!=bank:raise RuntimeError('Assessment changed training memory')
                emit('WAVE_BOUNDARY',block=block['id'],arm=arm,wave=w,bank_files=len(bank),
                     sync_next_wave_receives_completed_bank=True)
            if first_wave==3:
                assess(arm,initial)
            arm_result=dict(utc=utc(),status='interrupted' if assessment_interruptions else 'complete',
                            waves=results,assessment_interruptions=assessment_interruptions)
            if repair:
                arm_result.update(scope='late_supplement',original_scientific_complete=False)
        else:
            _courses(root,plan)
            if not repair and any(not ((root/'arms'/a/'RESULT.json').is_file() or continuation.retained_arm(root,a)) for a in p.ARMS):
                raise RuntimeError('All arms must complete before terminal empty exam')
            assess('empty',root/'empty_memory')
        # A stage is not complete while it owns a snapshot, volume or guest.
        factory.close();closed=True
        elapsed=time.monotonic()-started
        if arm_result is not None:
            arm_result['wall_seconds']=elapsed;claim(root/'arms'/arm/'RESULT.json',arm_result)
        if stage in {'curriculum','empty'}:
            cost=root/'SHARED_COST.json';previous=json.loads(cost.read_text()) if cost.exists() else {}
            shared_seconds=previous.get('shared_wall_seconds',0)+elapsed
            save(cost,dict(utc=utc(),shared_wall_seconds=shared_seconds))
        if stage=='empty':
            partial=bool(assessment_interruptions) or any((json.loads((root/'arms'/a/'RESULT.json').read_text()).get('status')!='complete') for a in p.ARMS if (root/'arms'/a/'RESULT.json').is_file())
            claim(root/'COMPLETE.json',dict(utc=utc(),status='supplement_exam_covered' if repair else 'terminal_with_interruption' if partial else 'terminal_with_retained_stages' if any(continuation.retained_arm(root,a) for a in p.ARMS) else 'complete',course_lock_sha256=sha(root/'CURRICULUM_LOCK.json'),does_not_change_original_completeness=bool(repair)))
        result=dict(utc=utc(),stage_id=sid,block=block['id'],task=spec['task'],status='complete',
                    stage_seconds=elapsed,artifact_path=str(root),helpers_drained=True,scores_read=False,
                    scientific_complete=not assessment_interruptions and not bool(repair),
                    supplement_coverage_complete=not assessment_interruptions if repair else None,
                    assessment_interruptions=assessment_interruptions)
        claim(meta/'PUBLIC_LOCK.json',dict(utc=utc(),scores_read=False,helpers_drained=True,
            locks={str(x.relative_to(output)):sha(x) for x in root.rglob('*LOCK.json') if x.is_file()}))
        claim(meta/'RESULT.json',result)
        return result
    except BaseException as exc:
        record=dict(utc=utc(),stage_id=sid,block=block['id'],status='interrupted',
            error=type(exc).__name__,detail=str(exc)[:1500],request_outcome=getattr(exc,'outcome',None),scores_read=False)
        claim(meta/'INTERRUPTION.json',record)
        if not (meta/'PUBLIC_LOCK.json').exists():claim(meta/'PUBLIC_LOCK.json',dict(record,helpers_drained=False))
        raise
    finally:
        try:
            if not closed:factory.close()
        finally:install_transport(None)

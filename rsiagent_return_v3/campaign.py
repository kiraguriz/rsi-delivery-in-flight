"""One source lineage, then twelve frozen-memory receiver positions."""
import dataclasses
import json
import time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from .bootstrap import activate,role_config
from .boundary import Fence
from .grading import grade
from .learning import train
from .protocol import TARGET,manifest,positions,public_task
from .records import claim,save,tree,utc
from .transport import request_scope,InfrastructureFailure

def evaluate(factory,output,position,memory_root,memory_volume):
    activate()
    from core.loop import run_with_resume
    from core.actor import build_system
    from core.trace import ArtifactSink
    from explore.charter import memory_preamble
    from explore.practice_loop import _read_memory_tree,_listing
    root=Path(output)/'positions'/position['id']
    claim(root/'START.json',dict(utc=utc(),position=position))
    task=public_task(TARGET)
    vm=None
    sessions={};start=time.monotonic()
    try:
        vm=factory.create(task['image'],role='target',memory_volume=memory_volume)
        original_memory=tree(memory_root)
        memory=_read_memory_tree(str(memory_root)) if position['arm']=='memory' else {}
        cfg=role_config('target',memory_dir=str(memory_root) if memory else '')
        sink=ArtifactSink(str(root/'actor'))
        with request_scope('receiver',position['id'],position['seed']):
            try:
                result,history=run_with_resume(task['instruction'],vm,cfg,sink,
                    opening_extra=memory_preamble(_listing(memory)),verifier_sessions=sessions,
                    ask_user=lambda q:'All public task inputs are available in this environment. No extra hints are available.')
            finally:
                for session in sessions.values():session.close_executor()
        sink.save_transcript(build_system(cfg),history)
        sink.save_result(dataclasses.asdict(result))
        if result.status not in {'done','evolve'} or result.verifier_route not in {'HANDOFF','EVOLVE'}:
            raise InfrastructureFailure('Receiver stopped without a grounded semantic verdict')
        if tree(memory_root)!=original_memory:
            raise InfrastructureFailure('Frozen host memory changed')
        public=dict(utc=utc(),position=position,actor_status=result.status,
            verifier_route=result.verifier_route,verifier_report_sha256=None,
            public_artifacts=tree(root/'actor'),source_memory_freeze=original_memory,
            attached_memory=original_memory if position['arm']=='memory' else {},
            active_wall_seconds=time.monotonic()-start,
            official_score_read=False,experience_updates_allowed=False)
        import hashlib
        public['verifier_report_sha256']=hashlib.sha256(result.verifier_report.encode()).hexdigest()
        claim(root/'PUBLIC_LOCK.json',public)
        score=grade(vm,TARGET,root/'grading',root/'PUBLIC_LOCK.json')
        record=dict(position=position,state='scored',score=score,
                    active_wall_seconds=public['active_wall_seconds'])
        claim(root/'RESULT.json',record)
        return record
    except Exception as exc:
        if not (root/'PUBLIC_LOCK.json').exists():
            claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),position=position,state='infrastructure_interruption',
                  exception=type(exc).__name__,detail=str(exc),public_artifacts=tree(root/'actor'),
                  official_score_read=False))
        claim(root/'INTERRUPTION.json',dict(utc=utc(),exception=type(exc).__name__,detail=str(exc)))
        raise
    finally:
        if vm is not None:vm.close()

def run(factory,backend,output,*,train_fn=train,evaluate_fn=evaluate):
    output=Path(output)
    claim(output/'CAMPAIGN.json',dict(utc=utc(),protocol=manifest()))
    fence=Fence.prepare(output/'PUBLIC_FENCE.json')
    if train_fn is train:
        from .protocol import HERE
        memory_root,learning=train_fn(factory,output/'source',fence,continuation=HERE/'CONTINUATION.json')
    else:
        memory_root,learning=train_fn(factory,output/'source',fence)
    # No source grade is used for continuing or choosing memory. The original
    # task served as learning exposure; receiver scores establish transfer.
    # An intentionally empty learned bank is a valid negative method outcome.
    # Do not discard it or select another source based on this new observation.
    learning=dict(learning,empty_memory=not bool(tree(memory_root)))
    target=public_task(TARGET)
    from explore.practice_loop import _read_memory_tree
    volumes={arm:factory.memory_volume(target['image'],_read_memory_tree(str(memory_root)) if arm=='memory' else {})
             for arm in ('none','memory')}
    rows=[]
    # Two actors leave two resource slots for their independent Verifier clones.
    # Within each pair the two conditions run concurrently; six prospective pairs.
    with ThreadPoolExecutor(max_workers=2) as pool:
        schedule=positions()
        for index in range(0,len(schedule),2):
            pair=schedule[index:index+2]
            futures=[pool.submit(evaluate_fn,factory,output,p,memory_root,volumes[p['arm']]) for p in pair]
            errors=[]
            for future in as_completed(futures):
                try:rows.append(future.result())
                except Exception as exc:errors.append(str(exc));backend.fatal.set()
            save(output/'STATUS.json',dict(stage='receiver',positions=rows,errors=errors,utc=utc()))
            if errors:raise InfrastructureFailure('; '.join(errors))
    from .analyze import analyze
    analysis=analyze(output)
    report=dict(utc=utc(),stage='complete',learning=learning,positions=rows,
                cost_analysis=analysis,causal_claim='exploratory single-source, single-receiver pilot')
    claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),positions={p['position']['id']:tree(output/'positions'/p['position']['id']/'actor') for p in rows}))
    claim(output/'REPORT.json',report)
    return report

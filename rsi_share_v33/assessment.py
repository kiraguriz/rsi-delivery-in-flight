"""Fresh original-task examinations; no curriculum, memory writes or score feedback."""
import dataclasses
import json
from pathlib import Path
import time
from rsiagent_return_v3.records import claim,tree,sha,utc
from rsiagent_return_v3.transport import InfrastructureFailure
from . import protocol as p,lanes,tb2
from .memory import memory_preamble
from .client import KnownIncompleteAssessment


def evaluate(factory,root,position,bank,lane,*,grader=tb2.grade,guard=lambda:None):
    from core.actor import build_system
    from core.loop import run_with_resume
    from core.trace import ArtifactSink
    from explore.practice_loop import _listing,_read_memory_tree
    root=Path(root);before=tree(bank);memory=_read_memory_tree(str(bank))
    claim(root/'START.json',dict(utc=utc(),position=position,bank_manifest=before))
    vm=None;sessions={};start=time.monotonic()
    try:
        guard();volume=factory.memory_volume(p.IMAGE,memory)
        vm=factory.create(p.IMAGE,role='target',memory_volume=volume)
        cfg=p.role_config('target',memory_dir=str(bank) if memory else '')
        sink=ArtifactSink(str(root/'actor'))
        with lanes.scope(lane,'assessment',position['id'],position['seed']):
            try:
                result,history=run_with_resume(p.public_task()['instruction'],vm,cfg,sink,
                    opening_extra=memory_preamble(_listing(memory)),verifier_sessions=sessions,
                    ask_user=lambda q:'All public task inputs are available; no extra hints.')
            finally:
                for session in sessions.values():session.close_executor()
        sink.save_transcript(build_system(cfg),history);sink.save_result(dataclasses.asdict(result))
        if tree(bank)!=before:raise RuntimeError('Assessment modified frozen host memory')
        # A fresh assessment must not generate training episodes or memory.
        public=dict(utc=utc(),position=position,actor_status=result.status,
          verifier_route=result.verifier_route,attached_memory=before,public_artifacts=tree(root/'actor'),
          official_score_read=False,experience_updates_allowed=False,active_wall_seconds=time.monotonic()-start)
        if getattr(factory,'preserve_grade_candidates',False):
            from .public_observation import collect
            claim(root/'PUBLIC_DELIVERY_OBSERVATIONS.json',collect(root/'actor',bank))
            public['public_delivery_observation_sha256']=sha(root/'PUBLIC_DELIVERY_OBSERVATIONS.json')
        claim(root/'PUBLIC_LOCK.json',public)
        candidate=None
        if getattr(factory,'preserve_grade_candidates',False):
            from .grade_candidate import pin
            candidate=pin(vm,root,root/'PUBLIC_LOCK.json')
        grade_recovery=None
        try:
            score=grader(vm,root/'grading',root/'PUBLIC_LOCK.json')
            initial_reward=(score.get('rewards') or {}).get('reward') if isinstance(score,dict) else None
            if type(initial_reward) not in (int,float) or initial_reward not in (0,1):
                raise InfrastructureFailure('Native grade lacks a valid binary reward; preserve candidate')
        except InfrastructureFailure as exc:
            if candidate is None:raise
            # The Actor is already locked and never run again. One grading-only
            # recovery uses its exact image after the original guest is closed.
            from .grade_candidate import grade_only
            claim(root/'GRADE_RECOVERY_START.json',dict(utc=utc(),error_type=type(exc).__name__,
                  model_calls=0,actor_replayed=False,candidate_image_id=candidate['image_id']))
            vm.close()
            recovered=grade_only(factory,root,root/'grade_only_recovery',bank,grader=grader,guard=guard)
            recovered_result=json.loads(Path(recovered['result_path']).read_text())
            score=recovered_result['score'];grade_recovery=recovered
        reward=(score.get('rewards') or {}).get('reward') if isinstance(score,dict) else None
        if type(reward) not in (int,float) or reward not in (0,1):
            raise RuntimeError('Native grade missing valid binary reward; position remains unscored')
        if tree(bank)!=before:raise RuntimeError('Grading modified frozen host memory')
        claim(root/'RESULT.json',dict(position=position,state='scored',score=score,
          actor_status=result.status,active_wall_seconds=public['active_wall_seconds'],grade_only_recovery=grade_recovery))
        if grade_recovery is not None:
            claim(root/'GRADE_CANDIDATE_RELEASED.json',dict(utc=utc(),image_tag=candidate['image_tag'],
                  image_id=candidate['image_id'],after_durable_native_result=True,
                  recovery_release_path=str(root/'grade_only_recovery/GRADE_CANDIDATE_RELEASED.json')))
        elif candidate is not None:
            from .grade_candidate import release
            release(vm,root,candidate)
        return dict(id=position['id'],state='scored',public_lock_sha256=sha(root/'PUBLIC_LOCK.json'))
    except BaseException as exc:
        data=dict(utc=utc(),position=position,state='interrupted',error=type(exc).__name__,detail=str(exc)[:1500],
                  request_outcome=getattr(exc,'outcome',None))
        if not (root/'PUBLIC_LOCK.json').exists():claim(root/'PUBLIC_LOCK.json',dict(data,official_score_read=False))
        claim(root/'INTERRUPTION.json',data)
        if isinstance(exc, KnownIncompleteAssessment) and exc.position==position['id']:
            # Finally still closes every guest/session. There is deliberately no
            # RESULT, grade, replacement request or continuation of this exam.
            return dict(id=position['id'],state='interrupted',request_outcome=exc.outcome,
                        request_id=exc.request_id,public_lock_sha256=sha(root/'PUBLIC_LOCK.json'))
        raise
    finally:
        for session in sessions.values():session.close_executor()
        if vm is not None:vm.close()

"""Original RSIAgent Phase-2 lifecycle, adapted through its dependency hooks.

The orchestration follows upstream benchmarks/ale/learning.py (Apache-2.0).
All Actor, Verifier, Curriculum, distillation, reconciliation, diagnosis and
practice decisions run the pinned original modules. No external grade is used.
"""
from pathlib import Path
from types import SimpleNamespace
from dataclasses import asdict
import time
from .bootstrap import activate,role_config
from .protocol import SOURCE,public_task
from .records import event,claim,tree
from .transport import request_scope,InfrastructureFailure

def train(factory,root,fence,*,continuation=None):
    activate()
    from core import actor as actor_module
    from core.loop import run_with_resume
    from core.self_evolving_loop import (ActorLearning,EvolutionResult,EvolutionStatus,
        SelfEvolvingLoopHooks,SelfEvolvingStart,TargetVerdict,TargetVerification,run_self_evolving_loop)
    from core.trace import ArtifactSink
    from explore.charter import memory_preamble
    from explore.practice_loop import _atomic_install_memory,_listing,_read_memory_tree
    from explore.target_learning import _promote_learning
    from explore.unified_evolution import UnifiedCurriculumSession,evolve_until_ready

    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    source=public_task(SOURCE)
    hooks=fence.hooks()
    curriculum=UnifiedCurriculumSession()
    active_memory=root/'memory'
    updates=0
    cycles=[]
    resumed=None;resume_boundary=None;prior_wall=0
    if continuation is not None:
        from .continuation import restore
        resumed,resume_boundary=restore(continuation,root,curriculum)
        updates=1
        cycles=[dict(cycle=1,status=resumed['target_status'],predecessor=True)]
        prior_wall=resumed['prior_wall_seconds']
    else:
        _atomic_install_memory(str(active_memory),{})

    def emit(kind,**payload):event(root/'EVENTS.jsonl',kind,**payload)

    def fresh_environment(direction,cycle):
        vm=factory.create(source['image'],role='source')
        return SimpleNamespace(vm=vm,cycle=cycle)

    def work(actor,sessions,environment,direction):
        _atomic_install_memory(str(active_memory),actor.memory)
        if not hooks.push_memory(environment.vm,str(active_memory)):
            raise InfrastructureFailure('Canonical source memory upload failed')
        cfg=role_config('source',memory_dir=str(active_memory) if actor.memory else '')
        sink_root=root/'target_cycles'/f'cycle_{actor.cycle:03d}'
        sink=ArtifactSink(str(sink_root)); runtime={}
        try:
            result,history=run_with_resume(direction,environment.vm,cfg,sink,
                opening_extra=memory_preamble(_listing(actor.memory)),
                verifier_sessions=sessions,runtime_state=runtime,
                ask_user=lambda q:'All available task inputs are in the public environment. No additional hints are available.')
        finally:
            for session in sessions.values():session.close_executor()
        sink.save_transcript(actor_module.build_system(cfg),history)
        sink.save_result(asdict(result))
        cycles.append(dict(cycle=actor.cycle,status=result.status))
        return SimpleNamespace(result=result,cfg=runtime.get('active_cfg') or cfg,
              history=runtime.get('active_history') or history,root=sink_root)

    def verify(sessions,environment,direction,output):
        result=output.result
        report=str(result.verifier_report or '')
        if result.status=='done' and result.verifier_route=='HANDOFF' and report.strip():
            return TargetVerification(TargetVerdict.PASS,report)
        if result.status=='evolve' and result.verifier_route=='EVOLVE' and report.strip():
            return TargetVerification(TargetVerdict.FAIL,report)
        return TargetVerification(TargetVerdict.UNVERIFIED,report or 'No committed independent verdict')

    def learn(actor,environment,direction,output,verdict,report,memory):
        nonlocal updates
        _atomic_install_memory(str(active_memory),memory)
        if not hooks.push_memory(environment.vm,str(active_memory)):
            raise InfrastructureFailure('Canonical learning memory restore failed')
        updates+=1
        episode=output.root/'terminal_learning';episode.mkdir(parents=True,exist_ok=True)
        learned,diagnosis,history=_promote_learning(hooks=hooks,vm=environment.vm,cfg=output.cfg,
            lineage=root,episode_dir=episode,experience_index=updates,before_memory=memory,
            actor_history=output.history,terminal_outcome=verdict.value,verifier_report=report,
            target=direction,audit_mode='exam',emit=emit,project_open=False,
            corpus_path=str(fence.path),memory_dir=active_memory,journal_dir=root/'memory_journal',
            experience_kind='tb2-source-'+verdict.value.lower(),
            target_visible_inputs=('/app/weights.pt','/app/dataset.pt'))
        return ActorLearning(learned,diagnosis)

    def evolve(direction,verdict,report,diagnosis,memory,index):
        nonlocal resume_boundary
        boundary=resume_boundary
        resume_boundary=None
        vm=factory.create(source['image'],role='practice')
        try:
            result=evolve_until_ready(vm,str(root/'evolution_cycles'/f'cycle_{index:03d}'),
                direction,report,diagnosis,memory,role_config('actor'),role_config('verifier'),
                role_config('curriculum'),role_config('memory'),corpus_path=str(fence.path),
                trigger_authority='phase2_outcome_protocol',triggering_outcome=verdict.value,
                agentic_verifier_cfg=role_config('source'),
                target_visible_inputs=('/app/weights.pt','/app/dataset.pt'),hooks=hooks,
                session=curriculum,event_sink=emit,resume_boundary=boundary)
        finally:vm.close()
        if result.status not in {'ready_for_retry','stalled'}:
            raise InfrastructureFailure('Practice ended without semantic completion: '+result.status+': '+result.reason)
        return EvolutionResult(EvolutionStatus.READY_FOR_RETRY if result.status=='ready_for_retry'
             else EvolutionStatus.STALLED,_read_memory_tree(result.memory_dir),result.projects,result.reason)

    loop_hooks=SelfEvolvingLoopHooks(fresh_target_environment=fresh_environment,
        fresh_target_verifier=lambda *args:{},
        fresh_target_actor=lambda memory,cycle:SimpleNamespace(memory=dict(memory),cycle=cycle),
        actor_work=work,verifier_verify=verify,actor_learn=learn,evolve=evolve,
        learn_on_pass=True,curriculum_after_pass=True,
        release_target_environment=lambda environment:environment.vm.close(),
        on_event=lambda kind,payload:emit(kind,**payload))
    with request_scope('source','source-learning',2026102601):
        if resumed is None:
            result=run_self_evolving_loop(source['instruction'],{},loop_hooks)
        else:
            trigger=resumed['trigger']
            evolved=evolve(source['instruction'],TargetVerdict(trigger['verifier_outcome']),
                trigger['verifier_report'],trigger['actor_learning_diagnosis'],resumed['memory'],1)
            start=SelfEvolvingStart(target_cycles=1,evolutions=1,practice_projects=evolved.projects,
                final_after_stall=evolved.status is EvolutionStatus.STALLED)
            result=run_self_evolving_loop(source['instruction'],evolved.memory,loop_hooks,start=start)
    try:
        if result.verifier_verdict is TargetVerdict.UNVERIFIED:
            raise InfrastructureFailure('Source ended without semantic verdict')
        frozen=root/'memory_frozen'
        _atomic_install_memory(str(frozen),result.memory)
        fence.audit_memory(result.memory,str(fence.path),str(root/'audit_rejects.jsonl'))
        record=dict(status=result.termination,verifier_verdict=result.verifier_verdict.value,
              target_cycles=result.target_cycles,practice_projects=result.practice_projects,
              learning_updates=updates,memory_files=tree(frozen),official_grader_calls=0,
              source_learning_wall_seconds=prior_wall+time.monotonic()-started,
              prior_source_wall_seconds=prior_wall,
              original_framework_phase='phase2',phase1_broad_pretraining=False,cycles=cycles)
        claim(root/'MEMORY_FREEZE.json',record)
        return frozen,record
    finally:result.environment.vm.close()

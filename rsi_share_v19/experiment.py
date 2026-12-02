"""Fixed-memory, interleaved budget comparison. No scores guide admission."""
import dataclasses
import json
from pathlib import Path
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

from rsiagent_return_v3.bootstrap import activate
activate()
from rsiagent_return_v3.records import claim, save, sha, tree, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from rsi_share_v17 import tb2, fence
from . import protocol as p, transport


def evaluate(factory, output, row, material, volume, backend, guard):
    from core.actor import build_system
    from core.loop import run_with_resume
    from core.trace import ArtifactSink
    from explore.charter import memory_preamble
    from explore.practice_loop import _listing, _read_memory_tree
    root=Path(output)/'positions'/row['id']
    claim(root/'START.json',dict(utc=utc(),position=row))
    vm=None; sessions={}; started=time.monotonic()
    try:
        guard()
        vm=factory.create(p_task()['image'],role='target',memory_volume=volume)
        cfg=p.role_config(row['cap_seconds'],material['root'] or '')
        memory=_read_memory_tree(material['root']) if material['root'] else {}
        before=tree(material['root']) if material['root'] else {}
        sink=ArtifactSink(str(root/'actor'))
        with transport.position(backend,row['id'],row['seed']):
            try:
                result,history=run_with_resume(p_task()['instruction'],vm,cfg,sink,
                    opening_extra=memory_preamble(_listing(memory)),verifier_sessions=sessions,
                    ask_user=lambda q:'All public task inputs are available. No extra hints are available.')
            finally:
                for session in sessions.values():session.close_executor()
        sink.save_transcript(build_system(cfg),history)
        sink.save_result(dataclasses.asdict(result))
        if material['root'] and tree(material['root'])!=before:
            raise InfrastructureFailure('Frozen memory changed')
        public=dict(utc=utc(),position=row,actor_status=result.status,
                    verifier_route=result.verifier_route,active_wall_seconds=time.monotonic()-started,
                    attached_memory=before,official_score_read=False,
                    verifier_report_sha256=__import__('hashlib').sha256((result.verifier_report or '').encode()).hexdigest(),
                    public_artifacts=tree(root/'actor'))
        claim(root/'PUBLIC_LOCK.json',public)
        score=tb2.grade(vm,root/'grading',root/'PUBLIC_LOCK.json')
        claim(root/'RESULT.json',dict(utc=utc(),state='scored',position=row,score=score,
            actor_status=result.status,active_wall_seconds=public['active_wall_seconds']))
        return dict(id=row['id'],state='scored',cap_seconds=row['cap_seconds'])
    except BaseException as exc:
        # A terminal, metered truncation is a known result, not an unknown
        # request. Never execute its partial action or replay it. Grade only the
        # already-existing candidate, after a separate public commitment.
        if isinstance(exc,transport.CPAError) and exc.outcome=='known_unusable_response' and vm is not None:
            raw=root/'transport/requests'/str(exc.request_id)/'RECEIPT.json'
            response=json.loads(raw.read_text()) if raw.exists() else {}
            reason=(response.get('incomplete_details') or {}).get('reason')
            if (str(response.get('model','')).startswith(p.PROFILE.model_prefix)
                    and response.get('status')=='incomplete' and reason in {'max_messages','max_output_tokens'}):
                claim(root/'PUBLIC_LOCK.json',dict(utc=utc(),position=row,actor_status='known_provider_truncation',
                    incomplete_reason=reason,official_score_read=False,public_artifacts=tree(root/'actor')))
                score=tb2.grade(vm,root/'grading',root/'PUBLIC_LOCK.json')
                claim(root/'RESULT.json',dict(utc=utc(),state='scored',position=row,score=score,
                    actor_status='known_provider_truncation',incomplete_reason=reason,
                    active_wall_seconds=time.monotonic()-started))
                return dict(id=row['id'],state='scored',cap_seconds=row['cap_seconds'],known_truncation=reason)
        error=dict(utc=utc(),position=row,state='interrupted',error=type(exc).__name__,detail=str(exc)[:2000])
        if not (root/'PUBLIC_LOCK.json').exists():
            claim(root/'PUBLIC_LOCK.json',dict(error,official_score_read=False))
        claim(root/'INTERRUPTION.json',error)
        return dict(id=row['id'],state='interrupted',cap_seconds=row['cap_seconds'],error=type(exc).__name__)
    finally:
        backend.request_drain()
        backend.drain(budget=5)
        if vm:vm.close()


def p_task():
    from rsi_share_v17.protocol import public_task
    return public_task()


def final_report(output, plan, states, origin):
    output=Path(output)
    groups={str(cap):dict(started=0,scored=0,success=0,interrupted=0,at_cap=0,tokens=0,model_estimate_usd=0.0,
                          requests=0,seconds=[],compactions=0,risk_reserved_tokens=0,risk_reserved_usd=0.0,
                          unknown_or_missing_usage=0,known_truncations=0) for cap in p.CAPS}
    details=[]
    for row in plan['positions']:
        root=output/'positions'/row['id'];g=groups[str(row['cap_seconds'])]
        if not (root/'START.json').exists():continue
        g['started']+=1
        detail=dict(position=row,state=states.get(row['id'],{}).get('state','interrupted'))
        result=root/'RESULT.json'
        if result.exists():
            data=json.loads(result.read_text());success=(data['score'].get('rewards') or {}).get('reward')==1
            g['scored']+=1;g['success']+=int(success);g['at_cap']+=data['actor_status']=='safety_ceiling'
            g['known_truncations']+=data['actor_status']=='known_provider_truncation'
            g['seconds'].append(data['active_wall_seconds']);detail.update(success=success,actor_status=data['actor_status'])
        else:g['interrupted']+=1
        for f in (root/'transport/requests').glob('*/CLIENT_RECEIPT.json'):
            receipt=json.loads(f.read_text());u=receipt.get('normalized_usage') or {}
            g['requests']+=1;g['tokens']+=(u.get('input') or 0)+(u.get('output') or 0)
            g['model_estimate_usd']+=(receipt.get('cost') or {}).get('amount') or 0
            if not u:
                http=receipt.get('http_status') or 0
                rejected=receipt.get('provably_not_sent') or (400<=http<500 and http not in {408,409})
                if not rejected:
                    g['risk_reserved_tokens']+=receipt.get('reservation_tokens',0)
                    g['risk_reserved_usd']+=receipt.get('reservation_usd',0)
                    g['unknown_or_missing_usage']+=1
        f=root/'transport/COMPACTIONS.jsonl'
        if f.exists():g['compactions']+=sum(json.loads(line).get('kind')=='client_summary_replaced' for line in f.open())
        details.append(detail)
    for g in groups.values():
        g['confirmed_success_per_started']=g['success']/g['started'] if g['started'] else None
        g['success_per_scored']=g['success']/g['scored'] if g['scored'] else None
        g['unknown_upper_success_per_started']=(g['success']+g['interrupted'])/g['started'] if g['started'] else None
    return dict(utc=utc(),runner=p.RUNNER,stage='finished' if not any(g['interrupted'] for g in groups.values()) else 'stopped_requires_review',
                origin=origin,ended=time.time(),seconds=time.time()-origin,groups=groups,details=details,
                planned=len(plan['positions']),started=sum(g['started'] for g in groups.values()),
                selected_old_blocks=plan['selected'],exploratory_selection=True,
                primary='success rate; token/time descriptive only',cash_status='unknown subscription charge; model-price estimates only')


def run(factory, output, approval, control):
    from llm.client import install_transport
    from explore.practice_loop import _read_memory_tree
    plan=json.loads((p.HERE/'PLAN.json').read_text());output=Path(output)
    origin=time.time();deadline=origin+p.WORK_SECONDS;admission=origin+p.ADMISSION_SECONDS
    claim(output/'EXPERIMENT.json',dict(utc=utc(),origin=origin,work_deadline=deadline,
        admission_deadline=admission,plan_sha256=sha(p.HERE/'PLAN.json'),authorization=p.AUTHORIZATION))
    stop=threading.Event();states={};backends={};volumes={}
    def guard():
        control.guard()
        if stop.is_set() or time.time()>=deadline:raise InfrastructureFailure('Experiment stop/budget reached before new model call')
    for key,material in plan['materials'].items():
        volumes[key]=factory.memory_volume(p_task()['image'],_read_memory_tree(material['root'])) if material['root'] else None
    def stopping(*args):
        stop.set()
        for backend in list(backends.values()):backend.request_drain()
    control.on_stop=stopping
    install_transport(transport.dispatch)
    pending={};cursor=0
    def record():
        save(output/'STATUS.json',dict(utc=utc(),stage='running' if not stop.is_set() else 'draining',origin=origin,
            deadline=deadline,admission_deadline=admission,planned=len(plan['positions']),started=cursor,
            completed=len(states),active=[r['id'] for r in pending.values()],positions=states,
            scores_read=False))
    try:
        with ThreadPoolExecutor(max_workers=p.WORKERS) as pool:
            while pending or (cursor<len(plan['positions']) and not stop.is_set() and time.time()<admission):
                while len(pending)<p.WORKERS and cursor<len(plan['positions']) and not stop.is_set() and time.time()<admission:
                    row=plan['positions'][cursor];cursor+=1
                    backend=transport.Backend(output/'positions'/row['id']/'transport',run_id=approval['run_id'],
                        **p.LIMITS,guard=guard,lane=row['id'])
                    backends[row['id']]=backend
                    future=pool.submit(evaluate,factory,output,row,plan['materials'][row['material']],
                                       volumes[row['material']],backend,guard)
                    pending[future]=row
                record()
                if not pending:break
                done,_=wait(pending,timeout=2,return_when=FIRST_COMPLETED)
                for future in done:
                    row=pending.pop(future)
                    try:state=future.result()
                    except BaseException as exc:state=dict(id=row['id'],state='interrupted',error=type(exc).__name__)
                    states[row['id']]=state
                    if state['state']!='scored':stopping()
                if control.poll() or time.time()>=deadline:stopping()
        record()
        claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),position_locks={str(x.relative_to(output)):sha(x)
            for x in output.glob('positions/*/PUBLIC_LOCK.json')},scores_read=False))
        report=final_report(output,plan,states,origin)
        claim(output/'REPORT.json',report)
        return report
    finally:
        stopping();install_transport(None)

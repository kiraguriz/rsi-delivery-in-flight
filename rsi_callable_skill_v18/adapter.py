"""Twelve prospective positions under one signed whole-window admission."""
import asyncio
import importlib
import json
import os
from pathlib import Path
from rsiagent_return_v3.adapter import verify_inherited_lock
from rsiagent_return_v3.records import claim, tree, utc
from .protocol import HERE, manifest
from .prepare import verify_files

CORE='shared_nrp_v1_32'

def stop_record(exc,control):
    stopped=control.poll();request=getattr(control,'request',None) if stopped else None
    reason=request.get('reason') if isinstance(request,dict) else None
    user=reason in {'user_requested_closeout','user_requested_stop'}
    from .campaign import NORMAL_DEADLINE_REASONS
    normal=type(exc).__name__=='BudgetExpired' or (type(exc).__name__=='StopRequested' and reason in NORMAL_DEADLINE_REASONS)
    return dict(utc=utc(),stage='user_requested_closeout' if user else 'budget_stopped' if normal else 'stopped_requires_review',
        error=type(exc).__name__,detail=str(exc),stop_reason=reason,user_requested_stop=user)

def preflight(approval):
    from .prepare import check
    from codex_runner_router_v29.enroll import read_authorization
    frozen=json.loads((HERE/'FREEZE.json').read_text());verify_files(frozen['files'])
    read_authorization(frozen['files'])
    from .continuation import verify
    verify(approval.get('continuation'),require_state=True)
    protocol=manifest()
    if frozen['protocol']!=protocol: raise RuntimeError('Protocol changed after freeze')
    for key in ('budget_mode','budget','run_id','output','input_cap','output_cap','provider_profile','effective_provider_profile','campaign_limits','pricing_overlay'):
        if approval.get(key)!=protocol[key]: raise RuntimeError('Changed frozen envelope: '+key)
    if approval.get('technical_only') is not False or approval.get('model_route')!='direct_provider':
        raise RuntimeError('Only the fixed twelve-position experiment is admitted')
    if approval.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('Direct provider route missing')
    from .protocol import BUDGET_PATH
    expected_budget=BUDGET_PATH
    if approval.get('budget_path')!=str(expected_budget):
        raise RuntimeError('All attempts must share one durable budget origin')
    importlib.import_module(CORE+'.model_route').check(approval)
    return check()

async def run(approval_path):
    a=json.loads(Path(approval_path).read_text());preflight(a)
    from .boundary import install
    install()
    from rsiagent_return_v3.transport import estimator
    from .runtime import Backend
    from .model import profile
    from .budget import Budget
    from .bounded_vm import BoundedFactory
    from .input_counter import InputCounter
    from model_providers_v2 import load_key
    from .absolute_http import AbsoluteClient
    if (os.environ.get('SHARED_NRP_RUN_ID'),os.environ.get('SHARED_NRP_SESSION'))!=(a['run_id'],a['session_id']):
        raise RuntimeError('Sole shared manager admission required')
    verify_inherited_lock()
    resources=importlib.import_module(CORE+'.resources').Resources(a['resources_db'],a['session_id'])
    if any(r['route']=='opus' for r in resources.snapshot()['runs']):
        raise RuntimeError('Opus whole-window completion required')
    output=Path(a['output']);provider=profile()
    Control=importlib.import_module(CORE+'.shutdown').StopControl
    control=Control(output,session_id=a['session_id'],run_id=a['run_id'])
    budget=Budget(a['budget_path'],provider)
    from .continuation import verify
    verify(a.get('continuation'),require_state=True)  # original preflight/clock are immutable
    client=AbsoluteClient(provider.base_url,load_key(provider))
    backend=Backend(client,estimator(),output,profile=provider,guard=control.guard,budget=budget,
        compact_deadline_seconds=120,drain_seconds=120,
        failure_callback=lambda record:None)
    backend.input_counter=InputCounter(client,budget,output,guard=backend.admission_guard,deadline_seconds=60)
    backend.control=control
    backend.continuation_required=True
    control.on_stop=backend.request_drain
    def guard():
        control.guard()
        if backend.fatal.is_set(): raise RuntimeError('Infrastructure outcome requires reconciliation')
    factory=BoundedFactory(resources,a['run_id'],output,budget=budget,guard=guard)
    await control.start();control.ready(route='codex')
    claim(output/'CAMPAIGN_CLAIM.json',dict(utc=utc(),run_id=a['run_id'],session=a['session_id']))
    failed=False;drained=dict(drained=False,unsettled=[])
    try:
        backend.install()
        claim(output/'CONTINUATION_PREFLIGHT.json',dict(utc=utc(),original_preflight_reused=True,new_fixture_calls=0,model_calls=0,origin=budget.snapshot()['origin']))
        from .campaign import run as campaign_run
        await asyncio.to_thread(campaign_run,factory,backend,output)
    except Exception as exc:
        failed=True;record=stop_record(exc,control)
        claim(output/'STOP_RECORD.json',record)
        if not (output/'PUBLIC_LOCK.json').exists():
            claim(output/'PUBLIC_LOCK.json',dict(**record,position_artifacts={p.parent.name:tree(p.parent/'sharing')
                for p in (output/'positions').glob('*/PUBLIC_LOCK.json')}))
        if not (output/'REPORT.json').exists(): claim(output/'REPORT.json',record)
    finally:
        try:
            drained=await asyncio.to_thread(backend.drain,'adapter exit')
            if not drained['drained']: claim(output/'DRAIN_REQUIRES_REVIEW.json',drained)
            else: await asyncio.to_thread(factory.close)
            # Analysis reads scores only after every started Actor has stopped and
            # committed a public lock; infrastructure unknowns remain unscored.
            claim(output/'BUDGET_FINAL.json',budget.snapshot())
            from .analyze import analyze
            try: await asyncio.to_thread(analyze,output)
            except Exception as exc:
                failed=True;claim(output/'ANALYSIS_FAILURE.json',dict(error=type(exc).__name__,detail=str(exc)))
        finally:
            if control.poll() and drained['drained']:
                control.ack(public_locks=[output/'PUBLIC_LOCK.json'],reports=[output/'REPORT.json'],
                    drained=backend.capacity.count==0,positions={},score_policy='Native after durable public lock')
            backend.close();await control.close()
            from llm.client import install_transport
            install_transport(None)
    return 1 if failed else 0

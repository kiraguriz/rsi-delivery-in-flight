"""Default-closed core43 entry. Import/preflight never register or send requests."""
import asyncio
import importlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.prepare import verify_files
from rsi_share_v17.adapter import verify_inherited_lock
from . import protocol as p
RUNNER=p.RUNNER
RUN_ID=re.compile(r'opus-sup[0-9]{1,3}')
BUDGET=dict(requests=None,input_tokens=None,output_tokens=None,wall_seconds=None)


def manifest():
    return dict(schema='rsi-textual-continuous-manifest/1',runner=p.RUNNER,core=p.CORE,plan=p.load_plan(),
      provider_profile=dict(path=p.PROFILE.path,sha256=p.PROFILE.sha256),container_limit=6,actor_parallel=4,actor_parallel_per_flow=2,flow_parallel=2,api_inflight_cap=4,
      memory_parallel=1,container_memory_mb=2048,verifier_boundary='v17-retained-service-readonly-snapshot',
      memory_path='/home/user/.memory',client_summary='v19-public-only',method='textual-memory-only',
      memory_writer_uncommitted_sibling_notes_visible=False)


def shared_room():
    path=Path(p.PROFILE.raw['budget']['ledger_file'])
    if not path.exists():return p.PROFILE.raw['budget']['ceiling_usd']
    db=sqlite3.connect(f'file:{path}?mode=ro',uri=True)
    try:used=db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) FROM calls').fetchone()[0]
    finally:db.close()
    return p.PROFILE.raw['budget']['ceiling_usd']-used


def preflight(a):
    plan=p.load_plan()
    if a.get('authorized') is not True or a.get('final_user_approval') is not True:
        raise RuntimeError('Final explicit user approval is required; a template cannot run')
    if (a.get('route'),a.get('scope'),a.get('opus_runner'),a.get('core_package'))!=(
            'opus','shared_opus_run_once',p.RUNNER,p.CORE):raise RuntimeError('Wrong coordinator/route scope')
    if not RUN_ID.fullmatch(a.get('run_id','')) or Path(a.get('output',''))!=p.BASE/a['run_id']:
        raise RuntimeError('Fresh continuous-experiment run identity required')
    if a.get('container_limit')!=6 or a.get('api_inflight_cap')!=4 or a.get('six_container_memory_overcommit_authorized') is not True:
        raise RuntimeError('Explicit six-container working-set envelope required')
    from . import supplement
    if a.get('resume_from'):raise RuntimeError('Arbitrary resume_from is forbidden')
    retained=supplement.load(a.get('supplement') or {})
    if a.get('model_budget_run_id')!='opus-six1' or a.get('scope_root')!=str(supplement.SCOPE_ROOT):
        raise RuntimeError('Supplement must attach to the original accounting identity and one finite scope clock')
    if a.get('supplement_limits')!=retained['incremental_limits']:
        raise RuntimeError('Supplement incremental limits changed')
    supplement.budget_check(retained)
    if (a.get('retained_unknown_api_slots')!=retained['retained_unknown_api_slots']
            or a.get('api_active_capacity')!=retained['active_api_capacity']
            or a.get('retained_unknown_request_ids')!=[r['id'] for r in retained['retained_unknown_requests']]):
        raise RuntimeError('Retained unknown calls must keep full API capacity reservations')
    if a.get('cpa_limits')!=plan['limits'] or a.get('shared_ceiling_usd')!=p.PROFILE.raw['budget']['ceiling_usd']:
        raise RuntimeError('Changed complete limits or shared ceiling')
    if (a.get('shared_ceiling_increase_authorized') is not True
            or a.get('user_explicit_shared_ceiling_usd')!=20.0
            or a.get('ledger_path')!=p.PROFILE.raw['budget']['ledger_file']):
        raise RuntimeError('The proposed new shared ceiling needs explicit final approval')
    confirmation=a.get('confirmation') or {}
    if not confirmation.get('user_message') or not confirmation.get('utc'):
        raise RuntimeError('Missing final approval provenance')
    if (a.get('budget_mode'),a.get('budget'),a.get('container_memory_mb'),a.get('input_cap'),a.get('output_cap'))!=(
        'unbounded',BUDGET,2048,p.INPUT_CAP,p.OUTPUT_CAP):raise RuntimeError('Changed resource envelope')
    if a.get('model_route')!='direct_provider' or a.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('Dedicated foreground CPA route required')
    if a.get('provider_profile')!=dict(path=p.PROFILE.path,sha256=p.PROFILE.sha256):raise RuntimeError('Changed provider profile')
    frozen=json.loads((p.HERE/'FREEZE.json').read_text());verify_files(frozen['files'])
    if frozen['protocol']!=manifest():raise RuntimeError('Protocol differs from runner freeze')
    entry=a.get('entrypoint') or {}
    if entry!=dict(module=p.RUNNER+'.adapter',freeze_path=str(p.HERE/'FREEZE.json'),freeze_sha256=sha(p.HERE/'FREEZE.json')):
        raise RuntimeError('Changed immutable runner entrypoint')
    for name,digest in frozen['files'].items():
        if a.get('files',{}).get(name)!=digest:raise RuntimeError('Approval omits frozen dependency')
    activation=json.loads((p.ROOT/p.CORE/'ACTIVATION.json').read_text())
    if (a.get('session_id'),a.get('socket'),a.get('resources_db'),a.get('coordinator_freeze_sha256'))!=(
        activation['session_id'],activation['socket'],activation['resources_db'],activation['freeze_sha256']):
        raise RuntimeError('Approval is not bound to the activated sole coordinator')
    if a.get('adapter_sha256')!=sha(p.ROOT/p.CORE/'opus_adapter.py'):
        raise RuntimeError('Changed coordinator dispatch adapter')
    if sha(p.ROOT/p.CORE/'FREEZE.json')!=activation['freeze_sha256']:
        raise RuntimeError('Coordinator activation freeze mismatch')
    if shared_room()<retained['incremental_limits']['model_estimated_usd']:
        raise RuntimeError('Insufficient shared ledger room for the finite supplement, including historical risk')
    return dict(passed=True,runner=p.RUNNER,model_calls=0,container_calls=0,ledger_mutations=0,
                frozen_files=len(frozen['files']))


def deadlines(start,plan):
    work=start+plan['limits']['max_seconds']
    return dict(started_unix=start,work_deadline=work,cleanup_deadline=work+plan['cleanup_seconds'])


async def run(approval_path):
    draft=json.loads(Path(approval_path).read_text())
    if draft.get('supplement'):
        from .supplement import run as run_supplement
        return await run_supplement(approval_path)
    a=json.loads(Path(approval_path).read_text());preflight(a)
    if (os.environ.get('SHARED_NRP_RUN_ID'),os.environ.get('SHARED_NRP_SESSION'))!=(a['run_id'],a['session_id']):
        raise RuntimeError('Sole coordinator admission required')
    verify_inherited_lock()
    from . import tb2,transport,runtime_preflight,aggregate,campaign,mechanism,continuation
    from .client import Client
    Resources=importlib.import_module(p.CORE+'.resources').Resources
    Control=importlib.import_module(p.CORE+'.shutdown').StopControl
    resources=Resources(a['resources_db'],a['session_id'])
    if any(r['route']=='codex' for r in resources.snapshot()['runs']):raise RuntimeError('Exclusive Opus window required')
    output=Path(a['output']);plan=p.load_plan();start=time.time();failed=False;executor=None
    retained=continuation.load(a['continuation'])
    bounds=dict(retained['original_clock'])
    control=Control(output,session_id=a['session_id'],run_id=a['run_id'])
    def guard():
        control.guard()
        if time.time()>=bounds['work_deadline']:raise RuntimeError('Original campaign work deadline reached')
        resources.guard()
    factory=tb2.PilotFactory(resources,a['run_id'],output,flow='preflight',guard=guard)
    await control.start();control.ready(route='opus')
    try:
        design_path=p.ROOT/'opus_continuous_six_20261101/design.json'
        design=json.loads(design_path.read_text())
        import hashlib
        design_hash=hashlib.sha256(json.dumps(design,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        claim(output/'CAMPAIGN_CLAIM.json',dict(utc=utc(),runner=p.RUNNER,run_id=a['run_id'],session=a['session_id'],
              final_user_approval=True,approval_path=str(Path(approval_path).resolve()),approval_sha256=sha(approval_path),
              runner_freeze_sha256=sha(p.HERE/'FREEZE.json'),design_sha256=design_hash,
              original_model_budget_run_id=a['model_budget_run_id'],continuation=a['continuation'],**bounds))
        claim(output/'CONTINUATION_BOUND.json',a['continuation'])
        checks=await asyncio.to_thread(runtime_preflight.validate,factory,output/'environment_preflight',plan,guard)
        claim(output/'ENVIRONMENT_PREFLIGHT.json',checks)
        await asyncio.to_thread(factory.close)
        await asyncio.to_thread(continuation.install_retained,output,retained)
        # Exactly one registration. Workers attach to this original identity and
        # deadline; no model call occurs until every environment check passed.
        parent_client=Client(output=output/'transport',line='opus',profile=p.PROFILE_PATH,
                             run_id=a['model_budget_run_id'],guard=guard,attach=True,**a['cpa_limits'])
        if parent_client.deadline!=retained['original_model_deadline']:
            raise RuntimeError('Attached model deadline changed')
        claim(output/'MODEL_BUDGET_BOUND.json',dict(utc=utc(),run_id=a['model_budget_run_id'],
              original_model_deadline=parent_client.deadline,profile_sha256=p.PROFILE.sha256,
              api_inflight_cap=a.get('api_active_capacity',4),api_total_inflight_cap=4,
              retained_unknown_api_slots=a.get('retained_unknown_api_slots',0),
              retained_unknown_request_ids=a.get('retained_unknown_request_ids',[]),worker_registration_allowed=False))
        executor=campaign.SpawnExecutor(output,plan,a,bounds['work_deadline'],bounds['cleanup_deadline'],guard,resources)
        control.on_stop=executor.stop
        result=await asyncio.to_thread(campaign.execute,output,plan,executor,guard,retained)
        mechanism.lock(output,plan['waves'])
        claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),locked=True,scores_read=False,
            retained_source_binding=a['continuation'],
            locks={str(x.relative_to(output)):sha(x) for x in output.rglob('*LOCK.json') if x.is_file()},
            scores_revealed_after_lock=True))
        claim(output/'REPORT.json',dict(utc=utc(),runner=p.RUNNER,scores_read=False,**result))
    except BaseException as exc:
        failed=True
        if executor:executor.stop()
        children_settled=executor is None or not any(x.is_alive() for x in executor.active)
        if children_settled and not (output/'PUBLIC_LOCK.json').exists():
            mechanism.lock(output,plan['waves'])
            claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),locked=True,interrupted=True,scores_read=False,
                retained_source_binding=a['continuation'],
                scores_revealed_after_lock=True))
        if not (output/'REPORT.json').exists():claim(output/'REPORT.json',dict(utc=utc(),stage='stopped_requires_review',
            error=type(exc).__name__,detail=str(exc)[:1500],elapsed_wall_seconds=time.time()-bounds['started_unix']))
    finally:
        try:
            await asyncio.to_thread(factory.close)
            if (output/'EXPERIMENT.json').exists() and (output/'PUBLIC_LOCK.json').exists():
                safe=await asyncio.to_thread(aggregate.build,output,plan)
                claim(output/'SAFE_AGGREGATE.json',safe)
            if control.poll() and (output/'PUBLIC_LOCK.json').exists():control.ack(public_locks=[output/'PUBLIC_LOCK.json'],reports=[output/'REPORT.json'],
                drained=not resources.snapshot()['leases'],positions={},
                score_policy='Native scores after public locks; no replay or exam writeback')
        finally:await control.close()
    return int(failed)

"""Registered direct-provider entry under the sole new coordinator."""
import asyncio
import importlib
import json
import os
from pathlib import Path

from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.prepare import verify_files
from rsi_share_v17.adapter import verify_inherited_lock
from rsi_share_v17 import tb2,fence,live_preflight
from . import protocol as p,experiment
RUNNER=p.RUNNER


def preflight(a):
    f=json.loads((p.HERE/'FREEZE.json').read_text());verify_files(f['files'])
    if a.get('authorized') is not True or a.get('opus_runner')!=p.RUNNER or a.get('run_id')!=p.RUN_ID:
        raise RuntimeError('Unapproved overnight identity')
    if a.get('budget_mode')!='unbounded' or a.get('cpa_limits')!=p.LIMITS or a.get('core_package')!=p.CORE:
        raise RuntimeError('Changed overnight limits/core')
    if a.get('provider_profile')!=dict(path=p.PROFILE.path,sha256=p.PROFILE.sha256):
        raise RuntimeError('Changed CPA profile')
    if any(a.get('files',{}).get(name)!=digest for name,digest in f['files'].items()):
        raise RuntimeError('Approval omits a frozen input')
    plan=json.loads((p.HERE/'PLAN.json').read_text())
    if len(plan['positions'])!=48 or plan['workers']!=3 or {x['block'] for x in plan['selected']}!={1,3,4}:
        raise RuntimeError('Changed task/memory selection')
    return True


async def run(path):
    a=json.loads(Path(path).read_text());preflight(a)
    if (os.environ.get('SHARED_NRP_RUN_ID'),os.environ.get('SHARED_NRP_SESSION'))!=(a['run_id'],a['session_id']):
        raise RuntimeError('Sole coordinator admission required')
    verify_inherited_lock()
    Resources=importlib.import_module(p.CORE+'.resources').Resources
    Control=importlib.import_module(p.CORE+'.shutdown').StopControl
    resources=Resources(a['resources_db'],a['session_id'])
    if any(r['route']=='codex' for r in resources.snapshot()['runs']):raise RuntimeError('Other route occupies the window')
    output=Path(a['output']);control=Control(output,session_id=a['session_id'],run_id=a['run_id'])
    factory=tb2.PilotFactory(resources,a['run_id'],output,guard=control.guard)
    fence.install_program_guard();tb2.install_guest_checks()
    await control.start();control.ready(route='opus')
    failed=False
    try:
        claim(output/'CAMPAIGN_CLAIM.json',dict(utc=utc(),runner=p.RUNNER,run_id=a['run_id'],session=a['session_id']))
        checks=await asyncio.to_thread(live_preflight.validate,factory,output/'environment_preflight')
        claim(output/'ENVIRONMENT_PREFLIGHT.json',checks)
        report=await asyncio.to_thread(experiment.run,factory,output,a,control)
        failed=report['stage']!='finished'
    except BaseException as exc:
        failed=True
        if not (output/'REPORT.json').exists():claim(output/'REPORT.json',dict(utc=utc(),stage='stopped_requires_review',error=type(exc).__name__,detail=str(exc)[:2000]))
    finally:
        try:
            await asyncio.to_thread(factory.close)
            if not (output/'PUBLIC_LOCK.json').exists():claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),interrupted=True))
            if control.poll():control.ack(public_locks=[output/'PUBLIC_LOCK.json'],reports=[output/'REPORT.json'],drained=True,
                                         positions={},score_policy='Scores read only after public lock; no unknown replay')
        finally:await control.close()
    return 1 if failed else 0

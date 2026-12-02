"""Registered, zero-container calibration; real execution only via sole core36."""
import asyncio
import importlib
import json
import os
from pathlib import Path
from rsiagent_return_v3.records import claim, utc
from rsiagent_return_v3.prepare import verify_files
from rsi_share_v17.adapter import verify_inherited_lock
from rsi_share_v19.client import Client
from rsi_share_v19.transport import Backend as Baseline
from .successor import Backend as Candidate
from . import protocol as p, model_calibration
RUNNER = p.RUNNER


def preflight(a):
    frozen=json.loads((p.HERE/'FREEZE.json').read_text()); verify_files(frozen['files'])
    if a.get('authorized') is not True or (a.get('opus_runner'),a.get('run_id'),a.get('core_package'))!=(p.RUNNER,p.RUN_ID,p.CORE):
        raise RuntimeError('Unapproved calibration identity/core')
    if a.get('budget_mode')!='unbounded' or a.get('cpa_limits')!=p.LIMITS:
        raise RuntimeError('Changed allocated calibration limits')
    if a.get('provider_profile')!=dict(path=p.PROFILE.path,sha256=p.PROFILE.sha256):
        raise RuntimeError('Changed CPA profile')
    if any(a.get('files',{}).get(name)!=digest for name,digest in frozen['files'].items()):
        raise RuntimeError('Approval omits a frozen dependency')


async def run(path):
    a=json.loads(Path(path).read_text()); preflight(a)
    if (os.environ.get('SHARED_NRP_RUN_ID'),os.environ.get('SHARED_NRP_SESSION'))!=(a['run_id'],a['session_id']):
        raise RuntimeError('Sole coordinator admission required')
    verify_inherited_lock()
    Control=importlib.import_module(p.CORE+'.shutdown').StopControl
    budget_guard=importlib.import_module('experiment_optimization_20261101.budget').guard
    output=Path(a['output']);control=Control(output,session_id=a['session_id'],run_id=a['run_id'])
    def guard():
        control.guard();budget_guard()
    class GuardedClient(Client):
        def generate(self,**kw):
            guard()
            return super().generate(**kw)
    def factory(cls):
        def make(root):
            client=GuardedClient(run_id=p.RUN_ID,line='opus',profile=p.PROFILE_PATH,output=root,**p.LIMITS)
            return cls(root,client=client,run_id=p.RUN_ID,guard=guard,**p.LIMITS)
        return make
    await control.start();control.ready(route='opus')
    failed=False
    try:
        result=await asyncio.to_thread(model_calibration.run,output/'packets',
            dict(baseline=factory(Baseline),candidate=factory(Candidate)),guard=guard)
        claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),native_score_read=False,packet_only=True))
        claim(output/'REPORT.json',dict(result,stage='finished'))
    except BaseException as exc:
        failed=True
        claim(output/'PUBLIC_LOCK.json',dict(utc=utc(),interrupted=True,native_score_read=False))
        claim(output/'REPORT.json',dict(utc=utc(),stage='stopped_requires_review',error=type(exc).__name__,detail=str(exc)[:1500]))
    finally:
        if control.poll():
            control.ack(public_locks=[output/'PUBLIC_LOCK.json'],reports=[output/'REPORT.json'],drained=True,
                        positions={},score_policy='No native scoring; unknown never replayed')
        await control.close()
    return 1 if failed else 0

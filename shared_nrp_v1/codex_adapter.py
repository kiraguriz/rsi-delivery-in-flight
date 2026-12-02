"""New execution version, same frozen scientific protocol and request budget."""
from __future__ import annotations
import argparse
import asyncio
import json
import os
from pathlib import Path
from .common import HERE,ROOT,save,sha,verify_files
from .resources import Resources
from .environment import SharedEnvironment
from .client import SharedSender

async def run(approval_path):
    from skill_sharing_v1.model_io import ModelIO
    from .codex_runner import Campaign
    from skill_sharing_v1.supervise import verify_inherited_lock
    from skill_sharing_v1.prepare import verify_freeze
    from continuous_memory_executor_v2_1_1.nrp_profile import load_carryover
    a=json.loads(Path(approval_path).read_text())
    if a.get('authorized') is not True or a.get('scope')!='shared_codex_run_once':raise RuntimeError('New execution approval required')
    if os.environ.get('SHARED_NRP_RUN_ID')!=a['run_id'] or os.environ.get('SHARED_NRP_SESSION')!=a['session_id']:
        raise RuntimeError('Coordinator registration required')
    verify_inherited_lock()
    verify_files(a['files'])
    verify_freeze(ROOT/'skill_sharing_v1/FREEZE.json')
    resources=Resources(a['resources_db'],a['session_id'])
    output=Path(a['output'])
    sender=SharedSender(a['socket'],run_id=a['run_id'],connection_nonce=a['connection_nonce'],
                        journal_path=output/'transport/shared_sender_requests.jsonl')
    status=await sender.status()
    if not status:raise RuntimeError('Coordinator unavailable')
    model=ModelIO.__new__(ModelIO)
    model._initialize(output/'transport',estimator=ModelIO.estimator(output/'assets/model'),sender=sender,ledger=load_carryover())
    def factory(task,position,runtime,image):
        return SharedEnvironment(task,position,runtime,image,resources=resources,run_id=a['run_id'])
    try:
        report=await Campaign(output,model,factory,protocol=json.loads((output/'PROTOCOL.json').read_text())).run()
        save(output/'EXECUTION_AMENDMENT.json',{'shared_session':a['session_id'],'route_request_cap':4,
             'global_request_cap':8,'memory_mb_per_container':256,'old_freeze_sha256':sha(ROOT/'skill_sharing_v1/FREEZE.json'),
             'task_and_representation_rules_unchanged':True,'budget_unchanged':True,
             'actor_admission_reserve_seconds':620,'shared_wall_time_not_independent_speedup':True})
        return 1 if report['stop_reason'] else 0
    finally:
        await model.drain(timeout=620)
        model.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--approval',required=True)
    raise SystemExit(asyncio.run(run(p.parse_args().approval)))
if __name__=='__main__':main()

"""One-time signed enrollment under the sole shared coordinator and current user authorization."""
import importlib
import json
import os
import secrets
import stat
from datetime import datetime,timezone
from pathlib import Path
from .router import ROOT,HERE,FREEZE,CONFIG,ENTRY,validate_approval
from rsiagent_return_v3.records import claim,sha,utc
from rsi_callable_skill_v18.protocol import manifest
from rsi_callable_skill_v18.prepare import verify_files

def _idle_once(cfg, *, model_route='nrp'):
    status=json.loads((Path(cfg['runtime'])/'STATUS.json').read_text())
    age=(datetime.now(timezone.utc)-datetime.fromisoformat(status['updated_utc'])).total_seconds()
    if not 0<=age<30 or status['stage'] not in {'running','enabled','enabled_idle','ready_waiting_for_authorized_run'}:
        raise RuntimeError('Sole coordinator is not freshly healthy')
    if status.get('error') or status.get('cleanup_error'):
        raise RuntimeError('Core needs review')
    if any(r['state'] in ('running','active','registered','queued','reserved','dispatched','pending') for r in status['runs'].values()):
        raise RuntimeError('Another whole-window run is active')
    resources=status.get('containers',{})
    if not {'leases','runs','containers'}<=resources.keys() or 'slots' not in status.get('request_resources',{}):
        raise RuntimeError('Incomplete resource evidence')
    if resources.get('leases') or resources.get('runs') or resources.get('containers',0):
        raise RuntimeError('Resources have not returned to zero')
    if model_route=='direct_provider':
        from .retained_nrp import prove
        status['retained_nrp_proof']=prove(cfg,status)
    elif model_route!='nrp' or status['request_resources']['slots']!=0:
        raise RuntimeError('NRP request resources have not returned to zero')
    if status['stage']!='ready_waiting_for_authorized_run' and not stat.S_ISSOCK(Path(cfg['socket']).stat().st_mode):
        raise RuntimeError('Broker socket absent')
    return status


PROOF_HEARTBEAT_RACES=frozenset((
    'STATUS changed before ledger proof',
    'Ledger changed while copying DB/WAL',
    'Ledger changed during read-only proof',
))


def idle(cfg, *, model_route='nrp'):
    """Retry only a known read-only snapshot race; every pass rechecks live state."""
    for attempt in range(4):
        try:return _idle_once(cfg,model_route=model_route)
        except RuntimeError as exc:
            if str(exc) not in PROOF_HEARTBEAT_RACES or attempt==3:raise


def read_authorization(files,policy_path=None):
    path=ROOT/'rsi_callable_skill_v18/AUTHORIZATION.json'
    if path.is_symlink() or not path.is_file() or files.get(str(path))!=sha(path):
        raise RuntimeError('Frozen exact current user authorization required')
    value=json.loads(path.read_text())
    plan=ROOT/'skill_stream12_20261030/PLAN.zh-CN.md'
    if (value.get('schema')!='skill-stream12-continuation-authorization/1'
            or value.get('run_id')!='codex-skill36'
            or value.get('continuation_authorized') is not True
            or value.get('automatic_second_round') is not False
            or value.get('budget_state')!=manifest()['budget_path']
            or not isinstance(value.get('user_message'),str) or not value['user_message'].strip()
            or value.get('plan_path')!=str(plan) or plan.is_symlink() or not plan.is_file()
            or value.get('plan_sha256')!=sha(plan) or files.get(str(plan))!=sha(plan)):
        raise RuntimeError('Authorization does not bind the exact approved first multitask round')
    root_authorization=ROOT/'skill_stream12_20261030/AUTHORIZATION_RUN36.json'
    if (not root_authorization.is_file() or root_authorization.read_bytes()!=path.read_bytes()
            or files.get(str(root_authorization))!=sha(root_authorization)):
        raise RuntimeError('Exact root authorization and route copy required')
    if value.get('positions')!=12 and value.get('planned_positions')!=12:
        raise RuntimeError('Only twelve prospective positions are authorized')
    correction=ROOT/'skill_stream12_20261030/CORRECTION_RUN36.zh-CN.md'
    if value.get('correction_path')!=str(correction) or value.get('correction_sha256')!=sha(correction) or files.get(str(correction))!=sha(correction):raise RuntimeError('Exact prospective correction required')
    if (value.get('limits')!=manifest()['campaign_limits'] or value.get('new_clock') is not False
            or value.get('automatic_additional_experiments') is not False
            or value.get('code')!={'route':'rsi_callable_skill_v18','router':'codex_runner_router_v29','core':'shared_nrp_v1_32'}
            or value.get('original_run_id')!='codex-skill35' or value.get('new_positions')!=9
            or value.get('original_budget_origin')!=1793380057.128442):
        raise RuntimeError('Authorization limits, fresh clock or exact code binding changed')
    return path,value

def enroll(handover_path,*,calibration_path=None):
    from .readiness import check
    if calibration_path is not None: raise RuntimeError('Calibration controls are forbidden in this first round')
    readiness=check(handover_path)
    if not readiness['ready']:
        raise RuntimeError('Not ready for one-time enrollment: '+readiness['reason'])
    protocol=manifest()
    handover=json.loads(Path(handover_path).read_text())
    cfg=json.loads(CONFIG.read_text())
    if handover.get('codex_window_authorized') is not True or handover.get('session_id')!=cfg['session_id']:
        raise RuntimeError('Explicit whole-window handover for this sole coordinator required')
    idle(cfg,model_route='direct_provider')
    if cfg.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('Sole coordinator has not admitted the direct-provider route')
    package=ROOT/'rsi_callable_skill_v18'
    exp_path=package/'FREEZE.json';experiment=json.loads(exp_path.read_text())
    router=json.loads(FREEZE.read_text())
    files={**router['files'],**experiment['files'],str(exp_path):sha(exp_path),str(FREEZE):sha(FREEZE)}
    verify_files(files)
    authorization_path,authorization=read_authorization(files)
    from rsi_callable_skill_v18.continuation import PLAN,verify
    verify(require_state=True)
    continuation_binding=dict(path=str(PLAN),sha256=sha(PLAN))
    output=Path(protocol['output'])
    if any((output/n).exists() for n in ('COORDINATED_START.json','CAMPAIGN_CLAIM.json')):
        raise RuntimeError('Consumed run identity; never replay')
    approval=dict(authorized=True,technical_only=False,scope='shared_codex_run_once',route='codex',run_id=protocol['run_id'],
        session_id=cfg['session_id'],socket=cfg['socket'],resources_db=cfg['resources_db'],
        container_memory_mb=2048,output=str(output),input_cap=protocol['input_cap'],output_cap=protocol['output_cap'],
        budget_mode=protocol['budget_mode'],budget=protocol['budget'],files=files,connection_nonce=secrets.token_hex(32),
        model_route='direct_provider',direct_model_provider_allowed=True,provider_profile=protocol['provider_profile'],
        effective_provider_profile=protocol['effective_provider_profile'],pricing_overlay=protocol['pricing_overlay'],
        campaign_limits=protocol['campaign_limits'],
        codex_runner='rsi_callable_skill_v18',router_sha256=sha(FREEZE),coordinator_freeze_sha256=cfg['freeze_sha256'],
        entrypoint=dict(module=ENTRY,freeze_path=str(exp_path),freeze_sha256=sha(exp_path)),
        budget_path=protocol['budget_path'],continuation=continuation_binding,
        confirmation=dict(scope='stream12_only',user_message=authorization['user_message'],
                          authorization_path=str(authorization_path),authorization_sha256=sha(authorization_path),
                          coordination_handover_sha256=sha(handover_path)))
    path=package/'LIVE_APPROVAL.json';claim(path,approval);os.chmod(path,0o600)
    validate_approval(path)
    manager=importlib.import_module('shared_nrp_v1_32.manager')
    manager.validate_run(path,{**cfg,'allowed_approvals':{**cfg.get('allowed_approvals',{}),str(path):sha(path)}})
    proof=manager.preflight_run(path,approval)
    claim(package/'POST_FREEZE_ENTRY_PREFLIGHT.json',dict(utc=utc(),**proof,approval_sha256=sha(path)))
    idle(cfg,model_route='direct_provider')
    packet=importlib.import_module('shared_nrp_v1_32.registration').enroll(CONFIG,path)
    result=dict(utc=utc(),run_id=protocol['run_id'],session_id=cfg['session_id'],packet=str(packet),
                accepted=False,note='Acceptance requires manager packet result and STATUS verification')
    claim(package/'ENROLLMENT.json',result)
    return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--handover',required=True);p.add_argument('--calibration')
    args=p.parse_args();print(json.dumps(enroll(args.handover,calibration_path=args.calibration)))

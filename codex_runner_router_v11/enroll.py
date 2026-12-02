"""One-time signed enrollment, only after Claude's explicit whole-window handover."""
import importlib
import json
import os
import secrets
import stat
from datetime import datetime,timezone
from pathlib import Path
from .router import ROOT,HERE,FREEZE,CONFIG,ENTRY,validate_approval
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.protocol import manifest
from rsiagent_return_v3.prepare import verify_files

def idle(cfg):
    status=json.loads((Path(cfg['runtime'])/'STATUS.json').read_text())
    age=(datetime.now(timezone.utc)-datetime.fromisoformat(status['updated_utc'])).total_seconds()
    if not 0<=age<30 or status['stage'] not in {'running','enabled','enabled_idle','ready_waiting_for_authorized_run'}:
        raise RuntimeError('Sole coordinator is not freshly healthy')
    if status.get('error') or status.get('cleanup_error'):
        raise RuntimeError('Core needs review')
    if any(r['state']=='running' for r in status['runs'].values()):
        raise RuntimeError('Another whole-window run is active')
    resources=status.get('containers',{})
    if not {'leases','runs','containers'}<=resources.keys() or 'slots' not in status.get('request_resources',{}):
        raise RuntimeError('Incomplete resource evidence')
    if resources.get('leases') or resources.get('runs') or resources.get('containers',0) or status.get('request_resources',{}).get('slots',0):
        raise RuntimeError('Resources have not returned to zero')
    if status['stage']!='ready_waiting_for_authorized_run' and not stat.S_ISSOCK(Path(cfg['socket']).stat().st_mode):
        raise RuntimeError('Broker socket absent')
    return status

def enroll(handover_path):
    protocol=manifest()
    handover=json.loads(Path(handover_path).read_text())
    cfg=json.loads(CONFIG.read_text())
    if handover.get('codex_window_authorized') is not True or handover.get('session_id')!=cfg['session_id']:
        raise RuntimeError('Explicit Claude handover for this sole coordinator required')
    idle(cfg)
    package=ROOT/'rsiagent_return_v3'
    exp_path=package/'FREEZE.json';experiment=json.loads(exp_path.read_text())
    router=json.loads(FREEZE.read_text())
    files={**router['files'],**experiment['files'],str(exp_path):sha(exp_path),str(FREEZE):sha(FREEZE)}
    verify_files(files)
    output=Path(protocol['output'])
    if any((output/n).exists() for n in ('COORDINATED_START.json','CAMPAIGN_CLAIM.json')):
        raise RuntimeError('Consumed run identity; never replay')
    approval=dict(authorized=True,scope='shared_codex_run_once',route='codex',run_id=protocol['run_id'],
        session_id=cfg['session_id'],socket=cfg['socket'],resources_db=cfg['resources_db'],
        container_memory_mb=2048,output=str(output),input_cap=protocol['input_cap'],output_cap=protocol['output_cap'],
        budget_mode='unbounded',budget=protocol['budget'],files=files,connection_nonce=secrets.token_hex(32),
        codex_runner='rsiagent_return_v3',router_sha256=sha(FREEZE),coordinator_freeze_sha256=cfg['freeze_sha256'],
        entrypoint=dict(module=ENTRY,freeze_path=str(exp_path),freeze_sha256=sha(exp_path)),
        confirmation=dict(user_message='让我们回到 RSI Agent 的框架上。但尽可能地保留我们目前的研究方法，跑一轮实验。取消正常解题的累计次数、请求、token 和时长上限；不影响 Opus。',
                          coordination_handover_sha256=sha(handover_path)))
    path=package/'LIVE_APPROVAL.json';claim(path,approval);os.chmod(path,0o600)
    validate_approval(path)
    manager=importlib.import_module('shared_nrp_v1_16.manager')
    manager.validate_run(path,{**cfg,'allowed_approvals':{**cfg.get('allowed_approvals',{}),str(path):sha(path)}})
    proof=manager.preflight_run(path,approval)
    claim(package/'POST_FREEZE_ENTRY_PREFLIGHT.json',dict(utc=utc(),**proof,approval_sha256=sha(path)))
    idle(cfg)
    packet=importlib.import_module('shared_nrp_v1_16.registration').enroll(CONFIG,path)
    result=dict(utc=utc(),run_id=protocol['run_id'],session_id=cfg['session_id'],packet=str(packet),
                accepted=False,note='Acceptance requires manager packet result and STATUS verification')
    claim(package/'ENROLLMENT.json',result)
    return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--handover',required=True)
    print(json.dumps(enroll(p.parse_args().handover)))

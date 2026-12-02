"""Read-only readiness gate. It never enrolls, polls, starts containers or sends models."""
import argparse
import ast
import importlib
import json
import subprocess
import os
from datetime import datetime,timezone
from pathlib import Path
from rsiagent_return_v3.records import sha
from . import router


def manager_alive(pid):
    if type(pid) is not int or pid < 1:
        return False
    result=subprocess.run(['ps','-p',str(pid),'-o','args='],capture_output=True,text=True,check=False)
    return (result.returncode==0 and 'shared_nrp_v1_32.manager' in result.stdout
            and str(router.CONFIG) in result.stdout)


def validate_handover(handover,cfg):
    if handover.get('codex_window_authorized') is not True or handover.get('session_id')!=cfg['session_id']:
        raise RuntimeError('No matching whole-window handover')
    core=handover.get('coordinator',{})
    if core.get('core_version')!='shared_nrp_v1_32' or core.get('activation')!=str(router.CONFIG):
        raise RuntimeError('Handover targets a different core')
    if core.get('codex_entry')!='rsi_callable_skill_v18.coordinator_entry.main':
        raise RuntimeError('Handover entry is not skill35')
    expected={'rsi_callable_skill_v18/FREEZE.json':sha(router.ROOT/'rsi_callable_skill_v18/FREEZE.json'),
              'codex_runner_router_v29/FREEZE.json':sha(router.FREEZE)}
    if core.get('codex_freezes_bound')!=expected:
        raise RuntimeError('Handover does not bind both current freezes')
    if handover.get('direct_model_provider_allowed') is not True or cfg.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('Direct-provider model route requires a new explicit coordinator handover')
    if not manager_alive(core.get('manager_pid')):
        raise RuntimeError('Matching sole manager is not alive')


def verified_dispatch(cfg,protocol):
    """Resolve the actual frozen coordinator entry before writing any approval."""
    from rsi_callable_skill_v18.prepare import verify_files
    core_freeze=router.CONFIG.parent/'FREEZE.json'
    if sha(core_freeze)!=cfg['freeze_sha256']:raise RuntimeError('Core activation freeze mismatch')
    core_files=json.loads(core_freeze.read_text())['files'];verify_files(core_files)
    source=router.CONFIG.parent/'codex_adapter.py'
    if core_files.get(str(source))!=sha(source):raise RuntimeError('Core freeze does not bind Codex dispatcher')
    syntax=ast.parse(source.read_text())
    if not any(isinstance(node,ast.FunctionDef) and node.name=='runner_entry' for node in syntax.body):
        raise RuntimeError('Frozen core has only a static/default entry; it cannot admit skill v17')
    package=router.ROOT/'rsi_callable_skill_v18'
    experiment_path=package/'FREEZE.json';experiment=json.loads(experiment_path.read_text())
    route=json.loads(router.FREEZE.read_text())
    files={**route['files'],**experiment['files'],str(experiment_path):sha(experiment_path),str(router.FREEZE):sha(router.FREEZE)}
    verify_files(files)
    from .enroll import read_authorization
    read_authorization(files)
    approval=dict(codex_runner='rsi_callable_skill_v18',model_route='direct_provider',direct_model_provider_allowed=True,
        provider_profile=protocol['provider_profile'],input_cap=protocol['input_cap'],output_cap=protocol['output_cap'],
        entrypoint=dict(module=router.ENTRY,freeze_path=str(experiment_path),freeze_sha256=sha(experiment_path)),
        router_sha256=sha(router.FREEZE),files=files)
    dispatcher=importlib.import_module('shared_nrp_v1_32.codex_adapter')
    if Path(dispatcher.__file__).resolve()!=source.resolve():raise RuntimeError('Shadowed coordinator dispatcher')
    actual=dispatcher.runner_entry(approval,cfg)
    if actual!='rsi_callable_skill_v18.coordinator_entry':raise RuntimeError('Actual coordinator dispatch is not skill v17')
    if sha(source)!=core_files[str(source)]:raise RuntimeError('Dispatcher changed during validation')
    return dict(entry=actual,core_dispatcher_sha256=sha(source),experiment_freeze_sha256=sha(experiment_path),
        router_freeze_sha256=sha(router.FREEZE),validated_before_approval=True)


def watcher_ready(output,cfg,protocol):
    """Only a live same-session watch may populate output before enrollment."""
    output=Path(output)
    allowed={'WATCH_READY.json','WATCH_HEARTBEAT.json'}
    if not output.is_dir() or {p.name for p in output.iterdir()}!=allowed:
        raise RuntimeError('Only exact ready watcher files may precede enrollment')
    rows=[]
    for name in sorted(allowed):
        path=output/name
        if path.is_symlink():raise RuntimeError('Watcher evidence cannot be symlinked')
        row=json.loads(path.read_text())
        if (row.get('schema')!='skill-multitask-watch/1' or row.get('run_id')!=protocol['run_id']
                or row.get('session_id')!=cfg['session_id'] or row.get('budget_path')!=protocol['budget_path']
                or row.get('coordinator_config')!=str(router.CONFIG) or type(row.get('pid')) is not int):
            raise RuntimeError('Watcher identity does not bind this exact session')
        rows.append(row)
    ready,heartbeat=(json.loads((output/name).read_text()) for name in ('WATCH_READY.json','WATCH_HEARTBEAT.json'))
    age=(datetime.now(timezone.utc)-datetime.fromisoformat(heartbeat['utc'])).total_seconds()
    if not 0<=age<10 or heartbeat.get('request_stop') is True or heartbeat.get('stage') not in {'prepared','working'}:
        raise RuntimeError('Fresh non-stopping watcher heartbeat required')
    if ready['pid']!=heartbeat['pid']:raise RuntimeError('Watcher process identity changed')
    try:os.kill(ready['pid'],0)
    except (ProcessLookupError,PermissionError):raise RuntimeError('Independent watcher is not alive') from None
    return dict(pid=ready['pid'],heartbeat_sha256=sha(output/'WATCH_HEARTBEAT.json'),same_session=True)


def check(handover_path):
    from rsi_callable_skill_v18.protocol import manifest
    from rsi_callable_skill_v18.prepare import verify_files
    from .enroll import idle
    try:
        h=json.loads(Path(handover_path).read_text());cfg=json.loads(router.CONFIG.read_text())
        validate_handover(h,cfg)
        dispatch=verified_dispatch(cfg,manifest())
        status=idle(cfg,model_route='direct_provider')
        package=router.ROOT/'rsi_callable_skill_v18'
        protocol=manifest();output=Path(protocol['output'])
        router.validate_model_route(dict(model_route='direct_provider',direct_model_provider_allowed=True,
            provider_profile=protocol['provider_profile'],input_cap=protocol['input_cap'],output_cap=protocol['output_cap']),cfg)
        if protocol['run_id'] in status.get('runs',{}):
            raise RuntimeError('Run identity already registered; observe existing run')
        if any((package/n).exists() for n in ('LIVE_APPROVAL.json','ENROLLMENT.json','POST_FREEZE_ENTRY_PREFLIGHT.json')):
            raise RuntimeError('Enrollment already claimed; reconcile existing packet')
        watch=watcher_ready(output,cfg,protocol)
        for p in (package/'FREEZE.json',router.FREEZE):
            verify_files(json.loads(p.read_text())['files'])
        core_freeze=router.CONFIG.parent/'FREEZE.json'
        if sha(core_freeze)!=cfg['freeze_sha256']:
            raise RuntimeError('Core activation freeze mismatch')
        verify_files(json.loads(core_freeze.read_text())['files'])
        return dict(ready=True,run_id=protocol['run_id'],session_id=cfg['session_id'],
                    read_only=True,model_calls=0,container_calls=0,retained_nrp_proof=status.get('retained_nrp_proof'),dispatch_proof=dispatch,watcher_proof=watch)
    except (OSError,ValueError,KeyError,RuntimeError,SyntaxError) as exc:
        return dict(ready=False,read_only=True,reason=type(exc).__name__+': '+str(exc),
                    model_calls=0,container_calls=0)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--handover',required=True)
    print(json.dumps(check(p.parse_args().handover),ensure_ascii=False))

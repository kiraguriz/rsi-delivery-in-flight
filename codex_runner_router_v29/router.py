import importlib
import importlib.util
import json
from pathlib import Path
from rsiagent_return_v3.records import sha
from rsi_callable_skill_v18.prepare import verify_files
from rsi_callable_skill_v18.freeze_builder import source_files
def validate_model_route(*args,**kwargs):
    return importlib.import_module('shared_nrp_v1_32.model_route').check(*args,**kwargs)

ROOT=Path(__file__).resolve().parent.parent
HERE=Path(__file__).resolve().parent
FREEZE=HERE/'FREEZE.json'
CONFIG=ROOT/'shared_nrp_v1_32/ACTIVATION.json'
ENTRY='rsi_callable_skill_v18.adapter'

def validate_approval(path):
    a=json.loads(Path(path).read_text())
    router=json.loads(FREEZE.read_text())
    if a.get('authorized') is not True or a.get('route')!='codex' or a.get('scope')!='shared_codex_run_once':
        raise RuntimeError('Explicit route authorization missing')
    if a.get('codex_runner')!='rsi_callable_skill_v18' or a.get('entrypoint',{}).get('module')!=ENTRY:
        raise RuntimeError('Unreviewed entry module')
    exp_path=ROOT/'rsi_callable_skill_v18/FREEZE.json'
    ep=a['entrypoint']
    if ep.get('freeze_path')!=str(exp_path) or ep.get('freeze_sha256')!=sha(exp_path):
        raise RuntimeError('Experiment freeze binding changed')
    experiment=json.loads(exp_path.read_text())
    if a.get('router_sha256')!=sha(FREEZE) or experiment.get('entry_module')!=ENTRY:
        raise RuntimeError('Router/entry binding changed')
    for record in (router,experiment):
        for name,digest in record['files'].items():
            if a['files'].get(name)!=digest:raise RuntimeError('Approval omits a frozen dependency')
    for p in source_files(ROOT/'rsi_callable_skill_v18'):
        if p.suffix=='.py' and experiment['files'].get(str(p))!=sha(p):raise RuntimeError('Unfrozen experiment source')
    verify_files(a['files'])
    cfg=json.loads(CONFIG.read_text())
    for key in ('session_id','socket','resources_db'):
        if a.get(key)!=cfg[key]:raise RuntimeError('Wrong sole coordinator')
    if a.get('coordinator_freeze_sha256')!=cfg['freeze_sha256']:
        raise RuntimeError('Core freeze mismatch')
    if a.get('model_route')!='direct_provider':raise RuntimeError('Luna entry requires direct-provider route')
    validate_model_route(a,cfg)
    expected=ROOT/'rsi_callable_skill_v18/adapter.py'
    spec=importlib.util.find_spec(ENTRY)
    if not spec or Path(spec.origin)!=expected:raise RuntimeError('Shadowed module import')
    module=importlib.import_module(ENTRY);module.preflight(a)
    return module

async def run(path):return await validate_approval(path).run(path)

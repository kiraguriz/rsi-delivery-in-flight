import importlib
import importlib.util
import json
from pathlib import Path
from rsiagent_return_v3.records import sha
from rsiagent_return_v3.prepare import verify_files

ROOT=Path(__file__).resolve().parent.parent
HERE=Path(__file__).resolve().parent
FREEZE=HERE/'FREEZE.json'
CONFIG=ROOT/'shared_nrp_v1_16/ACTIVATION.json'
ENTRY='rsiagent_return_v3.adapter'

def validate_approval(path):
    a=json.loads(Path(path).read_text())
    router=json.loads(FREEZE.read_text())
    if a.get('authorized') is not True or a.get('route')!='codex' or a.get('scope')!='shared_codex_run_once':
        raise RuntimeError('Explicit route authorization missing')
    if a.get('codex_runner')!='rsiagent_return_v3' or a.get('entrypoint',{}).get('module')!=ENTRY:
        raise RuntimeError('Unreviewed entry module')
    exp_path=ROOT/'rsiagent_return_v3/FREEZE.json'
    ep=a['entrypoint']
    if ep.get('freeze_path')!=str(exp_path) or ep.get('freeze_sha256')!=sha(exp_path):
        raise RuntimeError('Experiment freeze binding changed')
    experiment=json.loads(exp_path.read_text())
    if a.get('router_sha256')!=sha(FREEZE) or experiment.get('entry_module')!=ENTRY:
        raise RuntimeError('Router/entry binding changed')
    for record in (router,experiment):
        for name,digest in record['files'].items():
            if a['files'].get(name)!=digest:raise RuntimeError('Approval omits a frozen dependency')
    for p in (ROOT/'rsiagent_return_v3').rglob('*.py'):
        if experiment['files'].get(str(p))!=sha(p):raise RuntimeError('Unfrozen experiment source')
    verify_files(a['files'])
    cfg=json.loads(CONFIG.read_text())
    for key in ('session_id','socket','resources_db'):
        if a.get(key)!=cfg[key]:raise RuntimeError('Wrong sole coordinator')
    if a.get('coordinator_freeze_sha256')!=cfg['freeze_sha256']:
        raise RuntimeError('Core freeze mismatch')
    expected=ROOT/'rsiagent_return_v3/adapter.py'
    spec=importlib.util.find_spec(ENTRY)
    if not spec or Path(spec.origin)!=expected:raise RuntimeError('Shadowed module import')
    module=importlib.import_module(ENTRY);module.preflight(a)
    return module

async def run(path):return await validate_approval(path).run(path)

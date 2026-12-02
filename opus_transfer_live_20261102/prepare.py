"""Freeze reviewed new source and explicit inherited code; no VM/model/ledger mutation."""
import json
from pathlib import Path
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.bootstrap import FRAMEWORK
from . import protocol as p

PACKAGES=('rsiagent_return_v3','rsi_share_v17','rsi_share_v19','rsi_share_v33','model_providers_v1',
          'model_providers_v2','claude_platform_v1','cpa_platform_v1','cpa_platform_v2','prompt_cache_v1',
          'verifier_calibration_20261101','shared_nrp_v1')


def freeze():
    validation=json.loads((p.HERE/'OFFLINE_VALIDATION.json').read_text())
    if validation.get('passed') is not True:raise RuntimeError('Offline checks required')
    if (p.HERE/'FREEZE.json').exists():raise RuntimeError('Do not overwrite freeze')
    claim(p.HERE/'PLAN.json',p.plan())
    files={}
    for folder in [p.HERE,FRAMEWORK,*[p.ROOT/name for name in PACKAGES]]:
        for path in folder.rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix in ('.py','.yaml','.toml'):
                files[str(path.resolve())]=sha(path)
    for name in p.TASK_DIRS:
        for filename in ('instruction.md','task.toml','environment/Dockerfile'):
            path=p.TASK_DIRS[name]/filename
            files[str(path.resolve())]=sha(path)
    for name in ('PLAN.json','OFFLINE_VALIDATION.json','SELECTION.zh-CN.md','README.zh-CN.md'):
        path=p.HERE/name;files[str(path)]=sha(path)
    claim(p.HERE/'FREEZE.json',dict(utc=utc(),schema='transfer-live-freeze/1',files=files,
        authorized=True,authorization=p.AUTHORIZATION,source_attempts=1,receiver_attempts=12,
        no_automatic_additions=True,old_sources_modified=False))
    print(json.dumps(dict(files=len(files),freeze_sha256=sha(p.HERE/'FREEZE.json'))))


if __name__=='__main__':freeze()

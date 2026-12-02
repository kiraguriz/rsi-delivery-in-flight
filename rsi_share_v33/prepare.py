"""Offline validation/freeze. Never construct a Client, factory or coordinator."""
import importlib.util
import json
from pathlib import Path
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.bootstrap import FRAMEWORK
from . import protocol as p
from .adapter import manifest


PACKAGES=('rsiagent_return_v3','rsi_share_v17','cpa_platform_v2','claude_platform_v1',
          'model_providers_v1','model_providers_v2','cpa_platform_v1','prompt_cache_v1','share_as_you_go_v8')


def check():
    from . import supplement
    plan=p.load_plan();old=p.ROOT/'rsi_share_v32/FREEZE.json'
    from rsiagent_return_v3.prepare import verify_files
    verify_files(json.loads(old.read_text())['files'])
    retained=supplement.load();supplement.budget_check(retained,require_quiescent=False)
    if plan!=json.loads((p.ROOT/'rsi_share_v24/PLAN.json').read_text()):
        raise RuntimeError('Scientific plan changed')
    source=p.ROOT/p.CORE/'SOURCE_FREEZE.json'
    if json.loads(source.read_text()).get('activation_authorized') is not False:
        raise RuntimeError('Need independently frozen inactive coordinator source')
    return dict(passed=True,model_calls=0,vm_starts=0,native_scores=0,
                protocol=manifest(),supplement_sha256=sha(supplement.MANIFEST))


def files():
    from . import supplement
    paths=[]
    for folder in (p.HERE,p.ROOT/p.CORE):
        paths.extend(x for x in folder.rglob('*') if x.is_file() and '__pycache__' not in x.parts
                     and x.suffix in ('.py','.yaml','.toml'))
    paths.extend([p.HERE/'PLAN.json',p.HERE/'OFFLINE_VALIDATION.json',p.HERE/'README.zh-CN.md',
                  p.ROOT/p.CORE/'SOURCE_FREEZE.json',p.ROOT/'rsi_share_v32/FREEZE.json',
                  supplement.MANIFEST,p.ROOT/'opus_six_supplement_20261102/AUTHORIZATION.json',
                  p.ROOT/'opus_six_supplement_20261102/ENGINEERING_PLAN.zh-CN.md',
                  p.ROOT/'opus_six_supplement_20261102/CODEX_LESSONS.zh-CN.md',
                  p.ROOT/p.CORE/'README.zh-CN.md'])
    paths.extend((p.ROOT/'opus_six_supplement_20261102').rglob('*.py'))
    paths.extend((p.ROOT/'opus_six_supplement_recovery_20261102').rglob('*.py'))
    paths.extend([p.ROOT/'opus_six_supplement_recovery_20261102/RECOVERY.json',
                  p.ROOT/'opus_six_supplement_recovery_20261102/REPORT.zh-CN.md'])
    result=dict(json.loads((p.ROOT/'rsi_share_v32/FREEZE.json').read_text())['files'])
    result.update({str(x.resolve()):sha(x) for x in paths})
    return result


def freeze():
    checks=check();validation=json.loads((p.HERE/'OFFLINE_VALIDATION.json').read_text())
    if validation.get('passed') is not True:raise RuntimeError('All offline checks must pass')
    if (p.HERE/'FREEZE.json').exists():raise RuntimeError('Never overwrite an existing freeze')
    record=dict(schema='rsi-textual-continuous-freeze/1',utc=utc(),entry_module=p.RUNNER+'.adapter',
                protocol=checks['protocol'],files=files(),real_execution_authorized=False)
    claim(p.HERE/'FREEZE.json',record)
    return dict(files=len(record['files']),sha256=sha(p.HERE/'FREEZE.json'),activated=False)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--freeze',action='store_true')
    print(json.dumps(freeze() if parser.parse_args().freeze else check(),ensure_ascii=False,default=str))

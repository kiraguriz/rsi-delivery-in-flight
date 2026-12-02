"""Freeze once after parent cycle plan/start and package code are final."""
import json
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p


def freeze():
    inherited=json.loads((p.ROOT/'rsi_share_v19/FREEZE.json').read_text())['files']
    files=dict(inherited)
    for path in p.HERE.rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts and path.name!='FREEZE.json':
            files[str(path)]=sha(path)
    for path in (p.ROOT/'experiment_optimization_20261101/budget.py',
                 p.ROOT/'experiment_optimization_20261101/PLAN.json',
                 p.BASE/'experiment-optimization-20261101/WORK_START.json'):
        if not path.is_file():raise RuntimeError(f'Missing parent cycle dependency: {path}')
        files[str(path)]=sha(path)
    claim(p.HERE/'FREEZE.json',dict(schema='verifier-calibration-freeze/1',utc=utc(),files=files))
    return len(files)


if __name__=='__main__':print(freeze())

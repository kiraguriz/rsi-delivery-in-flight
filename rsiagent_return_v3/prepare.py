"""Offline provenance validation and immutable experiment freeze."""
import importlib.metadata
import json
from pathlib import Path
from .bootstrap import FRAMEWORK,HERE,activate
from .protocol import ROOT,BASE,PREP,TASKS,SOURCE,TARGET,manifest
from .records import sha,claim,tree,utc

def verify_files(files):
    for name,digest in files.items():
        if sha(name)!=digest:raise RuntimeError('Frozen input changed: '+name)

def check():
    provenance=json.loads((HERE/'UPSTREAM_PROVENANCE.json').read_text())
    if tree(FRAMEWORK)!=provenance['files']:
        raise RuntimeError('Official working framework differs from recorded patch')
    activate()
    import core.loop,core.verifier,explore.unified_evolution,core.self_evolving_loop
    from . import learning,campaign,grading,docker_vm
    from .bootstrap import role_config
    from .continuation import validate_plan
    validate_plan(HERE/'CONTINUATION.json')
    from harbor.models.task.task import Task
    for name in (SOURCE,TARGET):
        native=Task(TASKS/name)
        if native.config.verifier.env:
            raise RuntimeError('Unreviewed native grader environment variables')
    for role in ('actor','source','target','curriculum','memory','learning'):
        c=role_config(role)
        if c.max_iters is not None or c.wall_clock_secs is not None:
            raise RuntimeError('Unexpected cumulative role limit')
    return dict(passed=True,model_calls=0,container_calls=0,protocol=manifest(),
                versions={x:importlib.metadata.version(x) for x in ('harbor','openai','PyYAML','tokenizers','pytest')})

def freeze():
    checks=check()
    validation=json.loads((HERE/'VALIDATION.json').read_text())
    if not validation.get('offline_passed'):
        raise RuntimeError('Offline tests and fake-model pipeline must pass first')
    files={}
    for folder in (HERE,FRAMEWORK):
        for p in folder.rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc' and p.name not in {
                'FREEZE.json','STATE.json','LIVE_APPROVAL.json','ENROLLMENT.json'}:
                files[str(p)]=sha(p)
    for task in (SOURCE,TARGET):
        for name,digest in manifest()['tasks'][task]['public_files'].items():files[name]=digest
        # Hash native grader bytes for identity only, never decode them or send
        # them to a role. Actual scoring is sealed until per-position public lock.
        for p in (TASKS/task).rglob('*'):
            if p.is_file():files[str(p)]=sha(p)
    for package in ('nonsecurity_screen2','continuous_memory_executor_v2_1_1'):
        for p in (ROOT/package).rglob('*.py'):files[str(p)]=sha(p)
    assets=BASE/'nonsecurity-screen2/assets/model'
    for name in ('PROVENANCE.json','tokenizer.json','chat_template.jinja'):
        p=assets/name;files[str(p)]=sha(p)
    import harbor
    for p in Path(harbor.__file__).parent.rglob('*.py'):files[str(p)]=sha(p)
    record=dict(schema='rsiagent-experiment-freeze/1',utc=utc(),entry_module='rsiagent_return_v3.adapter',
                protocol=checks['protocol'],versions=checks['versions'],files=files)
    claim(HERE/'FREEZE.json',record)
    return dict(files=len(files),sha256=sha(HERE/'FREEZE.json'))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--freeze',action='store_true')
    print(json.dumps(freeze() if p.parse_args().freeze else check(),ensure_ascii=False))

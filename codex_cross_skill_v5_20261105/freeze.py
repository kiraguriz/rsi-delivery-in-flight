"""Freeze every source file either stage can import, plus its data inputs (never task tests).

The writer's inputs do not exist yet: they come from stage 1. SKILL_MATERIAL.json is created after stage 1 and is
bound to that run's result instead.
"""
import importlib
import json
from pathlib import Path
import sys

from rsiagent_return_v3.bootstrap import activate, FRAMEWORK
activate()
from rsiagent_return_v3.records import utc
from opus_git_static_v6_20261103.freeze import IMPORT, owned
from . import protocol as p

ENTRY = ['codex_cross_skill_v5_20261105.'+m for m in
         ('runner', 'window', 'runtime', 'qemu', 'controls', 'campaign', 'position', 'preflight', 'technical', 'transport',
          'verifier_cap', 'analyze', 'skill', 'skillbuild')]


def closure():
    for name in ENTRY:
        importlib.import_module(name)
    seen = set()
    while True:
        files = {Path(m.__file__).resolve(): m for m in list(sys.modules.values())
                 if getattr(m, '__file__', None) and owned(m.__file__)}
        new = [f for f in files if f not in seen]
        if not new:
            return sorted(files)
        for f in new:
            seen.add(f)
            package = files[f].__name__ if f.name == '__init__.py' else files[f].__name__.rpartition('.')[0]
            for a, b in IMPORT.findall(f.read_text(errors='replace')):
                target = a or b
                if target.startswith('.'):
                    level = len(target)-len(target.lstrip('.'))
                    base = package.rsplit('.', level-1)[0] if level > 1 else package
                    target = base+('.'+target.lstrip('.') if target.lstrip('.') else '')
                try:
                    importlib.import_module(target)
                except Exception:
                    pass


def data_files():
    hybrid = p.ROOT/'opus_transfer_hybrid_20261102'
    probe = p.ROOT/'opus_git_probe_fix_20261102'
    files = [p.HERE/n for n in ('PLAN.json', 'OFFLINE_VALIDATION.json')]
    files += [p.SKILL_MATERIAL, p.BUILD_OUTPUT/'SKILL_RESULT.json', p.BUILD_OUTPUT/'STATUS.json', p.BUILD_OUTPUT/'CLEANUP.json',
              p.STOPPED_OUTPUT/'FAILURE.json', p.STOPPED_OUTPUT/'TERMINAL.json', p.STOPPED_OUTPUT/'CLEANUP.json',
              p.SECOND_STOPPED_OUTPUT/'FAILURE.json', p.SECOND_STOPPED_OUTPUT/'TERMINAL.json', p.SECOND_STOPPED_OUTPUT/'CLEANUP.json']
    files += [p.EXCLUSIONS, p.PROBE_EVIDENCE, p.TASK_MANIFEST, p.LIBRARY, p.LIBRARY_SOURCE, hybrid/'luna-cpa.toml',
              hybrid/'haiku-5-5.toml', probe/'git_fixture.sh', probe/'git_workflow.sh']
    files += [folder/n for folder in p.TASK_DIRS.values() for n in ('task.toml', 'instruction.md', 'environment/Dockerfile')]
    files += sorted(hybrid.glob('*.yaml')) + sorted((FRAMEWORK/'config').rglob('*.yaml'))
    return files


def main():
    sources = closure()
    files = {}
    for path in sources+[Path(x) for x in data_files()]:
        if '/tests/' in str(path) and str(path).startswith(str(p.PREPARATION)):
            raise RuntimeError('Task tests must never be frozen or read')
        files[str(path)] = p.sha(path)
    value = dict(utc=utc(), schema='codex-cross-skill/1-source-freeze', run_ids=[p.RUN_ID],
                 source_files=len(sources), files=files)
    with (p.HERE/'FREEZE.json').open('x') as out:
        json.dump(value, out, ensure_ascii=False, indent=1)
    print(json.dumps(dict(files=len(files), sources=len(sources), freeze_sha256=p.sha(p.HERE/'FREEZE.json'))))


if __name__ == '__main__':
    main()

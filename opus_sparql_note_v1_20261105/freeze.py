"""Freeze every source file the launch can import, plus its data inputs: never task tests."""
import importlib
import json
from pathlib import Path
import re
import sys

from rsiagent_return_v3.bootstrap import activate, FRAMEWORK
activate()
from rsiagent_return_v3.records import utc
from . import protocol as p

ENTRY = ['opus_sparql_note_v1_20261105.'+m for m in
         ('runner', 'campaign', 'positions', 'writer', 'preflight', 'technical', 'analyze', 'adoption', 'diagnostics',
          'runtime', 'authorize')]+['opus_hard_screen_v7_20261104.cpa_refusal']
IMPORT = re.compile(r'^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))', re.M)


def owned(path):
    path = Path(path).resolve()
    return path.is_relative_to(p.ROOT) or path.is_relative_to(FRAMEWORK)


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


def source_files():
    """The note's source (its public programs and traces: the writer's whole input besides the task text) and the
    eight baseline attempts' public programs (the adoption markers' no-note baseline)."""
    from .writer import public_files
    return public_files(p.SOURCE_ROOT, p.SOURCE_FILES)+[f for root in p.baseline_roots()
                                                        for f in public_files(root, p.PROGRAM_FILES)]


def data_files():
    hybrid = p.ROOT/'opus_transfer_hybrid_20261102'
    probe = p.ROOT/'opus_git_probe_fix_20261102'
    files = [p.HERE/n for n in ('PLAN.json', 'OFFLINE_VALIDATION.json')]
    files += [hybrid/'luna-cpa.toml', hybrid/'haiku-5-5.toml', probe/'git_fixture.sh', probe/'git_workflow.sh',
              p.RESOURCE_ACCEPTANCE, *p.PRECEDENTS, p.TASK_DIR/'task.toml', p.TASK_DIR/'instruction.md']
    files += sorted(hybrid.glob('*.yaml')) + sorted((FRAMEWORK/'config').rglob('*.yaml'))
    return files+source_files()


def main():
    sources = closure()
    files = {}
    for path in sources+[Path(x) for x in data_files()]:
        if '/tests/' in str(path) and str(path).startswith(str(p.TASK_DIR)):
            raise RuntimeError('Task tests must never be frozen or read')
        files[str(path)] = p.sha(path)
    value = dict(utc=utc(), schema='opus-sparql-note/1-source-freeze', run_id=p.RUN_ID,
                 source_files=len(sources), files=files)
    with (p.HERE/'FREEZE.json').open('x') as out:
        json.dump(value, out, ensure_ascii=False, indent=1)
    print(json.dumps(dict(files=len(files), sources=len(sources), freeze_sha256=p.sha(p.HERE/'FREEZE.json'))))


if __name__ == '__main__':
    main()

"""Read-only dependency collection and pure freeze record construction.

Imports are parsed, never executed. Only explicitly reached local Python files,
provider profiles, official framework files and named public assets are read.
No credentials, runtime logs, historical archives or task scoring assets enter.
"""
import ast
import hashlib
import os
from pathlib import Path


def source_files(directory):
    # Reports and generated ArtifactSink scripts are evidence, not executable
    # controller dependencies. Bind selected reports via VALIDATION.evidence.
    excluded = {'__pycache__', 'dry_run', 'verifier_evidence', 'implementation_baseline', 'verifier_prelaunch'}
    result = []
    for folder, directories, names in os.walk(directory, followlinks=False):
        directories[:] = [name for name in directories if name not in excluded]
        for name in names:
            path = Path(folder)/name
            if path.is_file() and path.suffix in ('.py','.yaml','.toml'):
                result.append(path)
    return result


def _module(path, search_root):
    relative=path.relative_to(search_root)
    parts=list(relative.with_suffix('').parts)
    if parts[-1]=='__init__':parts.pop()
    return parts


def python_closure(seeds, search_roots):
    """Exact static local import closure; package __init__ files are included."""
    roots=[Path(p).resolve() for p in search_roots]
    pending=[Path(p).resolve() for p in seeds];found=set()
    def resolve(parts):
        if not parts:return []
        if any(part.startswith('archive') for part in parts):
            raise RuntimeError('Current import unexpectedly references an archive')
        matches=[]
        for root in roots:
            base=root.joinpath(*parts)
            choices=[base.with_suffix('.py'),base/'__init__.py']
            for choice in choices:
                if choice.is_file():matches.append(choice)
            for end in range(1,len(parts)):
                parent=root.joinpath(*parts[:end])/'__init__.py'
                if parent.is_file():matches.append(parent)
            if any(p.is_file() for p in choices):break
        return matches
    while pending:
        path=pending.pop()
        if path in found:continue
        if path.is_symlink():raise RuntimeError('Symlink in executable dependency')
        if path.suffix!='.py':continue
        owner=next((r for r in roots if path.is_relative_to(r)),None)
        if owner is None:raise RuntimeError('Dependency outside explicit source roots')
        found.add(path)
        parts=_module(path,owner)
        package=parts if path.name=='__init__.py' else parts[:-1]
        for node in ast.walk(ast.parse(path.read_text(),filename=str(path))):
            names=[]
            if isinstance(node,ast.Import):names=[alias.name.split('.') for alias in node.names]
            elif isinstance(node,ast.ImportFrom):
                if node.level:
                    stem=package[:len(package)-node.level+1]
                    stem+=node.module.split('.') if node.module else []
                else:stem=node.module.split('.') if node.module else []
                names=[stem]+[stem+alias.name.split('.') for alias in node.names if alias.name!='*']
            for name in names:pending.extend(resolve(name))
    return found


def snapshot(paths):
    result={}
    for path in sorted(set(map(Path,paths))):
        if path.is_symlink() or not path.is_file():raise RuntimeError('Non-regular freeze input')
        result[str(path.resolve())]=hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def records(protocol, experiment_files, router_files, *, utc, metadata=None):
    """Pure builder: all supplied values are already public digests/metadata."""
    if not experiment_files or not router_files:raise RuntimeError('Empty freeze manifest')
    for files in (experiment_files,router_files):
        if any(not isinstance(k,str) or not isinstance(v,str) or len(v)!=64 for k,v in files.items()):
            raise RuntimeError('Invalid freeze digest')
    experiment=dict(schema='rsi-callable-skill-freeze/2',utc=utc,entry_module='rsi_callable_skill_v18.adapter',
        protocol=protocol,files=dict(experiment_files),metadata=metadata or {})
    router=dict(schema='codex-runner-router-freeze/2',utc=utc,entry_module='rsi_callable_skill_v18.adapter',
        files=dict(router_files),model_route='direct_provider')
    return dict(experiment=experiment,router=router)

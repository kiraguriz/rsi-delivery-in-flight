"""Validate data-only packages; model Python is parsed, never executed on host."""
import ast
import base64
import hashlib
import json
from pathlib import PurePosixPath, Path
from rsiagent_return_v3.records import encoded
from .boundary import SEALED as _FORBIDDEN
from .schema import check_schema, validate

def strict_json(text):
    def reject(value): raise ValueError('Non-finite JSON number: ' + value)
    return json.loads(text, parse_constant=reject)

def digest(value): return hashlib.sha256(encoded(value)).hexdigest()

def safe_name(name):
    if not isinstance(name, str) or not name or '\\' in name:
        raise ValueError('Invalid artifact path')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or str(p) != name or name == '.':
        raise ValueError('Artifact path must be a canonical relative filename')
    return name

def candidate_path(path):
    prefix = '/home/user/skill_candidates/'
    if not isinstance(path, str) or not path.startswith(prefix):
        raise ValueError('Candidate directory must be under /home/user/skill_candidates')
    safe_name(path[len(prefix):])
    return path

def validate_package(package, arm):
    if set(package) != {'manifest', 'files'}: raise ValueError('Invalid package envelope')
    m, files = package['manifest'], package['files']
    if not isinstance(m, dict) or not isinstance(files, dict): raise ValueError('Invalid package objects')
    common = {'kind', 'title', 'applicability', 'evidence'}
    for key in ('title', 'applicability', 'evidence'):
        if not isinstance(m.get(key), str) or not m[key].strip(): raise ValueError('Missing ' + key)
    expected_kind = {'notes_live': 'note', 'skills_live': 'skill'}[arm]
    if m.get('kind') != expected_kind: raise ValueError('Artifact kind belongs to another condition')
    if expected_kind == 'note':
        if set(m) != common | {'content'} or files: raise ValueError('Note must contain content and no executable files')
        if not isinstance(m['content'], str) or not m['content'].strip(): raise ValueError('Empty note')
    else:
        required = common | {'input_schema', 'output_schema', 'entrypoint', 'files', 'checks', 'dependencies', 'effects'}
        if set(m) != required: raise ValueError('Skill manifest fields do not match the documented interface')
        if not isinstance(m['dependencies'], list) or any(not isinstance(x,str) or not x.strip() for x in m['dependencies']):
            raise ValueError('dependencies must be a list of environment requirements')
        if not isinstance(m['effects'],str) or not m['effects'].strip(): raise ValueError('Declare effects or none')
        for key in ('input_schema', 'output_schema'): check_schema(m[key])
        names = m['files']
        if not isinstance(names, list) or not names or len(names) != len(set(names)):
            raise ValueError('files must list unique source files')
        if set(files) != set(names) or m['entrypoint'] not in names: raise ValueError('Entrypoint or files missing')
        if not isinstance(m['entrypoint'],str) or not m['entrypoint'].endswith(('.py','.sh')):
            raise ValueError('Entrypoint must be Python .py or Bash .sh')
        for name, text in files.items():
            safe_name(name)
            if not name.endswith(('.py','.sh')) or not isinstance(text,str):
                raise ValueError('Only UTF-8 Python or Bash source files may be shared')
            if name.endswith('.py'):
                module=ast.parse(text,filename=name)
                if name==m['entrypoint'] and not any(isinstance(n,ast.FunctionDef) and n.name=='run' for n in module.body):
                    raise ValueError('Python entrypoint must define run(payload)')
            elif not text.strip(): raise ValueError('Bash source must not be empty')
        if not isinstance(m['checks'], list) or not m['checks']: raise ValueError('At least one declared public check is required')
        for check in m['checks']:
            if not isinstance(check, dict) or 'expected' not in check or (('input' in check)==('fixture' in check)):
                raise ValueError('Check requires expected and exactly one of input/fixture')
            if set(check)-{'input','fixture','expected','atol','rtol'}: raise ValueError('Unsupported public check field')
            if 'fixture' in check:
                fixture = check['fixture']
                if not isinstance(fixture,str) or fixture not in files or fixture == m['entrypoint']:
                    raise ValueError('Fixture must be a separate listed module')
                if Path(fixture).suffix!=Path(m['entrypoint']).suffix:
                    raise ValueError('Fixture language must match entrypoint language')
                if fixture.endswith('.py') and not any(isinstance(n,ast.FunctionDef) and n.name=='prepare' for n in ast.parse(files[fixture]).body):
                    raise ValueError('Python fixture must define prepare()')
            else: validate(check['input'], m['input_schema'])
            validate(check['expected'], m['output_schema'])
            from .schema import equal
            equal(check['expected'],check['expected'],atol=check.get('atol',0),rtol=check.get('rtol',0))
    text = encoded(package).decode()
    if _FORBIDDEN.search(text): raise ValueError('Sealed evaluator material is prohibited in shared artifacts')
    return package

def collection_program(path):
    """Guest-only, no symlink traversal, no arbitrary host file access."""
    candidate_path(path)
    return '''import pathlib, json, base64, stat
root=pathlib.Path(PATH)
def regular(p, directory=False):
    for part in [p, *p.parents]:
        if part.is_symlink(): raise ValueError('Symlink not permitted')
    mode=p.stat().st_mode
    if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
        raise ValueError('Only regular files and directories permitted')
regular(root, True)
mp=root/'manifest.json'; regular(mp)
m=json.loads(mp.read_text())
files={}
for name in m.get('files', []):
    p=pathlib.PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or str(p)!=name or not name.endswith('.py'):
        raise ValueError('Unsafe relative Python path')
    fp=root/name; regular(fp)
    files[name]=fp.read_text(encoding='utf-8')
print(json.dumps({'manifest':m,'files':files},allow_nan=False))
'''.replace('PATH', repr(path))

def collect(vm, path, arm):
    """Collect immutable regular artifact bytes using only a shell in the guest.

    Some approved original images contain no Python interpreter. The harness
    still supports textual publication without changing their dependencies.
    Model-provided Python skill execution remains an explicit image requirement.
    """
    import io, tarfile
    candidate_path(path)
    script='p="$1"; while [ "$p" != / ]; do [ ! -L "$p" ] || exit 21; p=$(dirname -- "$p"); done; tar -czf - -C "$1" .'
    packet=vm.factory.docker.call('exec',vm.name,'sh','-c',script,'rsi-collect',path,timeout=60,check=False)
    if packet.returncode: raise ValueError('Candidate collection failed')
    contents={}
    with tarfile.open(fileobj=io.BytesIO(packet.stdout),mode='r:gz') as archive:
        for member in archive.getmembers():
            name=member.name
            if name=='.': continue
            if name.startswith('./'): name=name[2:]
            safe_name(name)
            if member.isdir(): continue
            if not member.isfile(): raise ValueError('Only regular artifact files permitted')
            if name in contents: raise ValueError('Duplicate artifact file')
            contents[name]=archive.extractfile(member).read().decode('utf-8')
    if 'manifest.json' not in contents: raise ValueError('Missing manifest.json')
    manifest=strict_json(contents['manifest.json'])
    names=manifest.get('files',[])
    files={safe_name(name):contents[name] for name in names}
    return validate_package(dict(manifest=manifest,files=files),arm)

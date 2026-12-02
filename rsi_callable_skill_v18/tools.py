"""Public checks in isolated guests, pinned execution in the recipient guest."""
import dataclasses
import json
import shlex
import time
import uuid
from pathlib import Path
from rsiagent_return_v3.records import claim, sha, utc
from rsiagent_return_v3.docker_vm import Trace
from .artifacts import collect, digest, strict_json
from .schema import validate, equal

def install(vm, package):
    destination = '/tmp/rsi-call-' + uuid.uuid4().hex
    for name, content in package['files'].items():
        vm.write_bytes(destination+'/'+name, content.encode())
    # Transfer hashes are recomputed inside the guest before import.
    expected = {name: __import__('hashlib').sha256(content.encode()).hexdigest()
                for name, content in package['files'].items()}
    return destination, expected

def execute_bash(vm,package,payload,timeout=600,workdir=None,fixture=None):
    """Run only inside the original guest; stdin/stdout are a strict JSON API."""
    destination,expected=install(vm,package)
    def program(name,value):
        payload_file=destination+'/rsi-input-'+uuid.uuid4().hex+'.json'
        vm.write_bytes(payload_file,json.dumps(value,allow_nan=False).encode())
        lines=['set -u']
        if workdir is not None: lines.append('cd -- '+shlex.quote(workdir)+' || exit 31')
        for filename,digest_value in expected.items():
            path=destination+'/'+filename
            lines.extend(['test ! -L '+shlex.quote(path)+' || exit 32',
                'rsi_hash=$(sha256sum < '+shlex.quote(path)+') || exit 33',
                '[ "${rsi_hash%% *}" = '+shlex.quote(digest_value)+' ] || exit 34'])
        script=destination+'/'+name
        # Syntax validation is performed by the same guest's Bash, then the
        # exact bytes are run. No interpreter or dependency is installed.
        lines.extend(['bash -n -- '+shlex.quote(script)+' || exit 35',
            'bash -- '+shlex.quote(script)+' < '+shlex.quote(payload_file)+' 2>'+shlex.quote(destination+'/stderr'),
            'rsi_status=$?',
            'if [ "$rsi_status" -ne 0 ]; then cat -- '+shlex.quote(destination+'/stderr')+' >&2; exit "$rsi_status"; fi'])
        return vm.run_script('bash','\n'.join(lines),timeout=timeout)
    fixture_trace=None
    if fixture is not None:
        fixture_trace=program(fixture,None)
        if fixture_trace.exit_code or fixture_trace.timed_out:
            return dict(passed=False,result=None,error='Bash fixture failed or timed out',
                trace=dataclasses.asdict(fixture_trace),installed_sha256=expected,guest_directory=destination)
        try: payload=strict_json(fixture_trace.stdout)
        except (ValueError,TypeError) as exc:
            return dict(passed=False,result=None,error='Bash fixture output is not one JSON value: '+str(exc),
                trace=dataclasses.asdict(fixture_trace),installed_sha256=expected,guest_directory=destination)
    validate(payload,package['manifest']['input_schema'])
    trace=program(package['manifest']['entrypoint'],payload)
    error=None;result=None
    if trace.exit_code or trace.timed_out:error='Bash entrypoint failed or timed out'
    else:
        try:
            result=strict_json(trace.stdout);validate(result,package['manifest']['output_schema'])
        except (ValueError,TypeError,KeyError) as exc:error='Bash output must be one JSON value: '+str(exc)
    receipt=dict(passed=error is None,result=result,error=error,trace=dataclasses.asdict(trace),
        installed_sha256=expected,guest_directory=destination,execution_language='bash')
    if fixture_trace is not None:
        receipt['fixture_trace']=dataclasses.asdict(fixture_trace)
        receipt['trace']['secs']+=fixture_trace.secs
    return receipt


def execute(vm, package, payload, timeout=600, workdir=None, fixture=None):
    if package['manifest']['entrypoint'].endswith('.sh'):
        return execute_bash(vm,package,payload,timeout=timeout,workdir=workdir,fixture=fixture)
    if fixture is None: validate(payload, package['manifest']['input_schema'])
    destination, expected = install(vm, package)
    marker = 'RSI_RESULT_' + uuid.uuid4().hex + ':'
    # User source is imported only inside this container. It cannot choose a
    # host path or forge the host's version/call identity and timestamps.
    # This is our fixed schema validator, not model code executed on the host.
    schema_source = Path(__file__).with_name('schema.py').read_text()
    code = f'''import os
if {workdir!r} is not None: os.chdir({workdir!r})
import pathlib,hashlib,sys,importlib.util,json,contextlib
{schema_source}
root=pathlib.Path({destination!r})
for name,h in {expected!r}.items():
    p=root/name
    if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=h:
        raise RuntimeError('Installed version hash mismatch')
sys.path.insert(0,str(root))
spec=importlib.util.spec_from_file_location('rsi_pinned_entry',str(root/{package['manifest']['entrypoint']!r}))
module=importlib.util.module_from_spec(spec)
with contextlib.redirect_stdout(sys.stderr):
    spec.loader.exec_module(module)
    payload=json.loads({json.dumps(payload, allow_nan=False)!r})
    if {fixture!r} is not None:
        fixture_spec=importlib.util.spec_from_file_location('rsi_public_fixture',str(root/{fixture!r}))
        fixture_module=importlib.util.module_from_spec(fixture_spec)
        fixture_spec.loader.exec_module(fixture_module)
        payload=fixture_module.prepare()
    validate(payload,{package['manifest']['input_schema']!r})
    result=module.run(payload)
print({marker!r}+json.dumps(result,allow_nan=False))
'''
    trace = vm.run_script('python', code, timeout=timeout)
    result = None; error = None
    if trace.exit_code or trace.timed_out:
        error = 'Program failed or individual tool call timed out'
    else:
        matches = [line[len(marker):] for line in trace.stdout.splitlines() if line.startswith(marker)]
        try:
            if len(matches) != 1: raise ValueError('Expected exactly one JSON result')
            result = strict_json(matches[0]); validate(result, package['manifest']['output_schema'])
        except (ValueError, TypeError, KeyError) as exc: error = str(exc)
    return dict(passed=error is None, result=result, error=error, trace=dataclasses.asdict(trace),
                installed_sha256=expected, guest_directory=destination)

def self_check(factory, image, package, root):
    root = Path(root); results = []
    for index, case in enumerate(package['manifest']['checks']):
        # A new clean base for every declared case; not an actor snapshot.
        vm = factory.create(image, role='skill-check', readonly=True, workspace='/check',
                            private_paths=('/app', '/home/user', '/root/.memory'))
        try:
            result = execute(vm, package, case.get('input'), workdir='/check', fixture=case.get('fixture'))
            result['expected_match'] = result['passed'] and equal(result['result'], case['expected'],
                atol=case.get('atol',0), rtol=case.get('rtol',0))
            claim(root/f'check-{index:04d}.json', result)
            results.append(result)
        finally: vm.close()
    return dict(passed=all(x['expected_match'] for x in results), package_sha256=digest(package),
                cases=len(results), successful_cases=sum(x['expected_match'] for x in results),
                fresh_guest_per_case=True, network=False, native_task_files_visible=False,
                failed_cases=[dict(index=i, expected=package['manifest']['checks'][i]['expected'],
                                   actual=r['result'], error=r['error'], trace=r['trace'])
                              for i, r in enumerate(results) if not r['expected_match']])

def compatible_check(factory, author_image, images, package, root):
    reports = []
    for index, image in enumerate(dict.fromkeys((author_image, *images))):
        report = self_check(factory, image, package, Path(root)/f'env-{index:02d}')
        reports.append(dict(image=image, **report))
    # Author-valid skills can be published with an explicit incompatibility
    # card. They never count as a usable cross-environment opportunity.
    return dict(passed=reports[0]['passed'], package_sha256=digest(package), environments=reports,
                cross_environment_compatible=all(r['passed'] for r in reports),
                cases=sum(r['cases'] for r in reports),
                failed_cases=[dict(image=r['image'], **f) for r in reports for f in r['failed_cases']])

class SkillTools:
    def __init__(self, vm, library, owner, root):
        self.vm, self.library, self.owner, self.root = vm, library, owner, Path(root)

    def publish(self, path):
        attempt = self.root/'publications'/uuid.uuid4().hex
        claim(attempt/'START.json', dict(utc=utc(), owner=self.owner, candidate_path=path))
        start = time.monotonic()
        try:
            package = collect(self.vm, path, self.library.arm)
            claim(attempt/'CANDIDATE.json', package)
            if package['manifest']['kind'] == 'skill':
                from .protocol import SOURCE, TARGET, public_task
                validation = compatible_check(self.vm.factory, self.vm.image,
                    [public_task(t)['image'] for t in (self.library.tasks or (SOURCE,TARGET))], package, attempt/'checks')
            else:
                validation = dict(passed=True, package_sha256=digest(package), cases=0, kind='note_structure')
            claim(attempt/'VALIDATION.json', validation)
            if not validation['passed']:
                raise ValueError('Public self-check failed; inspect your declared cases and repair the candidate. '
                                 + json.dumps(validation))
            self.vm.factory.guard()
            record = self.library.publish(self.owner, package, validation)
            claim(attempt/'OUTCOME.json', dict(passed=True, elapsed=time.monotonic()-start, **record))
            if package['manifest']['kind']=='skill':
                return dict(**record, compatibility=[{k:r[k] for k in ('image','passed','cases','successful_cases') if k in r}
                    for r in validation['environments']],
                    incompatible_checks=[dict(image=f['image'], index=f['index'], error=f['error'],
                        diagnostic=f.get('trace',{}).get('stdout','')) for f in validation['failed_cases']])
            return record
        except Exception as exc:
            claim(attempt/'OUTCOME.json', dict(passed=False, elapsed=time.monotonic()-start,
                                             error=type(exc).__name__, detail=str(exc)))
            self.library.emit('publication_failed', owner=self.owner, error=type(exc).__name__)
            raise

    def run(self, version, payload):
        package, publication = self.library.load(version)
        if package['manifest']['kind'] != 'skill': raise ValueError('A textual note has no callable entrypoint')
        call_id = uuid.uuid4().hex; root = self.root/'calls'/call_id
        info = dict(call_id=call_id, utc=utc(), owner=self.owner, version=version,
                    publisher=publication['owner'], cross_task=self.owner != publication['owner'],
                    input_sha256=digest(payload), owner_inflight=self.owner in self.library.active,
                    package_sha256=publication['package_sha256'])
        claim(root/'START.json', info)
        self.library.emit('call_started', **{k:v for k,v in info.items() if k != 'utc'})
        start = time.monotonic()
        try:
            result = execute(self.vm, package, payload)
            claim(root/'OUTCOME.json', dict(**result, elapsed=time.monotonic()-start))
            self.library.emit('call_returned', call_id=call_id, owner=self.owner, version=version,
                              cross_task=info['cross_task'], passed=result['passed'], elapsed=time.monotonic()-start)
            return dict(call_id=call_id, version=version, **result)
        except Exception as exc:
            claim(root/'OUTCOME.json', dict(passed=False, exception=type(exc).__name__, elapsed=time.monotonic()-start))
            self.library.emit('call_error', call_id=call_id, owner=self.owner, version=version, error=type(exc).__name__)
            raise

    def dispatch(self, code):
        self.vm.factory.guard()
        if self.library.arm == 'none': raise ValueError('This independent condition has no shared library')
        words = shlex.split(code)
        if words[:2] == ['rsi-skill', 'list'] and len(words) == 2: return self.library.catalog(self.owner)
        if words[:2] == ['rsi-skill', 'show'] and len(words) == 3: return self.library.show(self.owner, words[2])
        if words[:2] == ['rsi-skill', 'publish'] and len(words) == 3: return self.publish(words[2])
        if words[:2] == ['rsi-skill', 'run'] and len(words) == 4: return self.run(words[2], strict_json(words[3]))
        raise ValueError('Use exactly one documented standalone rsi-skill command')

    def program(self, lang, code, timeout=600, cap=0):
        if lang not in ('bash', 'sh') or not code.strip().startswith('rsi-skill'):
            self.library.emit('actor_action',owner=self.owner,lang=lang,
                              code_sha256=__import__('hashlib').sha256(code.encode()).hexdigest())
            return self.vm.model_program(lang, code, timeout=timeout, cap=cap)
        start = time.monotonic()
        try:
            result = self.dispatch(code)
            visible = result
            if 'call_id' in result:
                visible = {k:result[k] for k in ('call_id','version','passed','result','error') if k in result}
                if not result.get('passed'):
                    visible['diagnostic'] = result.get('trace',{}).get('stdout','')
            return Trace(stdout=json.dumps(visible, ensure_ascii=False, allow_nan=False), exit_code=0,
                         secs=time.monotonic()-start, timed_out=False)
        except (ValueError, SyntaxError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            # Model artifact/input errors are normal feedback. Infrastructure,
            # cooperative stop and immutable-file changes propagate to closeout.
            return Trace(stdout='rsi-skill: '+str(exc), exit_code=2, secs=time.monotonic()-start, timed_out=False)

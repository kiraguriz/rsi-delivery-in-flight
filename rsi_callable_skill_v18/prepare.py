"""Read-only inspection and explicit freeze construction for the new calibration."""
import argparse
import importlib.metadata
import json
from pathlib import Path
from rsiagent_return_v3.records import sha, tree, claim, utc
from rsiagent_return_v3.prepare import verify_files
from rsiagent_return_v3.bootstrap import FRAMEWORK, activate
from .protocol import HERE, ROOT, manifest


def check():
    prior_path = ROOT/'rsi_callable_skill_v5/FREEZE.json'
    prior = json.loads(prior_path.read_text())
    # Verify predecessor's own source without treating independently changing
    # old coordinator files as part of this model migration.
    source = ROOT/'rsi_callable_skill_v5'
    from .freeze_builder import source_files
    own = {str(p): prior['files'].get(str(p)) for p in source_files(source) if p.suffix=='.py'}
    if not all(own.values()): raise RuntimeError('Unbound predecessor source')
    verify_files(own)
    provenance = json.loads((ROOT/'rsiagent_return_v3/UPSTREAM_PROVENANCE.json').read_text())
    if tree(FRAMEWORK) != provenance['files']: raise RuntimeError('Official framework changed')
    pinned=json.loads((ROOT/'rsiagent_return_v3/FREEZE.json').read_text())['versions']
    versions={name:importlib.metadata.version(name) for name in pinned}
    if versions!=pinned:raise RuntimeError('Installed framework dependency versions changed')
    activate()
    from .campaign import config
    cfg = config()
    for key in ('max_iters','max_consec_dry','max_consec_degen','max_consec_done','max_consec_repeat'):
        if getattr(cfg,key) is not None: raise RuntimeError('Unexpected cumulative limit: '+key)
    if cfg.wall_clock_secs != 900: raise RuntimeError('Official Actor wall limit must be 900 seconds')
    if cfg.history_keep_pairs != 0: raise RuntimeError('Framework folding must be disabled')
    task_provenance=ROOT/'skill_stream12_20261030/TASK_PROVENANCE.json'
    task_proof=json.loads(task_provenance.read_text())
    if task_proof.get('commit')!='69671fbaac6d67a7ef0dfec016cc38a64ef7a77c':
        raise RuntimeError('Original task source commit changed')
    verify_files(task_proof['files'])  # Opaque integrity only; never task test semantics.
    return dict(passed=True, model_calls=0, container_calls=0, protocol=manifest(),
        framework_unchanged=True, predecessor_source_unchanged=True, versions=versions,
        provider_integration='must be checked by HTTP fake tests',
        live_entry_enabled=False, frozen=False, enrolled=False)


def authorization_inputs(validation):
    from codex_runner_router_v29.enroll import read_authorization
    authorization=HERE/'AUTHORIZATION.json'
    value=json.loads(authorization.read_text());plan=Path(value['plan_path'])
    correction=ROOT/'skill_stream12_20261030/CORRECTION_RUN36.zh-CN.md'
    files={str(p):sha(p) for p in (authorization,plan,ROOT/'skill_stream12_20261030/AUTHORIZATION_RUN36.json',correction)}
    read_authorization(files)
    if any(validation.get('control_files',{}).get(name)!=digest for name,digest in files.items()):
        raise RuntimeError('Unvalidated first-round authorization or plan')
    cache_addendum=ROOT/'skill_stream12_20261030/CACHE_FIX_ADDENDUM.zh-CN.md'
    if validation.get('control_files',{}).get(str(cache_addendum))!=sha(cache_addendum):raise RuntimeError('Unvalidated cache replay addendum')
    from .continuation import PLAN,verify
    continuation=verify(require_state=False)
    return {authorization,plan,ROOT/'skill_stream12_20261030/AUTHORIZATION_RUN36.json',correction,cache_addendum,PLAN,*map(Path,continuation['files'])}


def build_freezes(validation_path=None):
    """Build future records without writing either formal FREEZE.json."""
    checked=check()
    validation_path=Path(validation_path) if validation_path is not None else HERE/'VALIDATION.json'
    validation=json.loads(validation_path.read_text())
    if not validation.get('offline_passed'):raise RuntimeError('Offline validation required')
    verify_files({row['path']:row['sha256'] for row in validation['evidence']})
    verify_files(validation['source_files'])
    from .freeze_builder import source_files, python_closure, snapshot, records
    from .model import profile
    from .adapter import CORE
    from rsiagent_return_v3.protocol import BASE
    provider=ROOT/'model_providers_v2'
    profile_sources=Path(profile().path).parent.parent
    router=ROOT/'codex_runner_router_v29'
    own=source_files(HERE);route=source_files(router)
    calibration_sources=[]
    shared=[p for directory in (provider,profile_sources) for p in source_files(directory) if 'tests' not in p.relative_to(directory).parts]
    for path in own+route+calibration_sources:
        if validation['source_files'].get(str(path.resolve()))!=sha(path):
            raise RuntimeError('Unvalidated current source: '+str(path))
    dependency_snapshot=json.loads((HERE/'DEPENDENCIES.json').read_text())
    verify_files(dependency_snapshot['provider_files'])
    if any(dependency_snapshot['provider_files'].get(str(p.resolve()))!=sha(p) for p in shared):
        raise RuntimeError('Unvalidated shared provider source/config')
    # Dynamic coordinator module names are declared explicitly; their static
    # local imports then join the same source dependency closure.
    dynamic=[ROOT/CORE/(name+'.py') for name in ('manager','resources','shutdown','registration')]
    python_seeds=[p for p in own+route+calibration_sources+shared+dynamic if p.suffix=='.py']
    dependencies=python_closure(python_seeds,[ROOT,FRAMEWORK])
    paths=set(own+route+calibration_sources+shared)|dependencies
    provenance=json.loads((ROOT/'rsiagent_return_v3/UPSTREAM_PROVENANCE.json').read_text())
    paths.update(FRAMEWORK/name for name in provenance['files'])
    paths.add(ROOT/'rsiagent_return_v3/UPSTREAM_PROVENANCE.json')
    # check() reads these JSON controls, and build_freezes() reads the
    # dependency snapshot independently of the caller's evidence list.
    paths.update((ROOT/'rsi_callable_skill_v5/FREEZE.json',
        ROOT/'rsiagent_return_v3/FREEZE.json',HERE/'DEPENDENCIES.json'))
    for task in manifest()['tasks'].values():paths.update(map(Path,task['public_files']))
    tokenizer=BASE/'nonsecurity-screen2/assets/model'
    paths.update(tokenizer/name for name in ('PROVENANCE.json','tokenizer.json','chat_template.jinja'))
    paths.update(authorization_inputs(validation))
    provenance_path=ROOT/'skill_stream12_20261030/TASK_PROVENANCE.json'
    paths.add(provenance_path)
    paths.update(map(Path,json.loads(provenance_path.read_text())['files']))
    paths.add(ROOT/'skill_stream12_20261030/PUBLIC_TASKS.json')
    paths.add(validation_path)
    paths.update(Path(row['path']) for row in validation['evidence'])
    files=snapshot(paths)
    return records(manifest(),files,snapshot(route),utc=utc(),metadata=dict(
        dependency_collection='static local import closure plus explicit dynamic coordinator and public data',
        provider_profile=profile().summary(),versions=checked['versions'],validation_sha256=sha(validation_path),
        independent_verifier_passed=validation.get('independent_verifier_passed') is True,
        coordinator_capability_not_implied=True))


def write_freezes(records, experiment_path, router_path):
    """Exclusive writer; tests use temporary paths, formal invocation needs authority."""
    experiment_path,router_path=Path(experiment_path),Path(router_path)
    if experiment_path==router_path or experiment_path.exists() or router_path.exists():
        raise RuntimeError('Both new freeze paths must be absent')
    claim(experiment_path,records['experiment'])
    claim(router_path,records['router'])
    return dict(experiment_sha256=sha(experiment_path),router_sha256=sha(router_path))


def freeze():
    built=build_freezes()
    from .model import profile
    if profile().cache_write_in_input not in (True,False):
        raise RuntimeError('Provider input accounting must be resolved')
    if built['experiment']['metadata']['independent_verifier_passed'] is not True:
        raise RuntimeError('Independent verifier approval required before formal freeze')
    return write_freezes(built,HERE/'FREEZE.json',ROOT/'codex_runner_router_v29/FREEZE.json')


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--freeze',action='store_true')
    print(json.dumps(freeze() if parser.parse_args().freeze else check(),ensure_ascii=False))

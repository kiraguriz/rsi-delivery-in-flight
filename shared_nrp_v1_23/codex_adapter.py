"""v1.18: Codex's continuation entry, as Codex asked in COORDINATION_LOG (2026-10-27 21:20Z).

rsi_callable_skill_v2 through codex_runner_router_v13; both are frozen by Codex and bound into this core's freeze.
It keeps the manager's --approval / --preflight interface.
v1.19: unchanged; router_v13 validates against shared_nrp_v1_18's activation, so it refuses a run on this core
until Codex delivers an entry bound to the current one (COORDINATION_LOG, 2026-10-27 22:32Z).
v1.20: rsi_callable_skill_v4 through codex_runner_router_v15, bound to this core, for codex-skill23, as Codex
delivered in COORDINATION_LOG (2026-10-28T04:00:17Z; it replaces the v3/router_v14 entry agreed at 01:35Z).
Same interface.
v1.20 (Claude, 2026-10-29; coordinator: "the Codex adapter picks its entry from the approval, the same way Opus
approvals already work. Codex can then move from v4 to v5 later with no re-preparation and no moving records aside"):
  * An approval without codex_runner, or naming the default rsi_callable_skill_v4, runs the activation-bound entry
    exactly as before: rsi_callable_skill_v4.coordinator_entry.main through router_v15, whose freezes prepare.py
    binds into this core's freeze (both verified unchanged on 2026-10-29). It is an nrp run.
  * Any other codex_runner must match CODEX_RUNNER and is checked before anything of it is imported. Its entrypoint
    {module, freeze_path, freeze_sha256} must bind <runner>/FREEZE.json. router_sha256 must bind the FREEZE.json of
    the one router its coordinator_entry imports. Both shapes are what codex_runner_router_v15/v16 enroll.py send.
    Each freeze must match its sha, every file in it must be unchanged and listed in the approval, and the modules to
    be imported must be among them. The approval must also pass model_route.check, with this activation's
    capability for a direct-provider run. Only then is <runner>.coordinator_entry imported (no shadowing) and its
    main run with the same --approval / --preflight arguments; the router repeats its own checks.
manager.preflight_run runs runner_entry in-process before the subprocess, so an unreviewed or unverifiable runner is
refused before the run ID is consumed.
"""
import argparse
import ast
import importlib
import importlib.util
import json
from pathlib import Path
import re

from .common import HERE, ROOT, sha, verify_files
from .model_route import check as check_model_route, model_route

DEFAULT_RUNNER = 'rsi_callable_skill_v4'
DEFAULT_ENTRY = DEFAULT_RUNNER + '.coordinator_entry'
CODEX_RUNNER = re.compile(r'rsi_callable_skill_v[0-9]{1,2}')
CODEX_ROUTER = re.compile(r'codex_runner_router_v[0-9]{1,2}')


def _bound_freeze(path, expected_sha, approval_files, required):
    """A package freeze the approval binds: its sha, every file in it unchanged and listed in the approval, and the
    modules that will be imported among them."""
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not isinstance(expected_sha, str) or sha(path) != expected_sha:
        raise RuntimeError('Codex runner freeze binding changed: ' + str(path))
    if approval_files.get(str(path)) != expected_sha:
        raise RuntimeError('Approval does not list the freeze: ' + str(path))
    files = json.loads(path.read_text()).get('files')
    if not isinstance(files, dict) or not files:
        raise RuntimeError('Empty Codex runner freeze: ' + str(path))
    verify_files(files)
    for name, digest in files.items():
        if approval_files.get(name) != digest:
            raise RuntimeError('Approval omits a frozen file: ' + name)
    for module_file in required:
        if str(module_file) not in files:
            raise RuntimeError('Freeze does not bind ' + str(module_file))


def _router_of(entry_file):
    """The one router package the runner's coordinator_entry imports (read from its verified source)."""
    tree = ast.parse(Path(entry_file).read_text())
    names = {node.module.split('.')[0] for node in ast.walk(tree)
             if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith('codex_runner_router')}
    names |= {alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
              for alias in node.names if alias.name.startswith('codex_runner_router')}
    if len(names) != 1 or not CODEX_ROUTER.fullmatch(next(iter(names))):
        raise RuntimeError('A Codex runner entry must import exactly one reviewed router')
    return names.pop()


def runner_entry(approval, cfg=None):
    """The coordinator entry module an approval's Codex runner resolves to, after every binding check.

    None means the activation-bound default (no codex_runner, or rsi_callable_skill_v4), run as before. cfg is the
    activation; a direct-provider run also needs its direct_model_provider_allowed.
    """
    route = model_route(approval)
    name = approval.get('codex_runner')
    if name is None or name == DEFAULT_RUNNER:
        if route != 'nrp':
            raise RuntimeError('The activation-bound v4 entry sends through the NRP broker; '
                               'a direct-provider run names its own codex_runner')
        return None
    if not isinstance(name, str) or not CODEX_RUNNER.fullmatch(name):
        raise RuntimeError('Unreviewed Codex runner')
    package = ROOT / name
    entry = approval.get('entrypoint') if isinstance(approval.get('entrypoint'), dict) else {}
    files = approval.get('files') if isinstance(approval.get('files'), dict) else {}
    if entry.get('module') != name + '.adapter' or entry.get('freeze_path') != str(package / 'FREEZE.json'):
        raise RuntimeError('Codex runner entrypoint binding changed')
    try:
        _bound_freeze(package / 'FREEZE.json', entry.get('freeze_sha256'), files,
                      (package / '__init__.py', package / 'coordinator_entry.py', package / 'adapter.py'))
        router = _router_of(package / 'coordinator_entry.py')
        _bound_freeze(ROOT / router / 'FREEZE.json', approval.get('router_sha256'), files,
                      (ROOT / router / '__init__.py', ROOT / router / 'router.py'))
    except (OSError, ValueError, SyntaxError) as exc:
        raise RuntimeError('Unverifiable Codex runner: ' + type(exc).__name__ + ': ' + str(exc)) from None
    check_model_route(approval, cfg)
    for module, origin in ((name + '.coordinator_entry', package / 'coordinator_entry.py'),
                           (router + '.router', ROOT / router / 'router.py')):
        spec = importlib.util.find_spec(module)
        if spec is None or Path(spec.origin).resolve() != origin.resolve():
            raise RuntimeError('Shadowed Codex runner module: ' + module)
    return name + '.coordinator_entry'


def main():
    """The manager's child entry: the same --approval / --preflight arguments go on to the selected entry's main."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--approval')
    args, _ = parser.parse_known_args()
    entry = None
    if args.approval and Path(args.approval).is_file():
        try:
            approval = json.loads(Path(args.approval).read_text())
            if not isinstance(approval, dict):
                raise RuntimeError('An approval is a JSON object')
            named = approval.get('codex_runner') not in (None, DEFAULT_RUNNER)
            entry = runner_entry(approval, json.loads((HERE / 'ACTIVATION.json').read_text()) if named else None)
        except (OSError, ValueError, RuntimeError) as exc:
            raise SystemExit('Codex adapter refused: ' + str(exc)) from None
    importlib.import_module(entry or DEFAULT_ENTRY).main()


if __name__ == '__main__':
    main()

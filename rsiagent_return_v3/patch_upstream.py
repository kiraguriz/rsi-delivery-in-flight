"""Make an auditable working copy of the pinned official framework.

The pristine git checkout is never edited. This patch only adds explicit absent
limits and optional environment/model seams; the role algorithms remain upstream.
"""
from __future__ import annotations

import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
RUNTIME = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/rsiagent-return-v3')
UPSTREAM = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/rsiagent-return-v1/upstream')
FRAMEWORK = RUNTIME / 'framework'
COMMIT = '4d7ef43770dda341fccd9a5743db92407687c615'

LIMITS = '''"""Absent execution ceilings are explicit None; finite defaults are unchanged."""
import math

def ceiling(value):
    if value is None:
        return math.inf
    if isinstance(value, bool) or value <= 0:
        raise ValueError("An execution ceiling must be positive or None")
    return value

def remaining(value, used):
    return None if value is None else value - used

def exhausted(value):
    return value is not None and value <= 0

def reached(value, used):
    return value is not None and used >= value

def minimum_limit(*values):
    finite = [value for value in values if value is not None]
    return min(finite) if finite else None

def fraction_threshold(value, fraction):
    return math.inf if math.isinf(value) else int(value * fraction)
'''


def build(*, refresh=False):
    identity = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=UPSTREAM, text=True).strip()
    dirty = subprocess.check_output(['git', 'status', '--porcelain'], cwd=UPSTREAM, text=True)
    if identity != COMMIT or dirty.strip():
        raise RuntimeError('Pristine upstream identity changed')
    if FRAMEWORK.exists():
        if not refresh or (HERE/'FREEZE.json').exists():
            raise FileExistsError('A frozen/existing framework cannot be silently replaced')
        prior = json.loads((HERE/'UPSTREAM_PROVENANCE.json').read_text())
        actual = {str(p.relative_to(FRAMEWORK)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in FRAMEWORK.rglob('*') if p.is_file()
                  and '__pycache__' not in p.parts and p.suffix != '.pyc'}
        if actual != prior['files']:
            raise RuntimeError('Working framework has changes outside its recorded patch')
    else:
        shutil.copytree(UPSTREAM, FRAMEWORK, ignore=shutil.ignore_patterns('.git', '__pycache__', '*.pyc'))
    changes = {}

    def edit(rel, pairs):
        path = FRAMEWORK / rel
        original = (UPSTREAM/rel).read_text()
        value = original
        for old, new, count in pairs:
            actual = value.count(old)
            if actual != count:
                raise RuntimeError(f'{rel}: expected {count} patch sites, found {actual}: {old[:100]}')
            value = value.replace(old, new)
        path.write_text(value)
        changes[rel] = ''.join(difflib.unified_diff(original.splitlines(True), value.splitlines(True),
                                                  fromfile='a/'+rel, tofile='b/'+rel))

    edit('core/loop.py', [
        ('from llm.client import pop_last_reasoning as _pop_last_reasoning, parse_object',
         'from llm.client import pop_last_reasoning as _pop_last_reasoning, parse_object\nfrom core.execution_limits import ceiling, reached, fraction_threshold', 1),
        ('budget = iters_budget or cfg.max_iters', 'budget = ceiling(cfg.max_iters if iters_budget is None else iters_budget)', 1),
        ('wall_cap = wall_budget or cfg.wall_clock_secs', 'wall_cap = ceiling(cfg.wall_clock_secs if wall_budget is None else wall_budget)', 1),
        ('int(budget * cfg.commit_frac)', 'fraction_threshold(budget, cfg.commit_frac)', 3),
        ('if dry >= cfg.max_consec_dry:', 'if reached(cfg.max_consec_dry, dry):', 1),
        ('if degen >= cfg.max_consec_degen:', 'if reached(cfg.max_consec_degen, degen):', 1),
        ('if repeats >= cfg.max_consec_repeat:', 'if reached(cfg.max_consec_repeat, repeats):', 1),
        ('if dones >= cfg.max_consec_done:', 'if reached(cfg.max_consec_done, dones):', 4),
        ('    t0 = time.time()\n    budget =',
         '    program_executor = program_executor or getattr(vm, "model_program", None)\n    look_fetcher = look_fetcher or getattr(vm, "fetch_look_image", None)\n    t0 = time.time()\n    budget =', 1),
    ])
    edit('core/verifier.py', [
        ('    configured_wall = float(getattr(verifier_cfg, "wall_clock_secs", 86400) or 86400)',
         '    from core.execution_limits import ceiling\n    configured_wall = ceiling(verifier_cfg.wall_clock_secs)', 1),
        ('AgenticVerifierExecutor(\n            vm,',
         'getattr(vm, "make_verifier_executor", AgenticVerifierExecutor)(\n            vm,', 2),
    ])
    edit('explore/practice_loop.py', [
        ('from core.loop import run_attempt', 'from core.loop import run_attempt\nfrom core.execution_limits import remaining, exhausted', 1),
        ('remaining_iters = phase_cfg.max_iters - used_iters', 'remaining_iters = remaining(phase_cfg.max_iters, used_iters)', 1),
        ('remaining_wall = phase_cfg.wall_clock_secs - used_wall', 'remaining_wall = remaining(phase_cfg.wall_clock_secs, used_wall)', 1),
        ('if remaining_iters <= 0 or remaining_wall <= 0:', 'if exhausted(remaining_iters) or exhausted(remaining_wall):', 1),
        ('    cfg.history_keep_pairs = 0\n',
         '    if cfg.max_iters is not None:\n        cfg.history_keep_pairs = 0\n', 1),
    ])
    edit('llm/client.py', [
        ('_client = None\n', '_client = None\n_TRANSPORT = None\n\ndef install_transport(transport):\n    """Explicit provider adapter; default OpenRouter behavior stays unchanged."""\n    global _TRANSPORT\n    _TRANSPORT = transport\n\n', 1),
        ('    messages = _request_messages(system, user, history=history, image=image)\n',
         '    if _TRANSPORT is not None:\n        return _TRANSPORT(model=model, system=system, user=user, max_tokens=max_tokens,\n            temperature=temperature, reasoning_effort=reasoning_effort, history=history,\n            image=image, reasoning_max_tokens=reasoning_max_tokens, top_p=top_p,\n            provider_order=provider_order, provider_allow_fallbacks=provider_allow_fallbacks,\n            provider_require_parameters=provider_require_parameters, json_object=json_object)\n    messages = _request_messages(system, user, history=history, image=image)\n', 1),
    ])
    edit('explore/phase1_wave.py', [
        ('from core.trace import ArtifactSink', 'from core.trace import ArtifactSink\nfrom core.execution_limits import remaining, exhausted', 1),
        ('remaining_iters = phase_cfg.max_iters - used_iters', 'remaining_iters = remaining(phase_cfg.max_iters, used_iters)', 1),
        ('remaining_wall = phase_cfg.wall_clock_secs - used_wall', 'remaining_wall = remaining(phase_cfg.wall_clock_secs, used_wall)', 1),
        ('if remaining_iters <= 0 or remaining_wall <= 0:', 'if exhausted(remaining_iters) or exhausted(remaining_wall):', 1),
    ])
    edit('explore/practice_evidence_recovery.py', [
        ('from explore import target_learning as V',
         'from explore import target_learning as V\nfrom core.execution_limits import minimum_limit, remaining, exhausted, reached', 1),
        ('candidate = Path(saved[\'candidate_dir\']) if saved else None',
         'candidate = Path(saved[\'candidate_dir\']) if saved.get(\'candidate_dir\') else None', 1),
        ("    if saved:\n        context +=", "    if saved.get('verifier_history'):\n        context +=", 1),
        ('verifier_wall_cap = min(verifier_role.wall_clock_secs,',
         'verifier_wall_cap = minimum_limit(verifier_role.wall_clock_secs,', 1),
        ('require(actor_used < actor_cfg.max_iters and actor_wall < actor_cfg.wall_clock_secs,',
         'require(not reached(actor_cfg.max_iters, actor_used) and not reached(actor_cfg.wall_clock_secs, actor_wall),', 1),
        ('remaining_wall = actor_cfg.wall_clock_secs - actor_wall - (time.monotonic() - started)',
         'remaining_wall = remaining(actor_cfg.wall_clock_secs, actor_wall + (time.monotonic() - started))', 1),
        ("require(remaining_wall > 0, 'Actor setup exhausted remaining budget')",
         "require(not exhausted(remaining_wall), 'Actor setup exhausted remaining budget')", 1),
        ('max_iters=actor_cfg.max_iters - actor_used,',
         'max_iters=remaining(actor_cfg.max_iters, actor_used),', 1),
        ('require(verifier_used < verifier_role.max_iters and\n                    verifier_wall < verifier_wall_cap,',
         'require(not reached(verifier_role.max_iters, verifier_used) and\n                    not reached(verifier_wall_cap, verifier_wall),', 1),
        ('remaining_wall = verifier_wall_cap - verifier_wall - (time.monotonic() - started)',
         'remaining_wall = remaining(verifier_wall_cap, verifier_wall + (time.monotonic() - started))', 1),
        ("require(remaining_wall > 0, 'Verifier setup exhausted remaining budget')",
         "require(not exhausted(remaining_wall), 'Verifier setup exhausted remaining budget')", 1),
        ('iters_budget=verifier_role.max_iters-verifier_used,',
         'iters_budget=remaining(verifier_role.max_iters, verifier_used),', 1),
    ])
    (FRAMEWORK/'core/execution_limits.py').write_text(LIMITS)
    changes['core/execution_limits.py'] = ''.join(difflib.unified_diff([], LIMITS.splitlines(True),
                                               fromfile='/dev/null', tofile='b/core/execution_limits.py'))
    (HERE/'UPSTREAM.patch').write_text(''.join(changes.values()))
    manifest = {
        'schema': 'rsiagent-upstream-patch/1', 'upstream_commit': COMMIT,
        'upstream': str(UPSTREAM), 'framework': str(FRAMEWORK),
        'modified_files': list(changes),
        'files': {str(p.relative_to(FRAMEWORK)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in sorted(FRAMEWORK.rglob('*')) if p.is_file()
                  and '__pycache__' not in p.parts and p.suffix != '.pyc'},
    }
    (HERE/'UPSTREAM_PROVENANCE.json').write_text(json.dumps(manifest, indent=2)+'\n')
    return manifest


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--refresh', action='store_true')
    result = build(refresh=parser.parse_args().refresh)
    print(json.dumps({'upstream_commit': result['upstream_commit'],
                      'files': len(result['files']), 'modified_files': result['modified_files']}))

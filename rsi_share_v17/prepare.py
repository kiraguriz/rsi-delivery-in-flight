"""Freeze v17's retained-runtime Verifier successor and its engineering validation records.
Inherited v16 freeze (v15's freeze with PREREGISTRATION_ADDENDUM_V16_CPA.zh-CN.md, the CPA profile in place of the official
one, and the shared CPA ledger's code, claude_platform_v1/accounting.py, which the adapter and calibrate.py import;
the official profile is hashed too, for the dry run's v15 parts). Freeze v15 (v14's freeze with PREREGISTRATION_V15.zh-CN.md, v15's rules; v14: v13's freeze with
PREREGISTRATION_ADDENDUM_5.zh-CN.md; v13: v12's freeze, whose package also holds
campaign.py and PREREGISTRATION_ADDENDUM_4.zh-CN.md; v9's:
v8's plus the screening task and screen.py; v10 and v11 change the Verifier's scratch and the container helpers in
tb2.py) for its real runs (offline: no model request, container or VM).

The freeze binds every pilot source, the preregistration and test record; Codex's frozen v3 (its FREEZE.json and
every file it lists: framework, transport, Docker guest, grader glue, Harbor, tokenizer assets); the v8 note
board; this task's public and grader files (hashed for identity only, never read into a role); and the public
instructions the fence reads. The README and dry-run records stay outside it, so later notes on them do not
unbind a rerun.

v7: also every source and provider profile of the provider layer and this package's Verifier profiles. v8: the
provider layer is model_providers_v2 (code only); the Luna profile it reads, model_providers_v1/providers/
gpt-6-luna.toml, is bound by itself.

    <venv>/python -B -m rsi_share_v17.prepare [--freeze]
"""
import json
from pathlib import Path

from rsiagent_return_v3.prepare import verify_files
from rsiagent_return_v3.records import claim, sha, utc
from . import fence, protocol
from .adapter import manifest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CODEX_V3 = ROOT / 'rsiagent_return_v3/FREEZE.json'
PROVIDERS = ROOT / 'model_providers_v2'          # v8: the provider code
# v8: the profile is still the one coordinator v1.20 reads (model_providers_v1/providers), bound by itself
PROFILE_FILE = ROOT / 'model_providers_v1' / 'providers' / f'{protocol.PROVIDER}.toml'


def _own(path):
    parts = path.relative_to(HERE).parts
    return (path.is_file() and '__pycache__' not in parts and not parts[0].startswith('dry_run')
            and (path.suffix in ('.py', '.yaml') or path.name.startswith('PREREGISTRATION')
                 or path.name in ('TEST_RESULTS.txt', 'REVIEW_SYNTHESIS.zh-CN.md', 'SCREENING_PLAN.zh-CN.md',
                                  'VALIDATION_PLAN.json', 'VALIDATION.json', 'CONTEXT_AUDIT.json',
                                  'PREDECESSOR_HASHES.json', 'AFFECTED_TEST_RESULTS.txt')))


def files():
    bound = dict(json.loads(CODEX_V3.read_text())['files'])
    verify_files(bound)
    bound[str(CODEX_V3)] = sha(CODEX_V3)
    paths = [p for p in HERE.rglob('*') if _own(p)]
    paths += sorted(p for p in PROVIDERS.rglob('*') if p.is_file() and '__pycache__' not in p.parts
                    and p.suffix in ('.py', '.toml'))
    paths.append(PROFILE_FILE)
    paths += [ROOT / 'model_providers_v1' / 'providers' / 'gpt-6-luna.toml',          # v16: the dry run's v15 parts
              ROOT / 'claude_platform_v1' / '__init__.py', ROOT / 'claude_platform_v1' / 'accounting.py']
    paths += sorted((ROOT / 'share_as_you_go_v8').glob('*.py'))
    paths += [p for p in protocol.TASK_DIR.rglob('*') if p.is_file()]
    for root in protocol.SCREEN_TASKS.values():   # v9: the screening tasks, hashed for identity only
        paths += sorted(p for p in root.rglob('*') if p.is_file())
    for root in fence.PUBLIC_ROOTS:
        paths += sorted(Path(root).glob('*/instruction.md'))
    for p in paths:
        bound[str(p.resolve())] = sha(p)
    return bound


def freeze():
    if (HERE / 'FREEZE.json').exists():
        raise RuntimeError('The pilot is already frozen')
    if protocol.PROFILE.cache_write_in_input not in (True, False):
        raise RuntimeError('Set usage.cache_write_in_input in the provider profile first (live_probe.py A3b)')
    results = (HERE / 'TEST_RESULTS.txt').read_text()
    if not results.rstrip().endswith('OK'):
        raise RuntimeError('Offline tests must pass first')
    record = dict(schema='rsi-share-freeze/1', utc=utc(), entry_module='rsi_share_v17.adapter', protocol=manifest(),
                  files=files())
    claim(HERE / 'FREEZE.json', record)
    return dict(files=len(record['files']), sha256=sha(HERE / 'FREEZE.json'))


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--freeze', action='store_true')
    print(json.dumps(freeze() if p.parse_args().freeze else dict(files=len(files())), ensure_ascii=False))

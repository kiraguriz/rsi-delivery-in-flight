"""Read-only selection from old aggregate rewards; freeze before any overnight task."""
import hashlib
import json
from pathlib import Path
import random

from rsiagent_return_v3.records import claim, sha, tree, utc
from rsiagent_return_v3.prepare import verify_files
from . import protocol as p


def build_plan():
    source = p.ROOT/'rsi_share_round2_20261101/FINAL_ANALYSIS.json'
    old = json.loads(source.read_text())['final']['detail']
    rows = []
    for b in old:
        n = sum(b['exam'][a]['scored'] for a in p.ARMS)
        successes = sum(b['exam'][a]['success'] for a in p.ARMS)
        rows.append(dict(block=b['block'], success=successes, scored=n, rate=successes/n,
                         root=b['runs'][-1]))
    selected = sorted(rows, key=lambda x:(x['rate'],x['block']))[:3]
    pairs = []
    material = {}
    for b in selected:
        for arm in p.ARMS:
            key = f'b{b["block"]:02d}-{arm}'
            root = Path(b['root'])/'phase1'/arm/'memory' if arm != 'empty' else None
            frozen=tree(root) if root else {}
            if root:
                expected=json.loads((root.parent/'PHASE1_RESULT.json').read_text())['memory_manifest']
                if not frozen or frozen!={n:x['sha256'] for n,x in expected.items()}:
                    raise RuntimeError(f'Old frozen memory is absent or changed: {key}')
            material[key] = dict(root=str(root) if root else None, files=frozen)
            for rep in range(1,p.REPLICATES+1):
                pairs.append(dict(pair=f'{key}-r{rep}', block=b['block'], memory=arm,
                                  material=key, replicate=rep, seed=2026110100+b['block']*10+rep))
    rng = random.Random(20261101)
    rng.shuffle(pairs)
    positions = []
    for i,pair in enumerate(pairs):
        caps = p.CAPS if i%2 == 0 else tuple(reversed(p.CAPS))
        for cap in caps:
            positions.append(dict(pair, id=f'{pair["pair"]}-m{cap//60}', cap_seconds=cap))
    return dict(schema='luna-budget-comparison/1', prepared=utc(), authorization=p.AUTHORIZATION,
        source=str(source), source_sha256=sha(source), selection_rule='lowest total success/scored across all 4 conditions; ties by original block number; official six blocks only',
        all_old_blocks=rows, selected=selected, materials=material, positions=positions,
        workers=p.WORKERS, work_seconds=p.WORK_SECONDS, admission_seconds=p.ADMISSION_SECONDS,
        cleanup_seconds=p.CLEANUP_SECONDS, limits=p.LIMITS, calibration_limits=p.CALIBRATION_LIMITS,
        primary='confirmed native successes / started positions, with scored/interruptions/missing separately; compare 900 vs 3600',
        exploratory_selection=True, old_results_reference_only=True,
        shared_memory_updates=False, new_practice=False, official_scores_visible_only_after_public_lock=True)


def files():
    old = p.ROOT/'rsi_share_v17/FREEZE.json'
    bound = json.loads(old.read_text())['files']; verify_files(bound)
    bound[str(old)] = sha(old)
    bound[p.PROFILE.path] = p.PROFILE.sha256
    for name in ('rsi_share_v19','cpa_platform_v2','claude_platform_v1','prompt_cache_v1'):
        for path in (p.ROOT/name).rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and (path.suffix in ('.py','.toml') or path.name in ('PLAN.json','PREREGISTRATION.zh-CN.md','TEST_RESULTS.txt')):
                bound[str(path.resolve())] = sha(path)
    plan = json.loads((p.HERE/'PLAN.json').read_text())
    bound[plan['source']] = plan['source_sha256']
    for item in plan['materials'].values():
        for name,digest in item['files'].items():
            bound[str(Path(item['root'])/name)] = digest
    return bound


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--freeze',action='store_true');args=parser.parse_args()
    if args.freeze:
        if not (p.HERE/'TEST_RESULTS.txt').read_text().rstrip().endswith('OK'):
            raise RuntimeError('Offline tests must pass')
        claim(p.HERE/'FREEZE.json',dict(schema='rsi-budget-freeze/1',utc=utc(),files=files(),runner=p.RUNNER))
        print(json.dumps(dict(frozen=True,files=len(files()),sha256=sha(p.HERE/'FREEZE.json'))))
    else:
        plan=build_plan();claim(p.HERE/'PLAN.json',plan)
        print(json.dumps(dict(selected=plan['selected'],positions=len(plan['positions'])),ensure_ascii=False))

"""Lock offline predictions from a B-line screen selection."""
import argparse
import hashlib
import json
import math
import os
import random
import statistics
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from bline_predict_v1_20261114.predict import beta_midpoints, scaled
from mechanism_model_v1_20261113 import fit
from rsi_bline_design_v2_20261118 import power, power2
from rsi_bline_v2_20261118 import judgment, plan
from task_screen_bline_v2_20261118.rule import USED_BEFORE

SEED, TRIALS = 20261118, 1500
MEDIAN_DRAWS = 4096
LIMITS = {
    'tune-mjcf': 900, 'pytorch-model-cli': 900, 'largest-eigenval': 900,
    'code-from-image': 1200, 'git-multibranch': 900, 'sparql-university': 900,
    'llm-inference-batching-scheduler': 1800, 'build-pmars': 900,
}
# The mechanism model has no attempts at effort none; such a cell borrows the low pool (scaled to its screen p).
POOL_OF = dict(high='medium', none='low')
METRICS = ('seconds', 'successes', 'work', 'calibrated')
GAP = ('模型里是“做对”触发写手，真实系统是检查员放行的 done 触发，来源可能是错的。'
       'none 档位没有模型数据，借 low 的池、按筛查的做对率缩放。')


def merged(selections):
    """One selection from the screen's batches: every batch's results; the cells taken in order, as the last batch
    that names both batches' cells (all_taken) gives them, else each batch's taken in turn."""
    results, taken, every = {}, [], None
    for selection in selections:
        if set(results) & set(selection['results']):
            raise ValueError('Two selections report one screen cell')
        results.update(selection['results'])
        taken += selection['taken']
        every = selection.get('all_taken', every)
    return dict(results=results, taken=taken if every is None else every)


def selected_points(selection):
    points = {}
    seen_tasks = set()
    for screen_id in selection['taken']:
        cell = plan.formal_cell(screen_id)
        result = selection['results'][screen_id]
        task, effort = result['task'], result['effort']
        if (cell not in plan.POINTS or cell == plan.DEV
                or (task, effort) != (plan.POINTS[cell]['task'], plan.POINTS[cell]['effort'])):
            raise ValueError(f'Selection does not match formal plan: {screen_id}, {task}, {effort}')
        if task in seen_tasks:
            raise ValueError(f'Task selected twice: {task}')
        seen_tasks.add(task)
        for wave in ('first', 'with_note'):
            tally = result[wave]
            if not 0 <= tally['right'] <= tally['graded'] <= tally['started']:
                raise ValueError(f'Invalid counts: {screen_id}/{wave}')
        first = result['first']
        points[cell] = dict(task=task, effort=effort, screen=result,
                            beta=(1 + first['right'], 1 + first['graded'] - first['right']))
    return points


def screen_comparison(screen, pools, usefulness, seed):
    """Attempt-level time diagnostics use a separate stream and the posterior median p."""
    rng = random.Random(seed)
    durations = {
        'first': [pools.no_note(rng)[1] for _ in range(MEDIAN_DRAWS)],
        'with_note': [power.start_with_note(pools, rng, pools.note_factor(rng), usefulness)[1]
                      for _ in range(MEDIAN_DRAWS)],
    }
    result = {}
    for wave, draws in durations.items():
        observed = screen[wave]['median_active_seconds']
        estimated = statistics.median(draws)
        result[wave] = dict(model_median_seconds=estimated, screen_median_seconds=observed,
                            screen_over_model=None if observed is None else observed / estimated)
    return result


def contrasts(blocks, left, right):
    """One value per eligible block. Positive favors left in the one-sided tests."""
    paired = [(b[left], b[right]) for b in blocks if right in b]
    values = {key: [math.log(b[key] / a[key]) for a, b in paired]
              for key in ('seconds', 'work', 'calibrated')}
    if right != plan.SERIAL:
        values['successes'] = [a['successes'] - b['successes'] for a, b in paired]
    return values


def effects(values):
    return {key: statistics.fmean(d) if key == 'successes' else math.exp(-statistics.fmean(d))
            for key, d in values.items()}


def distributions(rows):
    """Replace each scalar in a trial record by its empirical prediction interval."""
    if isinstance(rows[0], dict):
        return {k: distributions([row[k] for row in rows]) for k in rows[0]}
    ordered = sorted(rows)
    return {name: judgment.percentile(ordered, q)
            for name, q in [('p05', .05), ('median', .5), ('p95', .95)]}


def simulate_point(by_p, fixed_per_group, orders, usefulness, rng, trials):
    records, primary = [], []
    for _ in range(trials):
        pools = rng.choice(by_p)
        blocks = []
        for order in orders:
            block = {}
            for arm in order:
                g = power.group(pools, rng, arm, usefulness)
                g['calibrated'] = g['work'] + fixed_per_group
                block[arm] = g
            blocks.append(block)

        main = contrasts(blocks, plan.FINISH, plan.NEW)
        primary.append(main)
        means = {}
        for arm in power.ARMS:
            groups = [block[arm] for block in blocks if arm in block]
            means[arm] = {k: statistics.fmean(g[k] for g in groups) for k in ('seconds', 'successes')}
        records.append(dict(
            primary=effects(main), wave=effects(contrasts(blocks, plan.FINISH, plan.ROUND)),
            sequential={arm: effects(contrasts(blocks, arm, plan.SERIAL)) for arm in (plan.NEW, plan.FINISH)},
            group_means=means,
            eight_blocks_hours=sum(g['seconds'] for b in blocks for g in b.values()) / 3600))
    return distributions(records), primary


def pool(primary, cells, trials):
    counts = {key: dict(seconds=0, successes=0, tokens=0, time_and_successes=0)
              for key in ('work', 'calibrated')}
    pairs = plan.BLOCKS * len(cells)
    sufficient = (pairs >= judgment.MIN_PAIRS and len(cells) >= judgment.MIN_TASKS
                  and plan.BLOCKS >= judgment.MIN_PER_TASK)
    records = []
    for i in range(trials):
        if not cells:
            break
        # Every task has exactly eight pairs, so each block has weight 1/(8 * tasks).
        values = {k: [d for cell in cells for d in primary[cell][i][k]] for k in METRICS}
        records.append(effects(values))
        if sufficient:
            p = {k: power2.sign_flip_p(ds) for k, ds in values.items()}
            for key, count in counts.items():
                passed = power2.holm(dict(seconds=p['seconds'], successes=p['successes'], tokens=p[key]),
                                     alpha=judgment.ALPHA)
                for endpoint in passed:
                    count[endpoint] += 1
                count['time_and_successes'] += {'seconds', 'successes'} <= passed
    return dict(cells=cells, pairs=pairs, sufficient=sufficient,
                primary=distributions(records) if records else None,
                pass_probability={k: {name: n / trials for name, n in count.items()} for k, count in counts.items()})


def predict(selection_bytes, trials=TRIALS, seed=SEED):
    """selection_bytes: one SELECTION.json, or a list of them (the screen's batches, in order)."""
    if trials < 1:
        raise ValueError('trials must be positive')
    batches = [selection_bytes] if isinstance(selection_bytes, bytes) else list(selection_bytes)
    selection = merged([json.loads(b) for b in batches])
    points = selected_points(selection)
    cells = list(points)
    points[plan.DEV] = dict(task=plan.POINTS[plan.DEV]['task'], effort='low', screen=None,
                            beta=power.POINTS['sched-low']['beta'])
    table = json.loads((power.MODEL / 'ATTEMPTS.json').read_bytes())
    medium_failures = fit.pools(table, 'medium').failure_lengths
    pool_efforts = sorted({POOL_OF.get(p['effort'], p['effort']) for p in points.values()})
    bases = {e: fit.pools(table, e, borrow_failures=medium_failures) for e in pool_efforts}
    fixed = {e: power2.fixed_part(table, e)[0] for e in pool_efforts}
    per_cell = {}
    primary = {'1': {}, '0.5': {}}
    for cell, point in points.items():
        task, effort, screen = point['task'], point['effort'], point['screen']
        source = POOL_OF.get(effort, effort)
        seconds = LIMITS[task]
        factor = seconds / 1800
        ps = beta_midpoints(*point['beta'], 20)
        p_median, = beta_midpoints(*point['beta'], 1)
        by_p = [scaled(bases[source], factor, p) for p in ps]
        median_pool = scaled(bases[source], factor, p_median)
        row = dict(task=task, effort=effort, pool_effort=source, limit_seconds=seconds,
                   beta=point['beta'], p_midpoints=ps, p_median=p_median, scenarios={})
        if screen is not None:
            row['screen'] = {'note_blocks': screen['note_blocks']}
            for wave in ('first', 'with_note'):
                tally = screen[wave]
                row['screen'][wave] = dict(tally, share_right=tally['right'] / tally['graded']
                                           if tally['graded'] else None)
        for u in ((1.,) if cell == plan.DEV else (1., .5)):
            key = f'{u:g}'
            summary, main = simulate_point(by_p, power.N * fixed[source] * factor,
                                           plan.schedule(plan.POINTS[cell]['seed']), u,
                                           random.Random(f'{seed}/{cell}/{key}'), trials)
            row['scenarios'][key] = summary
            if screen is not None:
                primary[key][cell] = main
                summary['duration_check'] = screen_comparison(screen, median_pool, u, f'{seed}/{cell}/duration')
        per_cell[cell] = row
    fresh = [cell for cell in cells if points[cell]['task'] not in USED_BEFORE]
    pooled = {key: dict(all_selected=pool(data, cells, trials), without_previously_used=pool(data, fresh, trials))
              for key, data in primary.items()}
    development = per_cell.pop(plan.DEV)
    digests = [hashlib.sha256(b).hexdigest() for b in batches]
    return dict(selection_sha256=digests[0] if len(digests) == 1 else digests, taken=selection['taken'],
                seed=seed, trials=trials, duration_draws=MEDIAN_DRAWS, formal_scores_read=False,
                model='mechanism_model_v1_20261113（未改动）；组模拟来自 rsi_bline_design_v2_20261118.power。',
                known_gap=GAP, test_method='通过概率使用单侧符号翻转检验的正态近似，三项 Holm 0.05。正式判断使用精确置换检验，'
                            '固定每题先跑在途送达的块数；近似不固定这一点，比正式检验略乐观。',
                fixed_seconds_per_attempt=fixed, selected=per_cell, development={plan.DEV: development}, pooled=pooled)


def lock(selection, out, trials=TRIALS, seed=SEED):
    target = out / 'PREDICTIONS.json'
    if target.exists():
        raise FileExistsError(target)
    paths = [selection] if isinstance(selection, Path) else list(selection)
    value = predict([path.read_bytes() for path in paths] if len(paths) > 1 else paths[0].read_bytes(), trials, seed)
    out.mkdir(parents=True, exist_ok=True)
    # Publish complete JSON in one operation. Concurrent writers cannot replace it.
    with tempfile.NamedTemporaryFile(dir=out, mode='w', encoding='utf-8', delete=False) as f:
        tmp = Path(f.name)
        try:
            value['written_utc'] = datetime.now(timezone.utc).isoformat()
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.link(tmp, target)
        finally:
            tmp.unlink()
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--selection', type=Path, required=True, action='append',
                        help='SELECTION.json of each screen batch, first batch first')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--trials', type=int, default=TRIALS)
    parser.add_argument('--seed', type=int, default=SEED)
    args = parser.parse_args(argv)
    try:
        print(lock(args.selection, args.out, args.trials, args.seed))
    except FileExistsError as error:
        parser.exit(1, f'预测文件已存在：{error}\n')


if __name__ == '__main__':
    main()

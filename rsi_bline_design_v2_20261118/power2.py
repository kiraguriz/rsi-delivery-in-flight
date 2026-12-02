"""Power of the plan as it stands after the debate with the reviewer (FINAL_PLAN.zh-CN.md), offline, no model call.

What changed against power.py, each on the reviewer's point (2026-11-18):
  - the judged pairs are those of the new tasks only; the scheduler is a separate replication and is not pooled
  - three or four new tasks, eight blocks each (24 or 32 pairs)
  - the test is the paired sign-flip test on the equal-weight mean over tasks (here by its normal approximation,
    p = 1 - Phi(sum d / sqrt(sum d^2)), with equal blocks per task), three tests under Holm: time, in-group successes,
    tokens
  - tokens two ways. 'work': the attempts' own seconds, as power.py (optimistic at low: 0.74 predicted against 0.96
    observed for on_finish over round). 'calibrated': a fixed part per attempt is added so that the model's
    on_finish over round ratio on the scheduler equals the observed token ratio at that effort (0.96 at low over the 7
    pairs of v3, 0.85 at medium over the 20 pairs of 11/09); the same fixed part, scaled with the task's limit, is
    then used for every arm.

Still the model's: an attempt that succeeds is the source (the real trigger is a Verifier-approved done, which may
be wrong), a note helps as on the scheduler unless usefulness says otherwise, blocks are independent draws.

    python -m rsi_bline_design_v2_20261118.power2        # writes POWER2.json
"""
import json
import math
import random
import statistics
from pathlib import Path

from bline_predict_v1_20261114.predict import beta_midpoints, scaled
from mechanism_model_v1_20261113 import fit

from .power import ARMS, MODEL, group

HERE = Path(__file__).resolve().parent
OBSERVED = dict(low=.96, medium=.85)            # tokens, on_finish over round, on the scheduler
NEW_TASKS = {
    'low-hard': dict(effort='low', seconds=900, beta=(2, 4)),
    'low-easy': dict(effort='low', seconds=900, beta=(4, 2)),
    'medium-hard': dict(effort='medium', seconds=900, beta=(2, 4)),
    'medium-easy': dict(effort='medium', seconds=1200, beta=(4, 2)),
}
P_KEPT = (.25, .75)                             # the screen keeps 3 to 9 of 12


def fixed_part(table, effort, runs=3000):
    """Seconds-equivalent of tokens an attempt costs whatever its length, on the scheduler at this effort."""
    pools = fit.pools(table, effort, borrow_failures=fit.pools(table, 'medium').failure_lengths)
    work = {arm: statistics.mean(group(pools, random.Random(f'fixed-{effort}-{arm}-{j}'), arm, 1.)['work']
                                 for j in range(runs)) for arm in ('round', 'on_finish')}
    r = OBSERVED[effort]
    return max((r * work['round'] - work['on_finish']) / (8 * (1 - r)), 0.), work


def sims(table, name, task, usefulness, fixed, runs, seed, slices=20):
    base = fit.pools(table, task['effort'], borrow_failures=fit.pools(table, 'medium').failure_lengths)
    factor = task['seconds'] / 1800.
    out = []
    for i, p in enumerate(q for q in beta_midpoints(*task['beta'], slices) if P_KEPT[0] <= q <= P_KEPT[1]):
        pools = scaled(base, factor, p)
        by_arm = {}
        for arm in ARMS:
            gs = [group(pools, random.Random(f'{seed}-{name}-{i}-{arm}-{j}'), arm, usefulness) for j in range(runs)]
            for g in gs:
                g['tokens'] = g['work'] + 8 * fixed[task['effort']] * factor
            by_arm[arm] = gs
        out.append(by_arm)
    return out


def sign_flip_p(d):
    s2 = sum(x * x for x in d)
    return 1. if not s2 else .5 * math.erfc(sum(d) / math.sqrt(s2) / math.sqrt(2))


def holm(tests, alpha=.05):
    passed, ranked = set(), sorted(tests, key=tests.get)
    for i, name in enumerate(ranked):
        if tests[name] > alpha / (len(ranked) - i) + 1e-12:
            break
        passed.add(name)
    return passed


def scenario(table, fixed, tasks, usefulness, token_key, blocks=8, runs=300, trials=1500, seed=2026111802):
    by_task = {name: sims(table, name, NEW_TASKS[name], usefulness, fixed, runs, seed) for name in tasks}
    rng = random.Random(f'{seed}-{len(tasks)}-{usefulness}-{token_key}')
    passes = dict(time=0, successes=0, tokens=0, time_and_successes=0, all_three=0, round_time=0, round_successes=0)
    ratios = dict(time=[], tokens=[], gain=[], tokens_new_only_over_sequential=[], tokens_on_finish_over_sequential=[])
    for _ in range(trials):
        pairs = []
        for name in tasks:
            sim = rng.choice(by_task[name])
            pairs += [{arm: rng.choice(sim[arm]) for arm in ARMS} for _ in range(blocks)]
        log = lambda other, key: [math.log(b[other][key] / b['on_finish'][key]) for b in pairs]     # noqa: E731
        ok = holm(dict(time=sign_flip_p(log('new_only', 'seconds')), tokens=sign_flip_p(log('new_only', token_key)),
                       successes=sign_flip_p([b['on_finish']['successes'] - b['new_only']['successes'] for b in pairs])))
        for k in ('time', 'successes', 'tokens'):
            passes[k] += k in ok
        passes['time_and_successes'] += {'time', 'successes'} <= ok
        passes['all_three'] += len(ok) == 3
        rd = holm(dict(time=sign_flip_p(log('round', 'seconds')),
                       successes=sign_flip_p([b['on_finish']['successes'] - b['round']['successes'] for b in pairs])))
        passes['round_time'] += 'time' in rd
        passes['round_successes'] += 'successes' in rd
        total = lambda arm, key: sum(b[arm][key] for b in pairs)                                     # noqa: E731
        ratios['time'].append(total('on_finish', 'seconds') / total('new_only', 'seconds'))
        ratios['tokens'].append(total('on_finish', token_key) / total('new_only', token_key))
        ratios['gain'].append(statistics.mean(b['on_finish']['successes'] - b['new_only']['successes'] for b in pairs))
        half = pairs[::2]                                   # the sequential group runs in half of the blocks
        ratios['tokens_new_only_over_sequential'].append(
            sum(b['new_only'][token_key] for b in half) / sum(b['sequential'][token_key] for b in half))
        ratios['tokens_on_finish_over_sequential'].append(
            sum(b['on_finish'][token_key] for b in half) / sum(b['sequential'][token_key] for b in half))
    med = lambda xs: round(statistics.median(xs), 3)                                                  # noqa: E731
    return dict(tasks=len(tasks), pairs=blocks * len(tasks), usefulness=usefulness, tokens_as=token_key,
                passes={k: round(v / trials, 3) for k, v in passes.items()},
                medians={k: med(v) for k, v in ratios.items()})


def hours(table, fixed):
    """Expected machine hours of the plan under the model: three groups every block, the sequential group in half."""
    out = {}
    points = dict(NEW_TASKS, **{'scheduler-low': dict(effort='low', seconds=1800, beta=(31, 41))})
    for name, task in points.items():
        ss = sims(table, name, task, 1., fixed, 150, 'hours')
        mean = lambda arm: statistics.mean(g['seconds'] for sim in ss for g in sim[arm])              # noqa: E731
        three = sum(mean(arm) for arm in ('round', 'new_only', 'on_finish'))
        out[name] = dict(block_minutes_three_groups=round(three / 60), sequential_minutes=round(mean('sequential') / 60),
                         eight_blocks_hours=round((8 * three + 4 * mean('sequential')) / 3600, 1))
    return out


if __name__ == '__main__':
    table = json.loads((MODEL / 'ATTEMPTS.json').read_text())
    fixed, checks = {}, {}
    for effort in ('low', 'medium'):
        fixed[effort], work = fixed_part(table, effort)
        checks[effort] = dict(fixed_seconds_per_attempt=round(fixed[effort]),
                              mean_work={k: round(v) for k, v in work.items()}, observed_ratio=OBSERVED[effort])
    result = dict(model='mechanism_model_v1_20261113 pools, unchanged; arms of power.py', b_line_scores_read=False,
                  token_calibration=checks, hours=hours(table, fixed),
                  scenarios=[scenario(table, fixed, tasks, u, key)
                             for tasks in (list(NEW_TASKS), list(NEW_TASKS)[:3])
                             for u in (1., .5) for key in ('work', 'tokens')])
    (HERE / 'POWER2.json').write_text(json.dumps(result, indent=1) + '\n')
    print(json.dumps(result['token_calibration']))
    print(json.dumps(result['hours']))
    for s in result['scenarios']:
        print(s['tasks'], s['usefulness'], s['tokens_as'], s['passes'], s['medians'])

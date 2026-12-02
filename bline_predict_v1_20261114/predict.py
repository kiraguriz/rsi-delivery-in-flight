"""The mechanism model's predictions for the B line's candidate points (rsi_bline_v1_20261114), and the chance that its
one pooled judgment passes. A draft until the B line's design is final: the points, the blocks per point and the model
itself may still change after the v3 low cell is read. The locked version is written then, before the first B-line
request, with --lock.

How a point is filled (mechanism_model_v1_20261113, unchanged):
  - The scheduler's pools at the point's effort (low or medium; ATTEMPTS.json), every length scaled by the point's
    time limit over the scheduler's 1,800 s. The writer's seconds are not scaled. This assumes that a task's attempts
    take the same share of its limit as the scheduler's do, and that a note helps as much as it does there.
  - p, the chance that an attempt without the note succeeds, is not known: the 11/07 screen gave s successes in 4
    attempts. Each point carries P equally likely values of p, the midpoints of P equal slices of Beta(1 + s, 1 + 4 - s).
    All blocks of one point share one value; a trial draws it afresh.
  - The arms: round, on_finish, refill_new (the model's name for new_only: refilled slots, the note as soon as the
    source ends, only for attempts that start after it).

The pooled judgment (rsi_bline_v1_20261114.protocol.judge): two families over every point's pairs together, each Holm
at 0.05 over time (signed-rank on log(other / on_finish)) and successes (signed-rank on the difference), at least 24
pairs: thesis = on_finish against round, in_flight = on_finish against new_only.

    python -m bline_predict_v1_20261114.predict            # writes DRAFT.json
"""
import argparse
import dataclasses
import hashlib
import json
import math
import random
import statistics
import time
from pathlib import Path

from mechanism_model_v1_20261113 import fit, model

HERE = Path(__file__).resolve().parent
MODEL = HERE.parent / 'mechanism_model_v1_20261113'
SCHEDULER_SECONDS = 1800.
# The candidates (B_LINE_DRAFT.zh-CN.md; rsi_bline_v1_20261114.protocol.CELLS): the 11/07 screen's successes in 4
# attempts without a note, and the task's own limit (rsi_bline_v1_20261114.tasks).
POINTS = {
    'b1-low-eig': dict(task='largest-eigenval', effort='low', screen=1, seconds=900),
    'b1-medium-eig': dict(task='largest-eigenval', effort='medium', screen=1, seconds=900),
    'b1-low-mjcf': dict(task='tune-mjcf', effort='low', screen=1, seconds=900),
    'b1-medium-cfi': dict(task='code-from-image', effort='medium', screen=3, seconds=1200),
    'b1-low-ptcli': dict(task='pytorch-model-cli', effort='low', screen=3, seconds=900),
}
ARMS = ('round', 'on_finish', 'refill_new')
FAMILIES = dict(thesis='round', in_flight='refill_new')
PAIRS_MIN = 24


def beta_midpoints(a, b, slices):
    """The midpoints (by probability) of `slices` equal slices of Beta(a, b), by bisection on its CDF (integer a, b)."""
    def cdf(x):
        n = a + b - 1
        return sum(math.comb(n, j) * x ** j * (1 - x) ** (n - j) for j in range(a, n + 1))
    out = []
    for i in range(slices):
        q, lo, hi = (i + .5) / slices, 0., 1.
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if cdf(mid) < q else (lo, mid)
        out.append((lo + hi) / 2)
    return out


def scaled(pools, factor, p):
    """The pools with every attempt length times factor and p set; the writer's seconds unchanged."""
    def lengths(xs):
        return [(x * factor, w) for x, w in xs] if xs and isinstance(xs[0], tuple) else [x * factor for x in xs]
    return dataclasses.replace(
        pools, p=p, success_lengths=lengths(pools.success_lengths), failure_lengths=lengths(pools.failure_lengths),
        at_start=[(s, x * factor) for s, x in pools.at_start], mid_flight=[(s, x * factor) for s, x in pools.mid_flight])


def point_sims(table, name, point, slices, runs, seed):
    base = fit.pools(table, point['effort'])
    ps = beta_midpoints(1 + point['screen'], 1 + 4 - point['screen'], slices)
    factor = point['seconds'] / SCHEDULER_SECONDS
    return ps, [model.simulate(scaled(base, factor, p), runs=runs, seed=f'{seed}-{name}-{i}', arms=ARMS)
                for i, p in enumerate(ps)]


def spread(xs):
    q = statistics.quantiles(xs, n=20)
    return dict(p05=round(q[0], 3), median=round(statistics.median(xs), 3), p95=round(q[-1], 3))


def holm(tests, alpha=.05):
    passed = set()
    for level, name in zip((alpha / 2, alpha), sorted(tests, key=tests.get)):
        if tests[name] > level:
            break
        passed.add(name)
    return passed


def trial(sims, blocks, rng):
    """One B line: each point draws its p, then `blocks` groups of each arm; returns {point: [(arm draws)]}."""
    out = {}
    for name, (_, by_p) in sims.items():
        sim = rng.choice(by_p)
        out[name] = [{arm: rng.choice(sim[arm]['draws']) for arm in ARMS} for _ in range(blocks)]
    return out


def predict(blocks=(6, 8), slices=20, runs=1500, trials=1500, seed=2026111401):
    table = json.loads((MODEL / 'ATTEMPTS.json').read_text())
    sims = {name: point_sims(table, name, point, slices, runs, seed) for name, point in POINTS.items()}
    rng = random.Random(seed)
    per_point = {}
    for name, (ps, by_p) in sims.items():
        mean = lambda arm, k: statistics.mean(s[arm][k] for s in by_p)            # noqa: E731
        per_point[name] = dict(
            POINTS[name], p_values=dict(median=round(statistics.median(ps), 3), p05=round(ps[0], 3), p95=round(ps[-1], 3)),
            mean_seconds={arm: round(mean(arm, 'seconds')) for arm in ARMS},
            mean_successes={arm: round(mean(arm, 'successes'), 2) for arm in ARMS},
            ratio_of_means=dict(on_finish_over_round=round(mean('on_finish', 'seconds') / mean('round', 'seconds'), 3),
                                on_finish_over_new_only=round(mean('on_finish', 'seconds') / mean('refill_new', 'seconds'), 3)))
    pooled = {}
    for n in blocks:
        passes = {f: dict(time=0, successes=0, both=0) for f in FAMILIES}
        ratios = {f: [] for f in FAMILIES}
        gains = {f: [] for f in FAMILIES}
        for _ in range(trials):
            pairs = [b for groups in trial(sims, n, rng).values() for b in groups]
            for family, other in FAMILIES.items():
                tests = dict(time=model.signed_rank_p([math.log(b[other][0] / b['on_finish'][0]) for b in pairs]),
                             successes=model.signed_rank_p([b['on_finish'][1] - b[other][1] for b in pairs]))
                ok = holm(tests) if len(pairs) >= PAIRS_MIN else set()
                for k in ('time', 'successes'):
                    passes[family][k] += k in ok
                passes[family]['both'] += ok == {'time', 'successes'}
                ratios[family].append(sum(b['on_finish'][0] for b in pairs) / sum(b[other][0] for b in pairs))
                gains[family].append(sum(b['on_finish'][1] - b[other][1] for b in pairs) / len(pairs))
        pooled[n] = {f: dict(pairs=n * len(POINTS), passes={k: round(v / trials, 3) for k, v in passes[f].items()},
                             pooled_time_ratio=spread(ratios[f]), extra_successes_per_group=spread(gains[f]))
                     for f in FAMILIES}
    return dict(
        written_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), draft=True, b_line_scores_read=False,
        model='mechanism_model_v1_20261113, unchanged; scheduler pools at the point\'s effort, lengths scaled by its '
              'time limit; p uncertain, Beta(1 + s, 1 + 4 - s) from the 11/07 screen',
        points=per_point, pooled_by_blocks_per_point=pooled,
        files={name: hashlib.sha256((MODEL / name).read_bytes()).hexdigest()
               for name in ('ATTEMPTS.json', 'model.py', 'fit.py')}
        | {'bline_predict_v1_20261114/predict.py': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true', help='the final version, before the first B-line request')
    args = parser.parse_args()
    result = predict()
    result['draft'] = not args.lock
    name = 'PREDICTIONS.json' if args.lock else 'DRAFT.json'
    if args.lock and (HERE / name).exists():
        raise SystemExit('Already locked')
    (HERE / name).write_text(json.dumps(result, indent=1) + '\n')
    print(json.dumps(result['pooled_by_blocks_per_point'], indent=1))
    for k, v in result['points'].items():
        print(k, v['p_values'], v['ratio_of_means'], v['mean_successes'])

"""Fixed-sequence randomization inference, conditional on each group's full roster."""
from collections import Counter
from fractions import Fraction
from itertools import combinations
import math
import random
from statistics import fmean

ARMS = ('deliver', 'withhold')
READINGS = {
    'both': '在同伴自己常常做不成的这三道题上，笔记写好时还在做的同伴，马上收到的做对更多、收尾更快',
    'first_only': '马上收到的做对更多；收尾更快没有测出来',
    'none': '马上送达对还在做的同伴的好处，在专门为它设计的检验里也没有测出来；共享时机没有可以写成正面结论的证据',
    'harm': '照实报：马上送达让还在做的同伴做对更少',
    'incomplete': '判断不完整',
}
CONTEXT = '整组 8 次的总数上，B 线和 D 线两轮事先定的检验都没测出差别；这一轮量的是受影响的那几个同伴，不是整组。'
RULE = dict(alpha=.05, tolerance=1e-12, min_per_arm=24, min_cells=2, min_per_arm_per_cell=6,
            first='Equal cell mean of 2*(delivered successes - withheld successes)/scored N; exact upper tail.',
            second='Equal cell mean of 2*(delivered seconds - withheld seconds)/sum(all seconds); lower tail, '
                   'add one to numerator and denominator. Judge only after step one passes.',
            randomization='Uniform balanced splits within each full randomized roster; fair odd-size coin.',
            excluded='A rostered attempt whose public end stamp precedes note publication was not working when the '
                     'note was ready. It keeps its place in the assignment, contributes zero to both steps and is '
                     'left out of every count and rate; it is listed, not analysed.',
            time_draws=200_000, time_seed=2026112702, bootstrap=10_000, score_seed=2026112701, ci_time_seed=2026112703,
            interval='Percentile 95%, resample clean groups within cell; redraw empty arms. Equal cell weight.',
            readings=READINGS, context=CONTEXT)


def contrasts(values):
    """All equiprobable assignments. The two binomial coefficients at odd n are equal."""
    n = len(values)
    total = sum(values)
    return [2 * sum(subset) - total for size in range(n // 2, (n + 1) // 2 + 1)
            for subset in combinations(values, size)]


def convolve(left, right):
    out = Counter()
    for x, a in left.items():
        for y, b in right.items():
            out[x + y] += a * b
    return out


def upper_tail(dist, observed):
    tolerance = Fraction(1, 10**12)
    p = Fraction(sum(n for v, n in dist.items() if v >= observed - tolerance), sum(dist.values()))
    return dict(statistic=float(observed), p=float(p), exact_p=str(p))


def totals(group, field):
    sides = [[p[field] for p in group if p['arm'] == arm and p[field] is not None] for arm in ARMS]
    return tuple(x for side in sides for x in (len(side), sum(side)))


def effect(counts, timing):
    nd, sd, nw, sw = counts
    if not nd or not nw or (timing and not sw):
        return None
    return (sd / nd) / (sw / nw) if timing else sd / nd - sw / nw


def combined(values, timing):
    if not values or None in values:
        return None
    if not timing:
        return fmean(values)
    return math.prod(values) ** (1 / len(values))


def percentile(values, q):
    index = q * (len(values) - 1)
    a = int(index)
    return values[a] + (values[math.ceil(index)] - values[a]) * (index - a)


def effects(cells, field):
    timing = field == 'remaining_seconds'
    rng = random.Random(RULE['ci_time_seed' if timing else 'score_seed'])
    by_cell, batches = {}, {}
    for cell, groups in cells.items():
        batch = [totals(group, field) for group in groups]
        counts = tuple(map(sum, zip(*batch))) if batch else (0, 0, 0, 0)
        if counts[0] + counts[2] == 0:
            continue
        value = effect(counts, timing)
        by_cell[cell] = dict(effect=value, deliver_n=counts[0], withhold_n=counts[2],
                             deliver_mean=counts[1]/counts[0] if counts[0] else None,
                             withhold_mean=counts[3]/counts[2] if counts[2] else None)
        batches[cell] = batch
    pooled = dict(effect=combined([r['effect'] for r in by_cell.values()], timing))
    # Each replicate draws the original number of clean groups in each cell. For
    # the joint interval a failed arm in any cell discards the entire replicate.
    target = RULE['bootstrap']
    valid = {c: batch for c, batch in batches.items() if by_cell[c]['effect'] is not None}
    samples = {c: [] for c in valid}
    dropped = Counter()
    joint, rejected = [], 0
    joint_defined = pooled['effect'] is not None
    while (joint_defined and len(joint) < target) or any(len(x) < target for x in samples.values()):
        replicate = []
        for cell, batch in valid.items():
            counts = tuple(map(sum, zip(*rng.choices(batch, k=len(batch)))))
            x = effect(counts, timing)
            replicate.append(x)
            if len(samples[cell]) < target:
                if x is None:
                    dropped[cell] += 1
                else:
                    samples[cell].append(x)
        if joint_defined:
            value = combined(replicate, timing)
            if value is None:
                rejected += 1
            else:
                joint.append(value)
    for cell, row in by_cell.items():
        row.update(ci95=interval(samples.get(cell, [])), discarded=dropped[cell])
    pooled.update(ci95=interval(joint), discarded=rejected)
    if not timing:
        for arm in ARMS:
            means = [row[arm+'_mean'] for row in by_cell.values()]
            pooled[arm+'_mean'] = combined(means, False)
    return pooled, by_cell


def interval(samples):
    if not samples:
        return None
    ordered = sorted(samples)
    return [percentile(ordered, q) for q in (.025, .975)]


def include_empty_cells(cells, per_cell):
    for cell in cells:
        per_cell.setdefault(cell, dict(statistic=None, p=None, effect=None, ci95=None, discarded=0,
                                       deliver_n=0, withhold_n=0, deliver_mean=None, withhold_mean=None))


def first_step(cells, field='score'):
    pooled, per_cell = effects(cells, field)
    observed = Fraction()
    dist = Counter({0: 1})
    for cell, row in per_cell.items():
        n = row['deliver_n'] + row['withhold_n']
        local = Counter({0: 1})
        actual = 0
        for group in cells[cell]:
            # Missing peers contribute zero but keep their places in the assignment.
            values = [p[field] or 0 for p in group]
            local = convolve(local, Counter(contrasts(values)))
            actual += sum(v if p['arm'] == 'deliver' else -v for p, v in zip(group, values))
        scale = Fraction(2, n)
        local = {v * scale: count for v, count in local.items()}
        row.update(upper_tail(local, actual * scale))
        observed += actual * scale / len(per_cell)
        dist = convolve(dist, {v / len(per_cell): count for v, count in local.items()})
    if per_cell:
        pooled.update(upper_tail(dist, observed))
    else:
        pooled.update(statistic=None, p=None, exact_p=None)
    counts = {arm: sum(r[arm+'_n'] for r in per_cell.values()) for arm in ARMS}
    qualifying = sum(min(r[a+'_n'] for a in ARMS) >= RULE['min_per_arm_per_cell'] for r in per_cell.values())
    enough = min(counts.values()) >= RULE['min_per_arm'] and qualifying >= RULE['min_cells']
    include_empty_cells(cells, per_cell)
    return dict(**pooled, per_cell=per_cell, counts=counts, enough=enough, qualifying_cells=qualifying,
                passed=enough and Fraction(pooled['exact_p']) <= Fraction(str(RULE['alpha'])))


def time_step(cells):
    pooled, per_cell = effects(cells, 'remaining_seconds')
    rng = random.Random(RULE['time_seed'])
    draws = RULE['time_draws']
    populations = {}
    for cell, row in per_cell.items():
        groups = cells[cell]
        total = sum(p['remaining_seconds'] or 0 for g in groups for p in g)
        row.update(statistic=None, p=None)
        if total <= 0:
            continue
        scale = 2 / total
        row['statistic'] = scale * sum((p['remaining_seconds'] or 0) * (1 if p['arm']=='deliver' else -1)
                                       for g in groups for p in g)
        populations[cell] = [[scale * v for v in contrasts([p['remaining_seconds'] or 0 for p in g])]
                             for g in groups if g]
    defined = bool(per_cell) and len(populations) == len(per_cell)
    obs = fmean(r['statistic'] for r in per_cell.values()) if defined else None
    counts = Counter()
    extreme = 0
    if populations:
        for _ in range(draws):
            total = 0.
            for cell, tables in populations.items():
                value = sum(rng.choice(table) for table in tables)
                counts[cell] += value <= per_cell[cell]['statistic'] + RULE['tolerance']
                total += value
            if defined and total / len(per_cell) <= obs + RULE['tolerance']:
                extreme += 1
    for cell in populations:
        per_cell[cell]['p'] = (counts[cell] + 1) / (draws + 1)
    include_empty_cells(cells, per_cell)
    return dict(**pooled, statistic=obs, p=(1 + extreme)/(draws + 1) if defined else None,
                per_cell=per_cell, draws=draws if populations else 0)


def readings(first, time):
    judged = first['passed'] and time['p'] is not None
    second = dict(time, judged=judged, passed=judged and time['p'] <= RULE['alpha'],
                  status='已判' if judged else '没有判')
    if not first['enough']:
        code = 'incomplete'
    elif first['ci95'] is not None and first['ci95'][1] < 0:
        code = 'harm'
    elif not first['passed']:
        code = 'none'
    else:
        code = 'both' if second['passed'] else 'first_only'
    return dict(first=first, second=second, reading=code, text=READINGS[code]+'。'+CONTEXT)

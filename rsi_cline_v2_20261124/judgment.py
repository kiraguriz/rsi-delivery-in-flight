"""Task-weighted paired randomization and a separate symmetry test for the interaction."""
from bisect import bisect_left
from itertools import product
import math

from rsi_bline_v2_20261118.judgment import (
    Pair, bootstrap, holm, metric, strata, ALPHA, TIE_TOL, RULE as B_RULE)
from . import plan

METRICS = ('seconds', 'successes', 'tokens', 'tokens_upper')
ENDPOINTS = ('seconds', 'successes')
RANGES = {'seconds': (.85, 1.15), 'successes': (-1., 1.)}
TEXT = {
    'conditional': '在途送达的好处来自救下走不掉的同伴；同伴能自己放弃并补位时，它不再有额外的好处。',
    'free_only': '不能放弃时在途送达有用；“只在这种条件下才有用”没测出来。',
    'neither': '这个解释被否定，scheduler 上的效果另有原因；论文照测量报告写，在途送达只报 scheduler 一道题。',
    'outside': '能放弃时也测出了差别（区间整个落在事先规定的范围之外），“能自己放弃时没有额外好处”不成立，条件的说法不成立。',
    'incomplete': '配对不足，判断不完整。',
}
OVERLAP = '能放弃时的区间没有完全落在事先规定的范围内：精度不够，“没有差别”只能说没测出来。'
RULE = {k: B_RULE[k] for k in ('eligibility', 'scoring', 'statistics', 'test', 'tokens', 'interval',
                                'tie_tolerance_absolute', 'alpha', 'sensitivity')}
RULE.update(primary=list(plan.PAIRS['free']), minimum=dict(tasks=2, pairs_per_task=5),
            primary_holm=['seconds', 'successes', 'tokens'], interaction_holm=list(ENDPOINTS),
            interaction='All four groups eligible. Exact independent block sign flips, assuming symmetry of '
                        'within-block differences of benefits about zero. Positive favors the free arms.',
            interaction_effect='Mean log(C/D) - log(A/B) or (D-C) - (B-A); equally weighted tasks.',
            stop_ranges={k:list(v) for k,v in RANGES.items()}, readings=TEXT,
            outside='A stop-arm CI wholly within the band is compatible with no difference. One wholly outside '
                    'it gives the reading "outside", whatever the other tests show. One that only overlaps the '
                    'band changes no reading: the text adds that precision was too low to call it no difference.',
            overlap_text=OVERLAP,
            new_only='Repeat both steps excluding largest-eigenval. With two new tasks each having five pairs for '
                     'both steps, use the new-only reading and report agreement with the pooled reading. Otherwise '
                     'use the pooled reading and disclose that the largest-eigenval scores were known before batch 2.',
            stop_successes_new='New tasks only, B minus A successes. One-sided exact paired randomization test '
                               'favoring B, equally weighted tasks, alpha 0.05, no multiplicity adjustment. '
                               'Judge only with at least two new tasks each having five eligible stop-arm pairs.',
            scoring='First grade for the primary analysis; repeat with the second and report agreement.',
            sensitivity='Keep usable unknown-request endings at reservation. Impute missing scores as 0 for '
                        'both in-flight arms and 1 for both new-only arms, then reverse. Keep observed grades.')


def denominator(pairs):
    return dict(pairs=len(pairs), tasks={
        plan.POINTS[cell]['task']: dict(cell=cell, blocks=[p.block for p in rows],
                                       left_first=[p.block for p in rows if p.left_first])
        for cell, rows in strata(pairs).items()})


def sufficient(by_task):
    return sum(len(rows) >= 5 for rows in by_task.values()) >= 2


def decision(metrics, enough):
    raw = {key: m['test']['p'] for key, m in metrics.items() if m['test']}
    if 'tokens_upper' in raw:
        raw['tokens'] = max(raw.pop('tokens_upper'), raw['tokens'])
    adjusted = holm(raw)
    return dict(sufficient=enough, p_raw=raw, p_holm=adjusted,
                passed={k: enough and adjusted[k] <= ALPHA for k in metrics if k != 'tokens_upper'})


def comparison(pairs, *, test=False):
    metrics = {k: metric(pairs, k, test=test) for k in METRICS}
    out = dict(denominator=denominator(pairs), metrics=metrics)
    if test:
        out.update(decision(metrics, sufficient(strata(pairs))))
    return out


def stop_successes_new(pairs):
    result = metric(pairs, 'successes', test=True)
    p = result['test']['p'] if result['test'] else None
    enough = sufficient(strata(pairs))
    passed = enough and p <= ALPHA
    if not enough:
        text = TEXT['incomplete']
    elif passed:
        text = '带停止工具时，在途送达让组内做对更多，在新题上重现了。'
    else:
        text = 'largest-eigenval 上看到的多做对 2.4 次，在新题上没有测出来。'
    return dict(**result, denominator=denominator(pairs), p=p, sufficient=enough, passed=passed, text=text)


def signed_test(values, observed):
    """Meet in the middle over blocks. Ties and zero contrasts retain their multiplicity."""
    weights = [x / (len(task) * len(values)) for task in values for x in task]
    mid = len(weights) // 2

    def sums(xs):
        return (math.fsum(x*s for x, s in zip(xs, signs)) for signs in product((-1, 1), repeat=len(xs)))

    right = sorted(sums(weights[mid:]))
    hits = sum(len(right) - bisect_left(right, observed - TIE_TOL - left) for left in sums(weights[:mid]))
    n = 2**len(weights)
    return dict(at_least_observed=hits, assignments=n, p=hits/n)


def interaction(free, stop):
    stop_by_block = {(p.cell, p.block): p for p in stop}
    matched = [p for p in free if (p.cell, p.block) in stop_by_block]
    by_task = strata(matched)
    metrics = {}
    for k in ENDPOINTS:
        values = []
        for rows in by_task.values():
            xs = []
            for p in rows:
                q = stop_by_block[p.cell, p.block]
                if k == 'seconds':
                    x = math.log(p.right[k]/p.left[k]) - math.log(q.right[k]/q.left[k])
                else:
                    x = (p.left[k]-p.right[k]) - (q.left[k]-q.right[k])
                xs.append(x)
            values.append(xs)
        if values:
            mean = math.fsum(math.fsum(xs)/len(xs) for xs in values)/len(values)
            ci = bootstrap([(xs, None) for xs in values], float)
            metrics[k] = dict(effect=mean, ci95=ci, test=signed_test(values, mean))
        else:
            metrics[k] = dict(effect=None, ci95=None, test=None)
    return dict(denominator=denominator(matched), metrics=metrics, assumption=RULE['interaction'],
                **decision(metrics, sufficient(by_task)))


def range_check(metric_, bounds):
    ci = metric_['ci95']
    if ci is None:
        return 'unavailable'
    lo, hi = bounds
    if lo <= ci[0] and ci[1] <= hi:
        return 'within'
    if ci[1] < lo or ci[0] > hi:
        return 'outside'
    return 'overlap'


def interpret(primary, condition, stop):
    main = {k for k in ENDPOINTS if primary['passed'][k]}
    if not primary['sufficient']:
        key = 'incomplete'
    elif any(v == 'outside' for v in stop['ranges'].values()):
        key = 'outside'
    elif not main:
        key = 'neither'
    elif not condition['sufficient']:
        key = 'incomplete'
    elif any(condition['passed'][k] for k in main):
        key = 'conditional'
    else:
        key = 'free_only'
    message = TEXT[key]
    if len(primary['denominator']['tasks']) == 2:
        message = '在这两道题上，' + message
    imprecise = key not in ('incomplete', 'outside') and any(v == 'overlap' for v in stop['ranges'].values())
    if imprecise:
        message += OVERLAP
    return dict(reading=key, text=message, stop_imprecise=imprecise)

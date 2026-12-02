"""Exact binomial intervals and conditional tests for the four small samples."""
from fractions import Fraction
from math import comb


def clopper_pearson(k, n):
    if not n:
        return None

    def upper_tail_root(start, target):
        lo, hi = 0., 1.
        for _ in range(60):
            p = (lo + hi) / 2
            tail = sum(comb(n, i) * p**i * (1-p)**(n-i) for i in range(start, n+1))
            if tail < target:
                lo = p
            else:
                hi = p
        return (hi + lo) / 2

    return [upper_tail_root(k, .025) if k else 0., upper_tail_root(k+1, .975) if k < n else 1.]


def fisher(k, n, other_k, other_n):
    if not n or not other_n:
        return None
    positives = k + other_k
    weights = {i: comb(n, i) * comb(other_n, positives-i)
               for i in range(max(0, positives-other_n), min(positives, n)+1)}
    return sum(w for w in weights.values() if w <= weights[k]) / sum(weights.values())


def holm(values):
    """Keep the family of three, including comparisons with no usable denominator."""
    adjusted = dict.fromkeys(values)
    previous = 0.
    for i, (arm, p) in enumerate(sorted(((k, p) for k, p in values.items() if p is not None),
                                         key=lambda pair: pair[1])):
        previous = max(previous, min(1., (len(values)-i)*p))
        adjusted[arm] = previous
    return adjusted


def interpret(arms):
    accuracy = {arm: Fraction(r['approved_correct'], r['approved_positions'])
                for arm, r in arms.items() if r['accuracy'] is not None}
    muse = [arm for arm in ('ml', 'mh', 'mx') if arm in accuracy]
    chosen = None
    verdict = 'incomplete'
    uncertain = any(r['accuracy'] is None and (r['approved_positions'] or r.get('approved') is None)
                    for arm, r in arms.items() if arm != 'h' and r.get('groups', 0))
    if muse and not uncertain:
        best = max(accuracy[arm] for arm in muse)
        tied = [arm for arm in muse if best - accuracy[arm] < Fraction(1, 10)]
        chosen = min(tied, key=lambda arm: (arms[arm]['limit'], arms[arm]['checker_usd'],
                                            muse.index(arm)))
        if 'h' in accuracy:
            good = (accuracy[chosen] >= accuracy['h'] - Fraction(1, 10)
                    and arms[chosen]['mean_correct'] >= arms['h']['mean_correct'] - 1)
            verdict = 'not_worse' if good else 'worse'
    texts = {'incomplete': '放行准确率资料不足，无法作出比较。',
             'not_worse': '按预定规则，所选 Muse 档位在这道题上不比 Haiku 差。',
             'worse': '按预定规则，所选 Muse 档位在这道题上比 Haiku 差。'}
    tests = {}
    for arm in ('ml', 'mh', 'mx'):
        r, h = arms[arm], arms['h']
        valid = arm in accuracy and 'h' in accuracy
        p = fisher(r['approved_correct'], r['approved_positions'], h['approved_correct'],
                   h['approved_positions']) if valid else None
        tests[arm] = dict(p=p, reason=None if valid else '无放行或放行记录、评分不全')
    adjusted = holm({arm: test['p'] for arm, test in tests.items()})
    for arm, test in tests.items():
        test['p_holm'] = adjusted[arm]
    return dict(selected=chosen, verdict=verdict, text=texts[verdict], fisher=tests)

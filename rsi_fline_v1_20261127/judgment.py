"""Frozen peer-level tests, conditional on the two observed arm sizes in every group."""
from collections import Counter
from fractions import Fraction
from itertools import combinations
import math
import random
from statistics import fmean

from . import plan

ARMS = ('deliver', 'withhold')
RULE = dict(
    unit='Peers in clean groups, excluding end_epoch <= ready_epoch before counting either arm.',
    assignment='Uniform within each group conditional on its observed arm counts for this endpoint.',
    correct='Equal-cell mean of pooled deliver minus withhold success proportions. Exact upper tail by '
            'hypergeometric convolution. Judge max(complete-case p, worst-fill p). Report best fill.',
    time='Equal-cell mean log ratio of arithmetic mean remaining seconds (deliver / withhold). Lower tail, plus one.',
    time_draws=200_000, time_seed=2026112762,
    cell_time_seeds=dict(zip(plan.DRIVE_ORDER, (2026112765, 2026112766), strict=True)),
    tolerance=1e-12, ci_draws=10_000, score_seed=2026112763, ci_time_seed=2026112764,
    ci_max_attempts=200_000,
    interval='Percentile 95%, resample groups with observations on this endpoint by cell with replacement. '
             'Discard draws with an empty arm. No interval for a missing arm or insufficient valid draws.',
    minimum_two_arm_groups=6, minimum_per_arm=10, holm=[0.025, 0.05],
    max_bad_per_cell=3, max_bad_total=6,
    decision='Apply sufficiency per endpoint across both cells. Before Holm set the p of a short or '
             'unfavorable endpoint to one. Correctness requires positive main and worst effects, time a negative '
             'log ratio. If only complete-case Holm passes correctness, record depends_on_missing. '
             'Report adverse pooled intervals separately. With excess unclean groups withhold both decisions. '
             'Repeat with second grades. Only loss of a first-grade correctness pass flags sensitivity.')
PREFIX = '在这两个选定的配置上，不能放弃时，分到送达的在途同伴'
SHORT = dict(correct='做对这一项人数不够，没有判。', time='收尾时间这一项人数不够，没有判。')
SENTENCES = {
    'correct': {'pass': '做对更多。', 'fail': '做对更多没有测出来。',
                'depends_on_missing': '做对更多取决于缺分怎么填，没有确认。'},
    'time': {'pass': '收尾更快。', 'fail': '收尾更快没有测出来。'},
}
ADVERSE = dict(correct='做对更少。', time='收尾更慢。')
BOTH_FAILED = '拿掉停止工具后，E 线看到的差别没有重现。'
INCOMPLETE = '判断不完整。'
SENSITIVE = '结论对评分波动敏感。'
CONTEXT = ('这一轮量的是直接参与分配的在途同伴，不是整组；同一个组里的人共用名额和机器，'
           '分不开自己拿到笔记和同伴拿到笔记各起了多少作用；两个配置是看过以前的成绩后选定的；'
           '整组 8 次的总数上，B 线和 D 线事先定的检验都没测出差别。')


def endpoint_groups(clusters, field, fill=None):
    """Keep groups with at least one eligible observation for this endpoint."""
    out = {}
    for cell in plan.DRIVE_ORDER:
        groups = []
        for group in clusters.get(cell, []):
            peers = [p for p in group if not p.get('ended_before_ready', False)]
            if not peers:
                continue
            arms = ([], [])
            for p in peers:
                side = ARMS.index(p['arm'])
                value = p[field]
                if field == 'remaining_seconds':
                    if value is None or not math.isfinite(value) or value <= 0:
                        raise ValueError('Eligible peer has no positive remaining time')
                elif value is None:
                    if fill is None:
                        continue
                    value = side if fill == 'worst' else 1-side
                elif value not in (0, 1):
                    raise ValueError('Expected a binary grade')
                arms[side].append(value)
            if any(arms):
                groups.append(arms)
        out[cell] = groups
    return out


def totals(arms):
    d, w = arms
    return len(d), sum(d), len(w), sum(w)


def aggregate(batch):
    return tuple(map(sum, zip(*batch))) if batch else (0, 0, 0, 0)


def cell_stats(groups):
    nd, sd, nw, sw = aggregate([totals(group) for group in groups])
    both = sum(bool(d and w) for d, w in groups)
    return dict(deliver_n=nd, deliver_sum=sd, withhold_n=nw, withhold_sum=sw,
                deliver_mean=sd/nd if nd else None, withhold_mean=sw/nw if nw else None,
                two_arm_groups=both, enough=both >= RULE['minimum_two_arm_groups']
                and min(nd, nw) >= RULE['minimum_per_arm'])


def convolve(left, right):
    out = Counter()
    for x, nx in left.items():
        for y, ny in right.items():
            out[x+y] += nx*ny
    return out


def score_distribution(groups, stats):
    # Integer weights count assignments of labeled peers, including ties and singleton groups.
    weights = {0: 1}
    for group in groups:
        k, sd, nw, sw = totals(group)
        n, s = k+nw, sd+sw
        choices = {i: math.comb(s, i)*math.comb(n-s, k-i)
                   for i in range(max(0, k-(n-s)), min(k, s)+1)}
        weights = convolve(weights, choices)
    sd, sw = stats['deliver_sum'], stats['withhold_sum']
    def difference(i):
        return Fraction(i, stats['deliver_n']) - Fraction(sd+sw-i, stats['withhold_n'])
    return difference(sd), {difference(i): count for i, count in weights.items()}


def exact_tail(weights, obs, divisor=1):
    tolerance = Fraction(1, 10**12)
    mass = sum(n for v, n in weights.items() if v >= obs - divisor*tolerance)
    return Fraction(mass, sum(weights.values()))


def correct(clusters, field='score', fill=None):
    cells = endpoint_groups(clusters, field, fill)
    per_cell, observed, joint = {}, [], {0: 1}
    for cell, groups in cells.items():
        stats = per_cell[cell] = cell_stats(groups)
        stats.update(effect=None, p=None, exact_p=None)
        if min(stats['deliver_n'], stats['withhold_n']):
            obs, dist = score_distribution(groups, stats)
            p = exact_tail(dist, obs)
            stats.update(effect=float(obs), exact_p=str(p), p=float(p))
            joint = convolve(joint, dist)
            observed.append(obs)
    result = dict(per_cell=per_cell, enough=all(s['enough'] for s in per_cell.values()),
                  statistic=None, effect=None, p=None, exact_p=None)
    if len(observed) == len(cells):
        obs = sum(observed)
        p = exact_tail(joint, obs, len(cells))
        effect = obs/len(cells)
        result.update(statistic=float(effect), statistic_fraction=str(effect), effect=float(effect), p=float(p), exact_p=str(p))
    return result


def time_samples(groups, stats, rng):
    """Draw one uniform fixed-size subset in each group for each Monte Carlo replicate."""
    n = RULE['time_draws']
    delivered = [0.] * n
    withheld = [0.] * n
    for d, w in groups:
        values = d+w
        # Compute both sums directly, even when a single remaining time is tiny.
        choices = [(sum(values[i] for i in subset), sum(v for i, v in enumerate(values) if i not in subset))
                   for subset in combinations(range(len(values)), len(d))]
        draws = rng.choices(choices, k=n)
        for i, (a, b) in enumerate(draws):
            delivered[i] += a
            withheld[i] += b
    return [math.log((d/stats['deliver_n']) / (w/stats['withhold_n'])) for d, w in zip(delivered, withheld)]


def lower_tail(samples, obs):
    return Fraction(1+sum(t <= obs+RULE['tolerance'] for t in samples), len(samples)+1)


def timing(clusters):
    cells = endpoint_groups(clusters, 'remaining_seconds')
    per_cell = {c: cell_stats(g) for c, g in cells.items()}
    rng = random.Random(RULE['time_seed'])
    joint = []
    complete = all(min(s['deliver_n'], s['withhold_n']) for s in per_cell.values())
    for cell, stats in per_cell.items():
        seed = RULE['cell_time_seeds'][cell]
        stats.update(effect=None, statistic=None, p=None, seed=seed)
        if not min(stats['deliver_n'], stats['withhold_n']):
            continue
        ratio = stats['deliver_mean']/stats['withhold_mean']
        obs = math.log(ratio)
        samples = time_samples(cells[cell], stats, random.Random(seed))
        p = lower_tail(samples, obs)
        stats.update(effect=ratio, statistic=obs, p=float(p), mc_p_fraction=str(p))
        if complete:
            joint.append(time_samples(cells[cell], stats, rng))
    result = dict(per_cell=per_cell, enough=all(s['enough'] for s in per_cell.values()),
                  draws=RULE['time_draws'], seed=RULE['time_seed'], statistic=None, effect=None, p=None)
    if complete:
        obs = fmean(s['statistic'] for s in per_cell.values())
        p = lower_tail(list(map(fmean, zip(*joint))), obs)
        result.update(statistic=obs, effect=math.exp(obs), p=float(p), mc_p_fraction=str(p))
    intervals(result, cells, time=True)
    return result


def percentile(sorted_values, q):
    index = q*(len(sorted_values)-1)
    lo = int(index)
    return sorted_values[lo] + (sorted_values[math.ceil(index)]-sorted_values[lo])*(index-lo)


def intervals(result, cells, *, time=False):
    seed = RULE['ci_time_seed' if time else 'score_seed']
    rng = random.Random(seed)
    batches = {c: [totals(g) for g in gs] for c, gs in cells.items() if result['per_cell'][c]['effect'] is not None}
    values = {c: [] for c in batches}
    joint = []
    discarded = Counter()
    rejected = 0
    accepted = 0
    while batches and accepted < RULE['ci_draws'] and accepted + rejected < RULE['ci_max_attempts']:
        estimates = {}
        for c, batch in batches.items():
            nd, sd, nw, sw = aggregate(rng.choices(batch, k=len(batch)))
            if nd and nw:
                estimates[c] = (sd/nd)/(sw/nw) if time else sd/nd-sw/nw
            else:
                discarded[c] += 1
        if len(estimates) < len(batches):
            rejected += 1
            continue
        accepted += 1
        for c, x in estimates.items():
            values[c].append(x)
        if len(estimates) == len(cells):
            joint.append(math.exp(fmean(map(math.log, estimates.values()))) if time else fmean(estimates.values()))
    def bounds(xs):
        xs = sorted(xs)
        return [percentile(xs, q) for q in (.025, .975)] if len(xs) == RULE['ci_draws'] else None
    for c, row in result['per_cell'].items():
        row.update(ci95=bounds(values.get(c, [])), empty_draws=discarded[c],
                   accepted_draws=len(values.get(c, [])), discarded_draws=rejected if c in batches else 0)
    result.update(ci95=bounds(joint), bootstrap=dict(seed=seed, accepted=len(joint), discarded=rejected if len(batches) == len(cells) else 0))


def correctness(clusters, field='score'):
    main = correct(clusters, field)
    worst = correct(clusters, field, 'worst')
    best = correct(clusters, field, 'best')
    intervals(main, endpoint_groups(clusters, field))
    # An undefined complete-case comparison cannot support a decision.
    ps = [Fraction(r['exact_p']) for r in (main, worst) if r['exact_p'] is not None]
    p = max(ps) if len(ps) == 2 else None
    return dict(main=main, worst=worst, best=best, p=float(p) if p is not None else None,
                exact_p=str(p) if p is not None else None)


def holm(p_correct, p_time):
    ps = dict(correct=p_correct, time=p_time)
    first, second = sorted(ps, key=ps.get)
    alpha1, alpha2 = (Fraction(str(a)) for a in RULE['holm'])
    passed = ps[first] <= alpha1
    return {first: passed, second: passed and ps[second] <= alpha2}


def reading_text(reading, bad_groups):
    if reading['round'] == 'incomplete':
        names = '、'.join(f"{g['cell']}/{g['group']}" for g in bad_groups)
        return INCOMPLETE + names + '。' + CONTEXT
    parts = [SHORT[k] if reading[k] == 'short' else PREFIX + SENTENCES[k][reading[k]] for k in ('correct', 'time')]
    if reading['correct'] == reading['time'] == 'fail':
        parts.append(BOTH_FAILED)
    parts.extend(PREFIX + ADVERSE[k] for k, adverse in reading['adverse'].items() if adverse)
    if reading['sensitive_to_grading']:
        parts.append(SENSITIVE)
    return ''.join(parts) + CONTEXT


def readings(correctness, time, bad_groups=()):
    main, worst = correctness['main'], correctness['worst']
    main_p = time_p = robust_p = Fraction(1)
    if time['enough'] and time['statistic'] < 0:
        time_p = Fraction(time['mc_p_fraction'])
    if main['enough'] and main['statistic'] > 0:
        main_p = Fraction(main['exact_p'])
        if worst['statistic'] > 0:
            robust_p = Fraction(correctness['exact_p'])
    passed = holm(robust_p, time_p)
    if not main['enough']:
        correct_result = 'short'
    elif passed['correct']:
        correct_result = 'pass'
    elif holm(main_p, time_p)['correct']:
        correct_result = 'depends_on_missing'
    else:
        correct_result = 'fail'
    time_result = 'pass' if passed['time'] else 'fail'
    if not time['enough']:
        time_result = 'short'
    adverse = dict(correct=main['ci95'] is not None and main['ci95'][1] < 0,
                   time=time['ci95'] is not None and time['ci95'][0] > 1)
    counts = Counter(g['cell'] for g in bad_groups)
    incomplete = (len(bad_groups) > RULE['max_bad_total']
                  or any(n > RULE['max_bad_per_cell'] for n in counts.values()))
    reading = dict(round='incomplete' if incomplete else 'judged',
                   correct=None if incomplete else correct_result, time=None if incomplete else time_result,
                   adverse=adverse, sensitive_to_grading=False)
    return dict(reading=reading, text=reading_text(reading, bad_groups), bad_groups=list(bad_groups),
                unjudged=dict(correct=correct_result, time=time_result) if incomplete else None,
                holm_p=dict(correct=str(robust_p), time=str(time_p), correct_main_only=str(main_p)),
                correctness=correctness, time=time)

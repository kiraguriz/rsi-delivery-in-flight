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
    time_draws=200_000, time_seed=2026112962,
    cell_time_seeds=[2026112971, 2026112972, 2026112973],
    tolerance=1e-12, ci_draws=10_000, score_seed=2026112963, ci_time_seed=2026112964,
    ci_max_attempts=200_000,
    interval='Percentile 95%, resample groups with observations on this endpoint by cell with replacement. '
             'Discard draws with an empty arm. No interval for a missing arm or insufficient valid draws.',
    minimum_two_arm_groups=6, minimum_per_arm=10, holm=[0.025, 0.05],
    max_bad_per_cell=3, minimum_configurations=2,
    decision='Count all eligible peers before omitting missing grades. Exclude units with more than three '
             'bad groups or no start. Use only endpoint-eligible units for effects, intervals and randomization. '
             'Fewer than two remaining units: incomplete. Fewer than two eligible units: short. '
             'Apply direction before Holm. Repeat both endpoints and Holm for second grades.')
PREFIX = '在按事先写死的规则、从 {M} 个筛查点里选出的 {K} 个配置中，这一项纳入的 {J} 个配置上（{names}），不能放弃时，分到送达的在途同伴'
SENTENCES = {
    'correct': {'pass': '做对更多。', 'fail': '做对更多没有测出来。',
                'depends_on_missing': '做对更多取决于缺分怎么填，没有确认。', 'short': '这一项人数不够，没有判。'},
    'time': {'pass': '收尾更快。', 'fail': '收尾更快没有测出来。', 'short': '这一项人数不够，没有判。'}}
ADVERSE = '这一项的区间整个在不利的一侧（只作描述）。'
BOTH_FAILED = 'F 线在两个选定配置上看到的差别，在按规则选出的配置上没有重现。'
INCOMPLETE = '判断不完整。'
SENSITIVE = '这一项的结论对评分波动敏感。'
NO_FORMAL = ('按事先写死的规则，9 道没让 Luna 做过的题里，第 0 步不过 {X} 道，两遍共筛了 {M} 个点，只有 {K} 个配置入选，不够开正式轮。',
             '筛查在第 {P} 遍第 {Q} 个候选时撞上上限停下，已筛 {M} 个点、入选 {K} 个，另有 {R} 个点没筛，不够开正式轮。')
CONTEXT = '这一轮量的是直接参与分配的在途同伴，不是整组；同组的人共用名额和机器，分不开自己拿到笔记和同伴拿到笔记各起了多少作用；时间这一项是有检查员、有时限的做法下从落板到结束的时间，大小离不开时限；配置是按入选规则挑的，入选看过筛查组（笔记不送给任何人）的成绩，没有看过任何送达的成绩；整组 8 次的总数上，B 线和 D 线事先定的检验都没测出差别。'


def no_formal(selection):
    if selection['open_formal']:
        raise ValueError('Formal round opened')
    return NO_FORMAL[bool(selection['limit'])].format(**selection)


def endpoint_groups(clusters, field, fill=None):
    """Keep groups with at least one eligible observation for this endpoint."""
    out = {}
    for cell in clusters:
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
    mass = sum(n for v, n in weights.items() if v >= obs)
    return Fraction(mass, sum(weights.values()))


def correct(clusters, field='score', fill=None):
    cells = endpoint_groups(clusters, field, fill)
    per_cell, observed, joint = {}, [], {0: 1}
    observed_dist = []
    for cell, groups in cells.items():
        stats = per_cell[cell] = cell_stats(groups)
        stats.update(effect=None, p=None, exact_p=None)
        if min(stats['deliver_n'], stats['withhold_n']):
            obs, dist = score_distribution(groups, stats)
            p = exact_tail(dist, obs)
            stats.update(effect=float(obs), exact_p=str(p), p=float(p))
            # Scale each cell to a common integer lattice below.
            observed_dist.append(dist)
            observed.append(obs)
    result = dict(per_cell=per_cell, enough=all(s['enough'] for s in per_cell.values()),
                  statistic=None, effect=None, p=None, exact_p=None)
    if cells and len(observed) == len(cells):
        scale = math.lcm(*(v.denominator for dist in observed_dist for v in dist))
        for dist in observed_dist:
            joint = convolve(joint, {int(v*scale): count for v, count in dist.items()})
        obs = sum(observed)
        p = exact_tail(joint, int(obs*scale))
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
    complete = bool(cells) and all(min(s['deliver_n'], s['withhold_n']) for s in per_cell.values())
    for cell, stats in per_cell.items():
        seed = RULE['cell_time_seeds'][plan.DRIVE_ORDER.index(cell)]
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
    intervals(best, endpoint_groups(clusters, field, 'best'))
    intervals(worst, endpoint_groups(clusters, field, 'worst'))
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


def readings(correctness, time, bad_groups=(), *, incomplete=False):
    main, worst, best = (correctness[k] for k in ('main', 'worst', 'best'))
    main_p = time_p = robust_p = Fraction(1)
    if not incomplete and time['enough'] and time['statistic'] is not None and time['statistic'] < 0:
        time_p = Fraction(time['mc_p_fraction'])
    if not incomplete and main['enough'] and main['statistic'] is not None and main['statistic'] > 0:
        main_p = Fraction(main['exact_p'])
        if worst['statistic'] is not None and worst['statistic'] > 0:
            robust_p = Fraction(correctness['exact_p'])
    passed = holm(robust_p, time_p)
    correct_result = 'pass' if passed['correct'] else 'fail'
    if not main['enough']:
        correct_result = 'short'
    elif not passed['correct'] and holm(main_p, time_p)['correct']:
        correct_result = 'depends_on_missing'
    time_result = ('pass' if passed['time'] else 'fail') if time['enough'] else 'short'
    adverse = dict(correct=not incomplete and main['enough'] and all(
        r['ci95'] is not None and r['ci95'][1] < 0 for r in (main,best)),
        time=not incomplete and time['enough'] and time['ci95'] is not None and time['ci95'][0] > 1)
    reading = dict(round='incomplete' if incomplete else 'judged',
                   correct=None if incomplete else correct_result, time=None if incomplete else time_result,
                   adverse=adverse, sensitive_to_grading=dict(correct=False, time=False))
    return dict(reading=reading, bad_groups=list(bad_groups),
                holm_p=dict(correct=str(robust_p), time=str(time_p), correct_main_only=str(main_p)),
                correctness=correctness, time=time)


def inclusion(clusters, units, field):
    included, excluded = [], {}
    for cell, status in units.items():
        if status != 'complete':
            excluded[cell] = status
            continue
        # Count the eligible people even when their grade is missing.
        groups = endpoint_groups({cell: clusters[cell]}, field, 'worst')[cell]
        stats = cell_stats(groups)
        if stats['enough']:
            included.append(cell)
        else:
            excluded[cell] = {k: stats[k] for k in ('two_arm_groups', 'deliver_n', 'withhold_n')}
    return included, excluded


def judge(clusters, field, bad, units):
    ci, cx = inclusion(clusters, units, field)
    ti, tx = inclusion(clusters, units, 'remaining_seconds')
    scores = correctness({c: clusters[c] for c in ci}, field)
    time = timing({c: clusters[c] for c in ti})
    scores.update(included=ci, excluded=cx)
    for k in ('main','best','worst'):
        scores[k]['enough'] = len(ci) >= 2
    time.update(enough=len(ti)>=2, included=ti, excluded=tx)
    result = readings(scores, time, bad, incomplete=sum(s=='complete' for s in units.values())<2)
    # Descriptive estimates for rejected units never enter the pooled statistic.
    result['per_configuration'] = {}
    for c, gs in clusters.items():
        local = {c: gs}
        if c in ci:
            score_row = scores['main']['per_cell'][c]
        else:
            local_score = correct(local, field)
            intervals(local_score, endpoint_groups(local, field))
            score_row = local_score['per_cell'][c]
        time_row = time['per_cell'][c] if c in ti else timing(local)['per_cell'][c]
        result['per_configuration'][c] = dict(correct=score_row, time=time_row)
    return result


def sensitivity(first, second):
    reading, other = first['reading'], second['reading']
    for key in ('correct', 'time'):
        reading['sensitive_to_grading'][key] = (reading[key] != other[key] or
                                               reading['adverse'][key] != other['adverse'][key])


def reading_text(result, selection, units, alternate=None, *, endings=None):
    reading = result['reading']
    issues = result['bad_groups']
    parts = []
    for c, state in units.items():
        rows = [r for r in issues if r['cell'] == c]
        causes = {v for r in rows for v in r.get('reasons', [])}
        end = (endings or {}).get(c, {})
        if end and end['kind'] != 'finished':
            causes.add(end['reason'])
        detail = '（' + '、'.join(sorted(causes)) + '）' if causes else ''
        if state == 'not_started':
            parts.append(f'{c} 整个单元未开，计坏组 0 个{detail}。')
        elif state == 'unit_incomplete' or reading['round'] == 'incomplete':
            excluded = '，没有纳入' if state == 'unit_incomplete' else ''
            parts.append(f'{c} 单元坏了 {len(rows)} 个组{excluded}{detail}。')
    if reading['round'] == 'incomplete':
        return INCOMPLETE + ''.join(parts)
    for key, value in [('correct', result['correctness']), ('time', result['time'])]:
        cells = value['included']
        names = '、'.join(plan.POINTS[c]['task']+' × '+plan.POINTS[c]['effort'] for c in cells) or '无'
        prefix = PREFIX.format(M=selection['M'], K=selection['K'], J=len(cells), names=names)
        parts.append(prefix + ('，' if reading[key] == 'short' else '') + SENTENCES[key][reading[key]])
        if reading['adverse'][key]:
            parts.append(ADVERSE)
        if alternate and reading['sensitive_to_grading'][key]:
            other = alternate['reading']
            parts.append(SENSITIVE+'第二次评分的读法为“'+SENTENCES[key][other[key]].rstrip('。')+'”。')
            if other['adverse'][key]:
                parts.append(ADVERSE)
    if reading['correct'] == reading['time'] == 'fail':
        parts.append(BOTH_FAILED)
    return ''.join(parts) + CONTEXT

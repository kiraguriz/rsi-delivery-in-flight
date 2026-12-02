"""Ours against the original without pairing by block.

The ladder's primary judgment (rsi_ladder_v2.protocol.judge) pairs by block and uses the exact signed-rank test: with
fewer than 7 pairs nothing can pass, and a block whose original broke gives nothing, though our groups in it ran
whole. The original's practice time varies far more from block to block (v2 low: 53 to 190 minutes) than anything a
block shares, so pairing buys little here and costs every part whose partner broke.

Here every part that counts is one observation of its side, whatever happened to the other side in its block:
  time, tokens   one-sided exact rank-sum test (Mann-Whitney), 'ours tends to be the smaller'; ties get mid-ranks
  how much       Hodges-Lehmann ratio ours / original (the median of all pairwise ratios) with its exact interval
  same exams     our exam successes per set are at least the original's, an unscored exam of the original counted as
                 a success and an unscored exam of ours as a failure (as in v2)
The four tests (two versions, time and tokens) are one family, Holm at ALPHA, as in v2. A side needs at least
MIN_SIDE parts. Tokens are judged twice, at the input bound and at the upper bound, and pass only if they pass both
ways (as in v2).

What counts is unchanged: a part's name is a key of a block only where the part counts (analyze.py).

Nothing here changes a locked judgment. On a cell locked with the paired rule this is an extra reading, marked
'not_the_locked_judgment'.

    python -m method_checks_v1_20261114.unpaired <ANALYSIS.json> --out <UNPAIRED.json>
"""
import argparse
import json
import math
import os
import statistics
from pathlib import Path

ALPHA = .05
MIN_SIDE = 3
LEVEL = .95
VERSIONS = ('on_finish', 'live')
KEYS = dict(time='seconds', tokens='tokens')


def subset_counts(values, n):
    """{sum: how many n-subsets of values have it}."""
    counts = [dict() for _ in range(n + 1)]
    counts[0][0] = 1
    for v in values:
        for size in range(n - 1, -1, -1):
            for s, c in counts[size].items():
                counts[size + 1][s + v] = counts[size + 1].get(s + v, 0) + c
    return counts[n]


def doubled_midranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks, i = [0] * len(values), 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = i + j + 2                             # twice the mid-rank (i + j) / 2 + 1
        i = j + 1
    return ranks


def rank_sum_p(ours, other):
    """One-sided exact rank-sum p for 'ours tends to be the smaller'."""
    ranks = doubled_midranks(list(ours) + list(other))
    observed = sum(ranks[:len(ours)])
    counts = subset_counts(ranks, len(ours))
    return sum(c for s, c in counts.items() if s <= observed) / math.comb(len(ranks), len(ours))


def ratio_interval(ours, other, level=LEVEL):
    """Hodges-Lehmann ratio ours / other and its exact interval (None when the sides are too few for one)."""
    logs = sorted(math.log(a / b) for a in ours for b in other)
    n, m = len(ours), len(other)
    counts = subset_counts(range(1, n + m + 1), n)                  # rank sums of ours with no ties
    total, acc, cut = math.comb(n + m, n), 0, None
    for u in range(n * m + 1):                                      # u pairs with ours the larger
        acc += counts.get(u + n * (n + 1) // 2, 0)
        if acc / total > (1 - level) / 2 + 1e-12:
            break
        cut = u
    return dict(ratio=math.exp(statistics.median(logs)),
                interval=None if cut is None else [math.exp(logs[cut]), math.exp(logs[len(logs) - 1 - cut])],
                level=level)


def holm(tests, enough):
    ranked = sorted(tests, key=lambda k: tests[k]['p'])
    stop = False
    for i, k in enumerate(ranked):
        level = ALPHA / (len(ranked) - i)
        ok = (not stop) and enough and tests[k]['p'] <= level + 1e-12
        tests[k].update(holm_level=level, passed=ok, verdict='incomplete' if not enough else 'passed' if ok else 'not_passed')
        stop = stop or not ok
    return tests


def judge(blocks, key=KEYS):
    """blocks: as rsi_ladder_v2.protocol.judge takes them. key: which field holds seconds and tokens."""
    original = [b['original'] for b in blocks if b.get('original')]
    tests, sides, guards = {}, {}, {}
    for version in VERSIONS:
        ours = sides[version] = [b[version] for b in blocks if b.get(version)]
        for name in ('time', 'tokens'):
            a, b = [x[key[name]] for x in ours], [x[key[name]] for x in original]
            test = dict(ours=len(a), original=len(b))
            if a and b:
                test.update(p=rank_sum_p(a, b), smallest_possible_p=1 / math.comb(len(a) + len(b), len(a)),
                            pooled_mean_ratio_ours_over_other=statistics.mean(a) / statistics.mean(b),
                            **ratio_interval(a, b))
            else:
                test.update(p=1.)
            tests[(version, name)] = test
        if ours and original:
            mine = statistics.mean(x['exam_successes'] for x in ours)
            theirs = statistics.mean(x['exam_successes'] + x['exam_unscored'] for x in original)
            guards[version] = dict(ours_per_set=mine, original_per_set_with_unscored=theirs, holds=mine >= theirs,
                                   original_per_set=statistics.mean(x['exam_successes'] for x in original))
        else:
            guards[version] = dict(holds=False)
    enough = len(original) >= MIN_SIDE and all(len(sides[v]) >= MIN_SIDE for v in VERSIONS)
    holm(tests, enough)
    out = {}
    for version in VERSIONS:
        t, c = tests[(version, 'time')], tests[(version, 'tokens')]
        reading = ('incomplete' if not enough else 'fewer_exam_successes' if not guards[version]['holds']
                   else 'faster_and_cheaper' if t['passed'] and c['passed'] else 'faster_only' if t['passed']
                   else 'cheaper_only' if c['passed'] else 'neither')
        out[version] = dict(blocks_ours=[b['block'] for b in blocks if b.get(version)],
                            blocks_original=[b['block'] for b in blocks if b.get('original')],
                            same_exams=guards[version], time=t, tokens=c, reading=reading)
    return out


def both_ways(blocks):
    """Judged at the input bound and at the upper bound; a token test passes only if it passes both ways."""
    lower, upper = judge(blocks), judge(blocks, dict(time='seconds', tokens='tokens_upper'))
    final = {}
    for version in VERSIONS:
        t = lower[version]['time']['passed']
        c = lower[version]['tokens']['passed'] and upper[version]['tokens']['passed']
        final[version] = (lower[version]['reading'] if lower[version]['reading'] in ('incomplete', 'fewer_exam_successes')
                          else 'faster_and_cheaper' if t and c else 'faster_only' if t else 'cheaper_only' if c
                          else 'neither')
    return dict(final=final, judgments=lower, judgments_upper_bound=upper)


def main(analysis_path, out, locked_rule='paired'):
    analysis = json.loads(Path(analysis_path).read_text())
    value = dict(both_ways(analysis['blocks']), cell_id=analysis.get('cell_id'), analysis=str(analysis_path),
                 alpha=ALPHA, min_side=MIN_SIDE,
                 standing='the_locked_judgment' if locked_rule == 'unpaired' else 'not_the_locked_judgment')
    fd = os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)                      # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('analysis', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--locked-rule', choices=('paired', 'unpaired'), default='paired')
    args = parser.parse_args()
    v = main(args.analysis, args.out, args.locked_rule)
    print(json.dumps(dict(standing=v['standing'], final=v['final'], judgments=v['judgments']), ensure_ascii=False, indent=1))

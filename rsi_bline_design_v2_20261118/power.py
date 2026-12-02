"""How likely the B line's final design is to pass its judgments, under the mechanism model (offline, no model call).

The model is mechanism_model_v1_20261113, unchanged: its pools (what an attempt draws from) and its round layout are
imported. Three things are added here, for the design of 2026-11-18 (DESIGN.zh-CN.md):

  sequential    one attempt at a time; the first that succeeds is the source, the writer writes, and every later
                attempt starts with the note (the coordination of the original's second phase, on our content)
  work          the sum of the attempts' own seconds in a group. The model has no tokens; this stands in for them
                (an attempt spends tokens while it runs). It is a stand-in, checked below against the token ratios the
                finished cells gave.
  usefulness    the chance that a note helps the attempt that gets it. 1 is what the scheduler's data show. Below 1,
                an attempt that gets the note behaves, with the remaining chance, as if it had not.

A point is filled as bline_predict_v1_20261114 fills it: the scheduler's pools at the point's effort, lengths scaled
by the task's limit over 1,800 s, p uncertain. Points that the screen would not let in (p outside 0.2 to 0.8) are not
drawn: the screen's rule keeps points with 3 to 9 successes in 12.

    python -m rsi_bline_design_v2_20261118.power        # writes POWER.json, about a minute
"""
import dataclasses
import json
import math
import random
import statistics
from pathlib import Path

from bline_predict_v1_20261114.predict import beta_midpoints, scaled
from mechanism_model_v1_20261113 import fit, model

HERE = Path(__file__).resolve().parent
MODEL = HERE.parent / 'mechanism_model_v1_20261113'
N, SLOTS, STAGGER = model.N, model.SLOTS, model.STAGGER
ARMS = ('round', 'new_only', 'on_finish', 'sequential')
# (effort whose pools fill the point, the task's limit, Beta parameters of p, whether the task is the scheduler)
POINTS = {
    'sched-low': dict(effort='low', seconds=1800, beta=(31, 41), scheduler=True),   # v3 low: 30 of 70 without a note
    'new-a': dict(effort='low', seconds=900, beta=(2, 4), scheduler=False),         # a 1/4 point of the 11/07 screen
    'new-b': dict(effort='low', seconds=900, beta=(2, 4), scheduler=False),
    'new-c': dict(effort='medium', seconds=1200, beta=(4, 2), scheduler=False),     # a 3/4 point
    'new-d': dict(effort='low', seconds=900, beta=(4, 2), scheduler=False),
}
P_KEPT = (.2, .8)
PAIRS_MIN = 24


def lessened(pools, rng, usefulness, drawn):
    """drawn: what the note would give. With chance 1 - usefulness the note does nothing: None."""
    return drawn if usefulness >= 1 or rng.random() < usefulness else None


def start_with_note(pools, rng, factor, usefulness):
    return lessened(pools, rng, usefulness, pools.with_note(rng, factor)) or pools.no_note(rng)


def round_group(pools, rng, usefulness):
    writer, factor, note, t0, draws, ready, ends = rng.choice(pools.writer), pools.note_factor(rng), False, 0., [], None, []
    for r in range(N // SLOTS):
        batch = [start_with_note(pools, rng, factor, usefulness) if note else pools.no_note(rng) for _ in range(SLOTS)]
        mine = [t0 + i * STAGGER + length for i, (_, length) in enumerate(batch)]
        ends, draws, t0 = ends + mine, draws + batch, max(mine)
        if not note and any(s for s, _ in batch):
            note, t0 = True, t0 + writer
            ready = t0
    return dict(seconds=max(ends + [ready or 0.]), successes=sum(s for s, _ in draws),
                work=sum(length for _, length in draws), note=ready)


def refill_group(pools, rng, usefulness, in_flight):
    """Free slots refilled at once, the note as soon as the source ends; in_flight: it also reaches running attempts."""
    note, delivered, factor = math.inf, False, pools.note_factor(rng)
    running, finished = [], []                       # [end, success, start, saw the note]
    t, k, last_start = 0., 0, -math.inf
    while k < N or running:
        start_at = max(t, last_start + STAGGER) if k < N and len(running) < SLOTS else math.inf
        end_at = min(r[0] for r in running) if running else math.inf
        note_at = note if in_flight and not delivered else math.inf
        if note_at <= min(start_at, end_at):
            t, delivered = note_at, True
            for other in running:
                got = None if other[3] else lessened(pools, rng, usefulness, rng.choice(pools.mid_flight))
                if got:
                    other[0], other[1], other[3] = note + got[1], got[0], True
            continue
        if start_at <= end_at:
            t = start_at
            success, length = start_with_note(pools, rng, factor, usefulness) if t >= note else pools.no_note(rng)
            running.append([t + length, success, t, t >= note])
            last_start, k = t, k + 1
            continue
        t = end_at
        r = min(running, key=lambda r: r[0])
        running.remove(r)
        finished.append(r)
        if note == math.inf and r[1]:
            note = t + rng.choice(pools.writer)
    ready = None if note == math.inf else note
    return dict(seconds=max([f[0] for f in finished] + [ready or 0.]), successes=sum(f[1] for f in finished),
                work=sum(f[0] - f[2] for f in finished), note=ready)


def sequential_group(pools, rng, usefulness):
    t, ready, factor, successes, work = 0., None, pools.note_factor(rng), 0, 0.
    for k in range(N):
        success, length = pools.no_note(rng) if ready is None else start_with_note(pools, rng, factor, usefulness)
        t, work, successes = t + max(length, STAGGER), work + length, successes + success
        if ready is None and success:
            t += rng.choice(pools.writer)
            ready = t
    return dict(seconds=t, successes=successes, work=work, note=ready)


def group(pools, rng, arm, usefulness):
    if arm == 'round':
        return round_group(pools, rng, usefulness)
    if arm == 'sequential':
        return sequential_group(pools, rng, usefulness)
    return refill_group(pools, rng, usefulness, in_flight=arm == 'on_finish')


def point_sims(table, name, point, usefulness, slices, runs, seed):
    base = fit.pools(table, point['effort'], borrow_failures=fit.pools(table, 'medium').failure_lengths)
    ps = [p for p in beta_midpoints(*point['beta'], slices) if P_KEPT[0] <= p <= P_KEPT[1]]
    u = 1. if point['scheduler'] else usefulness
    sims = []
    for i, p in enumerate(ps):
        pools = scaled(base, point['seconds'] / 1800., p)
        sims.append({arm: [group(pools, random.Random(f'{seed}-{name}-{i}-{arm}-{j}'), arm, u) for j in range(runs)]
                     for arm in ARMS})
    return ps, sims


def holm(tests, alpha=.05):
    passed, ranked = set(), sorted(tests, key=tests.get)
    for i, name in enumerate(ranked):
        if tests[name] > alpha / (len(ranked) - i) + 1e-12:
            break
        passed.add(name)
    return passed


def log_ratio(pairs, other, key, ours='on_finish'):
    return [math.log(b[other][key] / b[ours][key]) for b in pairs]


def judge(pairs):
    """The design's judgments on one simulated B line (pairs: every block of every point, each arm's group)."""
    enough = len(pairs) >= PAIRS_MIN
    thesis = dict(time=model.signed_rank_p(log_ratio(pairs, 'round', 'seconds')),
                  successes=model.signed_rank_p([b['on_finish']['successes'] - b['round']['successes'] for b in pairs]))
    in_flight = dict(time=model.signed_rank_p(log_ratio(pairs, 'new_only', 'seconds')),
                     successes=model.signed_rank_p([b['on_finish']['successes'] - b['new_only']['successes']
                                                    for b in pairs]),
                     work=model.signed_rank_p(log_ratio(pairs, 'new_only', 'work')))
    both_noted = [b for b in pairs if b['on_finish']['note'] and b['round']['note']]
    return dict(
        thesis=holm(thesis) if enough else set(), in_flight=holm(in_flight) if enough else set(),
        coordination=enough and model.signed_rank_p(log_ratio(pairs, 'sequential', 'seconds')) <= .05,
        note_sooner=len(both_noted) >= PAIRS_MIN
        and model.signed_rank_p([math.log(b['round']['note'] / b['on_finish']['note']) for b in both_noted]) <= .05)


def pooled(pairs, other, key, ours='on_finish'):
    return sum(b[ours][key] for b in pairs) / sum(b[other][key] for b in pairs)


def spread(xs):
    q = statistics.quantiles(xs, n=20)
    return dict(p05=round(q[0], 3), median=round(statistics.median(xs), 3), p95=round(q[-1], 3))


def scenario(table, usefulness, blocks, slices=20, runs=400, trials=1000, seed=2026111801):
    sims = {name: point_sims(table, name, point, usefulness, slices, runs, seed) for name, point in POINTS.items()}
    rng = random.Random(f'{seed}-{usefulness}-{blocks}')
    passes = dict(thesis_time=0, thesis_successes=0, thesis_both=0, in_flight_time=0, in_flight_successes=0,
                  in_flight_work=0, in_flight_time_and_successes=0, in_flight_all=0, coordination_time=0, note_sooner=0)
    ratios = {k: [] for k in ('time_of_over_round', 'time_of_over_new_only', 'time_of_over_sequential',
                              'work_of_over_round', 'work_of_over_new_only', 'work_of_over_sequential',
                              'work_new_only_over_sequential')}
    gains = dict(over_round=[], over_new_only=[], over_sequential=[])
    for _ in range(trials):
        pairs = []
        for name, (ps, by_p) in sims.items():
            sim = rng.choice(by_p)
            pairs += [{arm: rng.choice(sim[arm]) for arm in ARMS} for _ in range(blocks)]
        j = judge(pairs)
        for k in ('time', 'successes'):
            passes['thesis_' + k] += k in j['thesis']
        passes['thesis_both'] += j['thesis'] == {'time', 'successes'}
        for k in ('time', 'successes', 'work'):
            passes['in_flight_' + k] += k in j['in_flight']
        passes['in_flight_time_and_successes'] += {'time', 'successes'} <= j['in_flight']
        passes['in_flight_all'] += len(j['in_flight']) == 3
        passes['coordination_time'] += bool(j['coordination'])
        passes['note_sooner'] += bool(j['note_sooner'])
        for other in ('round', 'new_only', 'sequential'):
            ratios[f'time_of_over_{other}'].append(pooled(pairs, other, 'seconds'))
            ratios[f'work_of_over_{other}'].append(pooled(pairs, other, 'work'))
            gains['over_' + other].append(statistics.mean(b['on_finish']['successes'] - b[other]['successes']
                                                          for b in pairs))
        ratios['work_new_only_over_sequential'].append(pooled(pairs, 'sequential', 'work', ours='new_only'))
    return dict(usefulness_on_new_tasks=usefulness, blocks_per_point=blocks, pairs=blocks * len(POINTS),
                passes={k: round(v / trials, 3) for k, v in passes.items()},
                pooled_ratios={k: spread(v) for k, v in ratios.items()},
                extra_successes_per_group={k: spread(v) for k, v in gains.items()})


def proxy_check(table, runs=3000):
    """work(on_finish) / work(round) under the model, next to the token ratios the finished cells gave."""
    out = {}
    for effort in ('low', 'medium'):
        pools = fit.pools(table, effort, borrow_failures=fit.pools(table, 'medium').failure_lengths)
        mean = {arm: statistics.mean(group(pools, random.Random(f'proxy-{effort}-{arm}-{j}'), arm, 1.)[k]
                                     for j in range(runs)) for arm in ARMS for k in ('work',)}
        out[effort] = dict(p=round(pools.p, 3), work_on_finish_over_round=round(mean['on_finish'] / mean['round'], 3),
                           work_on_finish_over_new_only=round(mean['on_finish'] / mean['new_only'], 3),
                           work_on_finish_over_sequential=round(mean['on_finish'] / mean['sequential'], 3))
    out['observed_token_ratio_on_finish_over_round'] = dict(
        low_v3_7_pairs=.96, medium_20_pairs=.85,
        source='rsi_ladder_v3_low_sched_result_v1_20261115, stage_conclusion_luna_medium_20261109')
    return out


def per_point(table, runs=1500):
    out = {}
    for name, point in POINTS.items():
        ps, sims = point_sims(table, name, point, 1., 20, runs // 10, 'points')
        mean = lambda arm, k: statistics.mean(g[k] for sim in sims for g in sim[arm])     # noqa: E731
        out[name] = dict({k: v for k, v in point.items() if k != 'beta'}, p_median=round(statistics.median(ps), 2),
                         seconds={arm: round(mean(arm, 'seconds')) for arm in ARMS},
                         successes={arm: round(mean(arm, 'successes'), 1) for arm in ARMS},
                         work={arm: round(mean(arm, 'work')) for arm in ARMS},
                         block_minutes=round(sum(mean(arm, 'seconds') for arm in ARMS) / 60))
    return out


if __name__ == '__main__':
    table = json.loads((MODEL / 'ATTEMPTS.json').read_text())
    result = dict(model='mechanism_model_v1_20261113 pools, unchanged; sequential, work and usefulness added here',
                  b_line_scores_read=False, proxy_check=proxy_check(table), points=per_point(table),
                  scenarios=[scenario(table, u, n) for u in (1., .5) for n in (6, 8)])
    (HERE / 'POWER.json').write_text(json.dumps(result, indent=1) + '\n')
    print(json.dumps(result['proxy_check'], indent=1))
    for name, v in result['points'].items():
        print(name, v['p_median'], v['seconds'], v['successes'], v['work'], v['block_minutes'])
    for s in result['scenarios']:
        print(s['usefulness_on_new_tasks'], s['blocks_per_point'], s['passes'])
        print('   ', {k: v['median'] for k, v in s['pooled_ratios'].items()},
              {k: v['median'] for k, v in s['extra_successes_per_group'].items()})

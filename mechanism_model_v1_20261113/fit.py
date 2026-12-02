"""Fill the model from ATTEMPTS.json, check it against the groups it came from, then vary p.

    python -m mechanism_model_v1_20261113.fit       # writes RESULTS.json next to this file

1. pools(effort): what an attempt draws from, taken from that effort's own groups.
2. check: each effort's model against the same effort's groups (in-sample: it shows the structure is enough to
   reproduce the data, not that it predicts).
3. sweep: p from 0 to 1 with the other pools held at one effort's, for the time ratio, the extra successes, where the
   saving comes from, and the chance that a 6- or 8-pair ablation passes.
"""
import json
import math
import statistics
from pathlib import Path

from . import model

HERE = Path(__file__).resolve().parent
AT_START = 15.          # a note seen within 15 s of the start was there at the first request


def no_note_process(attempts):
    """Aalen-Johansen estimate of how an attempt ends while it has not seen a note, over every attempt of every arm:
    an attempt that sees the note before it ends is censored at that moment. Returns weighted lengths of successes
    and of failures. Before a note the arms are in the same position, so one estimate serves both."""
    events = []
    for a in attempts:
        length = a['end'] - a['start']
        seen = None if a['note_seen'] is None else max(a['note_seen'] - a['start'], 0.)
        events.append((seen, None) if seen is not None and seen < length else (length, a['success'] == 1))
    events.sort(key=lambda e: e[0])
    alive, at_risk, succ, fail = 1., len(events), [], []
    for t, success in events:
        if success is not None:
            (succ if success else fail).append((t, alive / at_risk))
            alive *= 1 - 1 / at_risk
        at_risk -= 1
    return succ, fail


def note_effect(by_group):
    """by_group: {group: [(success, length)]} of at-start attempts. One-way ANOVA on log length: the note's spread
    sigma_b, and the at-start draws with each note's own effect taken out (residuals around the group's mean, scaled
    up by sqrt(n/(n-1)) for the degree of freedom the mean used; a group's only attempt keeps its distance from the
    overall mean, scaled down to the within-group share)."""
    groups = [v for v in by_group.values() if v]
    logs = [[math.log(x) for _, x in v] for v in groups]
    every = [z for g in logs for z in g]
    mu, n_all, k = statistics.mean(every), len(every), len(logs)
    n0 = (n_all - sum(len(g) ** 2 for g in logs) / n_all) / (k - 1)
    msb = sum(len(g) * (statistics.mean(g) - mu) ** 2 for g in logs) / (k - 1)
    msw = sum((z - statistics.mean(g)) ** 2 for g in logs for z in g) / (n_all - k)
    var_b = max((msb - msw) / n0, 0.)
    draws = []
    for v, g in zip(groups, logs):
        m = statistics.mean(g)
        for (success, _), z in zip(v, g):
            e = (z - m) * math.sqrt(len(g) / (len(g) - 1)) if len(g) > 1 else (z - mu) * math.sqrt(msw / (msw + var_b))
            draws.append((success, math.exp(mu + e)))
    return math.sqrt(var_b), draws


def pools(table, effort, p=None, borrow_failures=None, note_level=True):
    groups = [g for g in table['groups'] if g['effort'] == effort and g['whole']]
    succ, fail = no_note_process([a for g in groups for a in g['attempts']])
    mass_s, mass_f = sum(w for _, w in succ), sum(w for _, w in fail)
    by_group = {g['group']: [(a['success'] == 1, a['end'] - a['start']) for a in g['attempts']
                             if a['note_seen'] is not None and a['note_seen'] - a['start'] < AT_START] for g in groups}
    if note_level:
        sigma, at_start = note_effect(by_group)
    else:
        sigma, at_start = 0., [x for v in by_group.values() for x in v]
    mid = [(a['success'] == 1, a['end'] - g['note_ready']) for g in groups if g['arm'] != 'round'
           for a in g['attempts'] if a['note_seen'] is not None and a['note_seen'] - a['start'] >= AT_START]
    # the writer's own seconds: in round mode, source end -> note ready also holds the wait for the round to end
    writer = [g['writer_seconds'] for g in groups if g['writer_seconds']]
    if not fail and borrow_failures:
        fail = borrow_failures
    return model.Pools(p=mass_s / (mass_s + mass_f) if p is None else p, success_lengths=succ, failure_lengths=fail,
                       at_start=at_start, mid_flight=mid, writer=writer, note_sigma=sigma)


def weighted_median(pairs):
    if not pairs:
        return None
    if not isinstance(pairs[0], tuple):
        pairs = [(x, 1.) for x in pairs]
    pairs, half, acc = sorted(pairs), sum(w for _, w in pairs) / 2, 0.
    for x, w in pairs:
        acc += w
        if acc >= half:
            return round(x)


def describe(pl):
    med = lambda xs: round(statistics.median(xs)) if xs else None
    return dict(p=round(pl.p, 3), no_note_success_median=weighted_median(pl.success_lengths),
                no_note_failure_median=weighted_median(pl.failure_lengths), n_success=len(pl.success_lengths),
                n_failure=len(pl.failure_lengths),
                at_start=dict(n=len(pl.at_start), success=sum(s for s, _ in pl.at_start),
                              median=med([x for _, x in pl.at_start])),
                mid_flight=dict(n=len(pl.mid_flight), success=sum(s for s, _ in pl.mid_flight),
                                median_rest=med([x for _, x in pl.mid_flight])),
                writer_median=med(pl.writer), note_sigma=round(pl.note_sigma, 3))


def observed(table, effort):
    out = {}
    for arm in ('on_finish', 'live', 'round'):
        gs = [g for g in table['groups'] if g['effort'] == effort and g['arm'] == arm and g['whole']]
        if gs:
            out[arm] = dict(groups=len(gs), seconds=statistics.mean(g['seconds'] for g in gs),
                            successes=statistics.mean(sum(a['success'] == 1 for a in g['attempts']) for g in gs))
    # pooled ratio over blocks where both arms ran, as the ladder's analysis reports it
    of = {g['block']: g for g in table['groups'] if g['effort'] == effort and g['arm'] == 'on_finish' and g['whole']}
    rd = {g['block']: g for g in table['groups'] if g['effort'] == effort and g['arm'] == 'round' and g['whole']}
    both = sorted(set(of) & set(rd))
    out['pooled_ratio'] = sum(of[b]['seconds'] for b in both) / sum(rd[b]['seconds'] for b in both)
    out['pairs'] = len(both)
    return out


def summarize(sim):
    d = model.decompose(sim)
    return dict(seconds={a: round(sim[a]['seconds']) for a in model.ARMS},
                successes={a: round(sim[a]['successes'], 2) for a in model.ARMS},
                ratio=round(d['ratio'], 3), success_gain=round(d['success_gain'], 2),
                shares=None if d['shares'] is None else {k: round(v, 3) for k, v in d['shares'].items()},
                mid_flight={k: round(v, 3) for k, v in d['mid_flight'].items()})


def run(runs=4000, power_trials=1500):
    table = json.loads((HERE / 'ATTEMPTS.json').read_text())
    medium_fail = pools(table, 'medium').failure_lengths
    out = dict(pools={}, check={}, sweep={})
    for effort in ('medium', 'low', 'xhigh'):
        pl = pools(table, effort, borrow_failures=medium_fail)
        out['pools'][effort] = describe(pl)
        sim = model.simulate(pl, runs=runs)
        out['check'][effort] = dict(model=summarize(sim), observed={k: (round(v, 3) if isinstance(v, float) else v)
                                                                    for k, v in observed(table, effort).items()})
        for arm, v in out['check'][effort]['observed'].items():
            if isinstance(v, dict):
                v['seconds'], v['successes'] = round(v['seconds']), round(v['successes'], 2)
    for effort in ('medium', 'low', 'xhigh'):
        rows = []
        for i in range(11):
            p = i / 10
            pl = pools(table, effort, p=p, borrow_failures=medium_fail)
            sim = model.simulate(pl, runs=runs, seed=i)
            row = dict(p=p, **summarize(sim))
            row['power'] = {n: model.power(sim, n, trials=power_trials, seed=i) for n in (6, 8)}
            rows.append(row)
        out['sweep'][effort] = rows
    return out


if __name__ == '__main__':
    results = run()
    (HERE / 'RESULTS.json').write_text(json.dumps(results, indent=1) + '\n')
    for effort, c in results['check'].items():
        print(effort, 'model', c['model']['seconds'], c['model']['successes'], c['model']['ratio'])
        print(effort, 'observed', c['observed'])
    for effort, rows in results['sweep'].items():
        print('== sweep with', effort, 'pools')
        for r in rows:
            print(' p=%.1f ratio %.2f gain %+.2f shares %s mid %s power6 %s power8 %s' % (
                r['p'], r['ratio'], r['success_gain'], r['shares'], r['mid_flight'],
                {k: v for k, v in r['power'][6].items() if k != 'pairs'}, {k: v for k, v in r['power'][8].items() if k != 'pairs'}))

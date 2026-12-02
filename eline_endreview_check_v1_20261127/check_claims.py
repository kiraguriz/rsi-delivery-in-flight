"""Claude's check of the two end-of-round reviews against the published analysis and the public records.
Reads ANALYSIS.json, the three PUBLIC_REVIEW.json and the runs' STOP_REFUSALS.jsonl; opens no score file.
Run from 10_rsiagent_self_improvement:  python -B eline_endreview_check_v1_20261127/check_claims.py"""
import datetime as dt
import json
import pathlib
import random
import statistics as st
from collections import Counter, defaultdict

HERE = pathlib.Path(__file__).resolve().parent.parent
RESULT = HERE / 'rsi_eline_result_v1_20261127'
RUNTIME = pathlib.Path('/Volumes/Apple/ResearchRuntime/eline-v1')
RUNS = {'e1-low-sched': ['rsi-eline1-e1-low-sched-1'], 'e1-low-eig': ['rsi-eline1-e1-low-eig-1'],
        'e1-low-chess': ['rsi-eline1-e1-low-chess-1', 'rsi-eline1-e1-low-chess-2']}
CELLS = tuple(RUNS)
FRESH = 25          # seconds in the attempt when the note was posted; the youngest above it is 37.6

analysis = json.loads((RESULT / 'ANALYSIS.json').read_text())
peers = analysis['peers']
age = lambda p: p['ready_epoch'] - p['start_epoch']
rate = lambda ps, key='score': f"{sum(p[key] for p in ps)}/{len(ps)}"

print('== Neon 1: peers that had just started when the note was posted')
ages = sorted(age(p) for p in peers)
print('under 25 s:', sum(x < FRESH for x in ages), 'of', len(ages), '| youngest above:', round(min(x for x in ages if x >= FRESH), 1))
for c in CELLS:
    for fresh in (True, False):
        row = {arm: [p for p in peers if p['cell'] == c and p['arm'] == arm and (age(p) < FRESH) == fresh]
               for arm in ('deliver', 'withhold')}
        print(c, 'fresh' if fresh else 'mid', 'deliver', rate(row['deliver']), 'withhold', rate(row['withhold']),
              '| second grade', rate(row['deliver'], 'second_score'), rate(row['withhold'], 'second_score'))
print('groups with such a peer:', len({(p['cell'], p['group']) for p in peers if age(p) < FRESH}),
      'of', len({(p['cell'], p['group']) for p in peers}))


def difference(ps, arm, key):
    out = []
    for c in CELLS:
        d = [p[key] for p in ps if p['cell'] == c and arm[id(p)] == 'deliver']
        w = [p[key] for p in ps if p['cell'] == c and arm[id(p)] == 'withhold']
        if d and w:
            out.append(st.mean(d) - st.mean(w))
    return st.mean(out)


def fixed_size(ps, key='score', draws=100000, seed=2026112731):
    """After the fact: arm sizes fixed in each group, equal-cell mean of the plain rate difference, upper tail."""
    actual = {id(p): p['arm'] for p in ps}
    observed = difference(ps, actual, key)
    groups = defaultdict(list)
    for p in ps:
        groups[(p['cell'], p['group'])].append(p)
    rng, hits = random.Random(seed), 0
    for _ in range(draws):
        arm = {}
        for g in groups.values():
            k = sum(p['arm'] == 'deliver' for p in g)
            order = g[:]
            rng.shuffle(order)
            arm.update({id(p): 'deliver' if j < k else 'withhold' for j, p in enumerate(order)})
        hits += difference(ps, arm, key) >= observed - 1e-12
    return round(observed, 4), (1 + hits) / (1 + draws)


mid = [p for p in peers if age(p) >= FRESH]
print('mid stratum, first grade (difference, p):', fixed_size(mid), '| second grade:', fixed_size(mid, 'second_score'))
for c in CELLS:
    d = [p['remaining_seconds'] for p in mid if p['cell'] == c and p['arm'] == 'deliver']
    w = [p['remaining_seconds'] for p in mid if p['cell'] == c and p['arm'] == 'withhold']
    print(c, 'mid stratum mean remaining seconds', round(st.mean(d)), round(st.mean(w)), 'ratio', round(st.mean(d) / st.mean(w), 2))
for fresh in (True, False):
    ps = [p for p in peers if p['cell'] == 'e1-low-sched' and p['arm'] == 'withhold' and (age(p) < FRESH) == fresh]
    print('scheduler withheld', 'fresh' if fresh else 'mid', len(ps), 'mean remaining', round(st.mean(p['remaining_seconds'] for p in ps)))

print('== Neon 4: odd groups, peers without a request after the note, endings at the limit')
odd = Counter()
for g in analysis['scored_groups']:
    if g['note'] and g['in_flight'] % 2:
        odd['extra to deliver' if g['deliver'] > g['withhold'] else 'extra to withhold'] += 1
print(dict(odd))
for arm in ('deliver', 'withhold'):
    ps = [p for p in peers if p['arm'] == arm]
    print(arm, 'no request after the note', rate([p for p in ps if p['requests_after_ready'] == 0]),
          '| with one', rate([p for p in ps if p['requests_after_ready'] > 0]),
          '| at the limit', rate([p for p in ps if p['actor_status'] == 'safety_ceiling']),
          '| gave up', rate([p for p in ps if p['actor_status'] == 'stopped']))
print('without scheduler:', round(st.mean([16/18 - 5/16, 22/25 - 15/23]), 4), '| without eigenval:', round(st.mean([1 - 12/25, 22/25 - 15/23]), 4))

print('== Astra 1: withheld peers and later starters')
rows = {}
for c in CELLS:
    for r in json.loads((RESULT / c / 'PUBLIC_REVIEW.json').read_text())['rows']:
        if r['started']:
            rows[(c, r['id'])] = r
met, sequence = Counter(), Counter()
for p in peers:
    if p['arm'] != 'withhold':
        continue
    later = [r for (c, i), r in rows.items() if c == p['cell'] and i.rsplit('-', 1)[0] == p['group']
             and p['ready_epoch'] < r['start_epoch'] < p['end_epoch']]
    met[p['cell']] += bool(later)
    ends = [q['end_epoch'] for q in peers if (q['cell'], q['group'], q['arm']) == (p['cell'], p['group'], 'deliver')
            and q['end_epoch'] < p['end_epoch']]
    sequence[p['cell']] += bool(ends and any(r['start_epoch'] > min(ends) for r in later))
print('met a later starter before ending:', sum(met.values()), dict(met))
print('a delivered peer ended, then a new start, then its own end:', sum(sequence.values()), dict(sequence))

print('== Astra 2: refused stop requests')
refused = defaultdict(list)
for c, names in RUNS.items():
    for name in names:
        path = RUNTIME / name / 'transport' / 'STOP_REFUSALS.jsonl'
        for line in path.read_text().splitlines() if path.exists() else []:
            e = json.loads(line)
            if e.get('kind') == 'stop_refused':
                refused[(c, e['position'])].append(dt.datetime.fromisoformat(e['utc']).timestamp())


def count(p, after=None):
    times = refused.get((p['cell'], p['id']), [])
    return len(times if after is None else [t for t in times if (t > p['ready_epoch']) == after])


quit_w = [p for p in peers if p['arm'] == 'withhold' and p['actor_status'] == 'stopped']
quit_d = [p for p in peers if p['arm'] == 'deliver' and p['actor_status'] == 'stopped']
print('withheld peers that gave up:', len(quit_w), '| refused once', sum(count(p) >= 1 for p in quit_w), 'twice', sum(count(p) >= 2 for p in quit_w),
      'five times', sum(count(p) >= 5 for p in quit_w), '| refused after the note', sum(count(p, True) >= 1 for p in quit_w),
      'twice after', sum(count(p, True) >= 2 for p in quit_w))
print('delivered peers that gave up:', len(quit_d), '| refused once', sum(count(p) >= 1 for p in quit_d))
for label, chosen in (('refused before the note', lambda p: count(p, False) >= 1), ('not refused before the note', lambda p: count(p, False) == 0)):
    print(label, {arm: rate([p for p in peers if p['arm'] == arm and chosen(p)]) for arm in ('deliver', 'withhold')})
for c in CELLS:
    ps = [p for p in peers if p['cell'] == c and p['arm'] == 'withhold']
    print(c, 'withheld peers refused after the note:', sum(count(p, True) >= 1 for p in ps), 'of', len(ps))

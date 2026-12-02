"""Exploratory, post-hoc: peers in flight when the note is ready, by arm.

Reads the formal round's locked public records and the scores already read once
(ANALYSIS.json). Writes nothing. Not a judgment.
"""
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(sys.argv[1])
CELLS = ['b2-low-sched', 'b2-medium-eig', 'b2-high-sparql', 'b2-medium-mjcf']
analysis = json.loads((ROOT / 'ANALYSIS.json').read_text())
rewards = {}
for g in analysis['scored_groups']:
    for k, v in g['rewards'].items():
        rewards[(g['cell'], k)] = v


def med(xs):
    return round(statistics.median(xs)) if xs else None


def frac(xs):
    return f"{sum(xs)}/{len(xs)}" if xs else '0/0'


peers = []
for cell in CELLS:
    pub = json.loads((ROOT / cell / 'PUBLIC_REVIEW.json').read_text())
    groups = {g['group']: g for g in pub['groups']}
    for r in pub['rows']:
        if r.get('kind') != 'attempt' or not r.get('started'):
            continue
        gid = r['id'].rsplit('-', 1)[0]
        g = groups.get(gid)
        if not g or g['mode'] not in ('new_only', 'on_finish'):
            continue
        ready = g.get('note_ready_epoch')
        if not ready or not r.get('running_at_note_ready'):
            continue
        if r['id'] == g.get('source_position'):
            continue
        rew = rewards.get((cell, r['id']))
        peers.append(dict(
            cell=cell, group=gid, mode=g['mode'], id=r['id'], n=r['n'],
            elapsed=ready - r['start_epoch'],
            remaining=(r['end_epoch'] - ready) if r.get('end_epoch') else None,
            status=r.get('actor_status'), reward=rew,
            later_requests=r.get('requests_after_note_ready'),
            delivered=bool(r.get('note_delivered')),
            source_seconds=g.get('source_seconds'), ready_seconds=g.get('note_ready_seconds'),
            block=r['block']))

print('cell           arm        peers  right      median_remaining_s  statuses')
for cell in CELLS:
    for mode in ('new_only', 'on_finish'):
        ps = [p for p in peers if p['cell'] == cell and p['mode'] == mode]
        sc = [p for p in ps if p['reward'] is not None]
        st = {}
        for p in ps:
            st[p['status']] = st.get(p['status'], 0) + 1
        print(f"{cell:14s} {mode:10s} {len(ps):5d}  {frac([p['reward'] for p in sc]):9s}  "
              f"{str(med([p['remaining'] for p in ps if p['remaining'] is not None])):>8s}            {st}")
    print()

print('--- on_finish only: assigned vs actually delivered')
for cell in CELLS:
    ps = [p for p in peers if p['cell'] == cell and p['mode'] == 'on_finish']
    d = [p for p in ps if p['delivered']]
    nd = [p for p in ps if not p['delivered']]
    print(f"{cell:14s} delivered {len(d)} right {frac([p['reward'] for p in d if p['reward'] is not None])} | "
          f"not delivered {len(nd)} right {frac([p['reward'] for p in nd if p['reward'] is not None])} "
          f"(later requests of the undelivered: {[p['later_requests'] for p in nd]})")

print()
print('--- split by how long the peer had been running when the note was ready (seconds), per cell')
for cell in CELLS:
    ps = [p for p in peers if p['cell'] == cell]
    cut = statistics.median([p['elapsed'] for p in ps]) if ps else 0
    for label, sel in (('short', lambda p: p['elapsed'] < cut), ('long ', lambda p: p['elapsed'] >= cut)):
        row = []
        for mode in ('new_only', 'on_finish'):
            q = [p for p in ps if p['mode'] == mode and sel(p)]
            row.append(f"{mode} n={len(q)} right {frac([p['reward'] for p in q if p['reward'] is not None])} "
                       f"rem {med([p['remaining'] for p in q if p['remaining'] is not None])}")
        print(f"{cell:14s} elapsed {label} (cut {cut:.0f}s): " + ' | '.join(row))
    print()

print('--- per cell: note timing')
for cell in CELLS:
    pub = json.loads((ROOT / cell / 'PUBLIC_REVIEW.json').read_text())
    for mode in ('new_only', 'on_finish'):
        gs = [g for g in pub['groups'] if g['mode'] == mode and g.get('finished')]
        withnote = [g for g in gs if g.get('note_ready_epoch')]
        print(f"{cell:14s} {mode:10s} groups {len(gs)} with note {len(withnote)} "
              f"median note-ready s {med([g['note_ready_seconds'] for g in withnote])} "
              f"median group s {med([g['seconds'] for g in gs])}")

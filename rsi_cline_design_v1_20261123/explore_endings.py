"""Exploratory: how attempts WITHOUT a note end, per task point (public records only).

Screens (round mode): first wave = round 1. Formal round: round-mode first wave,
and async attempts that were never given a note. Writes nothing.
"""
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

BASE = Path(sys.argv[1])
SETS = [
    ('task_screen_bline_v2_result_v1_20261118', ['s2-low-mjcf', 's2-low-ptcli', 's2-medium-eig', 's2-medium-cfi',
                                                 's2-low-eig', 's2-low-gitmb', 's2-high-sparql']),
    ('task_screen_bline_v2b_result_v1_20261119', ['s3-low-pmars', 's3-none-ptcli', 's3-medium-mjcf']),
    ('rsi_bline_v2_result_v1_20261121', ['b2-low-sched', 'b2-medium-eig', 'b2-high-sparql', 'b2-medium-mjcf']),
]


def med(xs):
    return round(statistics.median(xs)) if xs else None


print('cell            no-note attempts  endings                                   median s by ending')
for d, cells in SETS:
    for cell in cells:
        p = BASE / d / cell / 'PUBLIC_REVIEW.json'
        if not p.exists():
            print(cell, 'no public record')
            continue
        pub = json.loads(p.read_text())
        groups = {g['group']: g for g in pub.get('groups', [])}
        rows = [r for r in pub['rows'] if r.get('kind') == 'attempt' and r.get('started') and r.get('ended')]
        sel = []
        for r in rows:
            gid = r['id'].rsplit('-', 1)[0]
            g = groups.get(gid, {})
            mode = g.get('mode')
            if r.get('note_delivered'):
                continue
            if r.get('memory'):
                continue
            ready = g.get('note_ready_epoch')
            if mode in ('new_only', 'on_finish', 'sequential') and ready and r['start_epoch'] >= ready:
                continue
            if mode in (None, 'round') and r.get('round') not in (None, 1):
                continue
            sel.append(r)
        c = Counter(r.get('actor_status') for r in sel)
        t = {k: med([r['active_seconds'] for r in sel if r.get('actor_status') == k and r.get('active_seconds')]) for k in c}
        n = len(sel)
        stopped = c.get('stopped', 0)
        print(f"{cell:15s} {n:4d}   stopped {stopped:3d} ({stopped / n:.0%})  {dict(c)}   {t}")
    print()

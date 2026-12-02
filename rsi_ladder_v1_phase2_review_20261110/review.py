"""The measurement's public record, locked before any score is read.

The cell package's record of one run directory (rsi_ladder_v2_20261110.review.collect: positions, phases, the block),
plus Phase 2's own timeline (timeline.py). Opens no score file. Written once.
"""
import argparse
import json
import os
import time

from rsi_ladder_v2_20261110 import review as cell_review
from . import PROCESS, REVIEW, ROOT
from .timeline import boundaries, events, timeline


def collect():
    value = cell_review.collect({1: ROOT / PROCESS})
    line = timeline(events())
    value.update(cell_id=None, measurement=PROCESS, phase2_timeline=line,
                 phase2_under_a_ceiling={str(m): boundaries(line, m) for m in (60, 90, 120, 180)})
    return value


def lock(comment):
    value = collect()
    if not all(x['terminal'] for x in value['processes']):
        raise RuntimeError('Review only after the run has ended')
    if not comment.strip():
        raise ValueError('Give the reviewer comment')
    value = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), scores_read=False, reviewer_comment=comment,
                 **value, files_opened=cell_review.FILES + '; Phase 2\'s EVENTS.jsonl')
    fd = os.open(REVIEW, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)           # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--comment', default='')
    args = parser.parse_args()
    if args.lock:
        value = lock(args.comment)
    elif args.show:
        value = collect()
    else:
        parser.error('Use --show or --lock')
    rows = [dict(id=r['id'], status=r.get('actor_status'), seconds=round(r.get('active_seconds') or 0), graded=r.get('graded'),
                 memory=r.get('memory'), marks=r.get('marks')) for r in value['rows'] if r['started']]
    line = value['phase2_timeline']
    print(json.dumps(dict(processes=value['processes'], blocks=value['blocks'], phases=value['phases'], positions=rows,
                          phase2=dict(minutes=line.get('minutes'), target_cycles=line['target_cycles'],
                                      evolutions=line['evolutions'], projects=line['projects']),
                          under_a_ceiling=value['phase2_under_a_ceiling']), ensure_ascii=False, indent=1, default=str))

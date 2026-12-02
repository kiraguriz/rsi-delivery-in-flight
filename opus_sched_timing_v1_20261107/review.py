"""The public review, locked before any score is read.

Per position: opus-medium-note1's public figures, whether and when the note was delivered, and whether a program written
at or after the delivery uses the note's eight shapes (for N: any program). Opens only START.json, PUBLIC_LOCK.json,
actor/result.json, QUEUE.jsonl, DELIVERY.jsonl, DELIVERED.json, DECISIONS.jsonl, public actor files and the transport's
STOP_REFUSALS.jsonl, over every attempt of this run. This file names no score file.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from opus_medium_note_v1_20261107.review import public_row as previous_row
from opus_sparql_note_v1_20261105.analyze import jsonl
from rsiagent_return_v3.records import claim, utc
from .shapes import uses_marker
from . import protocol as p

LOCK = 'PUBLIC_REVIEW.json'


def roots():
    return [r for r in p.attempts_before()+[p.OUTPUT] if r.exists()]


def public_row(root, folder):
    row = previous_row(root, folder)
    row['task'], row['block'], row['arm'] = p.split(folder.name)
    row['base'] = folder.name.split('-r')[0]
    delivered = p.read(folder/'DELIVERED.json') if (folder/'DELIVERED.json').exists() else None
    row.update(delay=p.DELAYS.get(row['arm']), delivered=delivered is not None,
               delivered_elapsed=delivered['elapsed_seconds'] if delivered else None)
    after = delivered['epoch'] if delivered else (None if row['arm'] != 'N' else 0.)
    row['uses_shapes_after_delivery'] = uses_marker(folder, after) if after is not None else False
    return row


def rows_of():
    out = []
    for root in roots():
        folders = sorted((root/'positions').glob('*')) if (root/'positions').is_dir() else []
        out += [public_row(root, f) for f in folders if p.split(f.name)[0] is not None]
    return out


def summary(rows):
    out = {}
    for arm in p.ARMS:
        rs = [r for r in rows if r['arm'] == arm and r['started']]
        out[arm] = dict(positions=len(rs), delivered=sum(r['delivered'] for r in rs),
                        uses_shapes=sum(r['uses_shapes_after_delivery'] for r in rs),
                        statuses=dict(Counter(str(r['actor_status']) for r in rs)))
    return out


def lock(comment):
    if not (p.OUTPUT/'TERMINAL.json').exists():
        raise RuntimeError('Review only after the run has ended')
    if not comment.strip():
        raise ValueError('Quote the reviewer comment')
    rows = rows_of()
    value = dict(utc=utc(), scores_read=False, reviewer_comment=comment, rows=rows, summary=summary(rows),
                 files_opened='START, PUBLIC_LOCK, actor/result, QUEUE, DELIVERY, DELIVERED, DECISIONS, public actor files, '
                              'STOP_REFUSALS; never a score')
    claim(p.OUTPUT/LOCK, value)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--comment', default='')
    args = parser.parse_args()
    if args.lock:
        value = lock(args.comment)
        print(json.dumps(dict(locked=str(p.OUTPUT/LOCK), positions=len(value['rows']), summary=value['summary']), ensure_ascii=False))
    elif args.show:
        rows = rows_of()
        print(json.dumps(dict(rows=rows, summary=summary(rows)), ensure_ascii=False, indent=1, default=str))
    else:
        parser.error('Use --show or --lock')

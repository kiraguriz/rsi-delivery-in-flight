"""The public review, locked before any score is read: each position's public figures and the adoption verdict.

opus-medium-note1's review for one task and two arms. Opens only START.json, PUBLIC_LOCK.json, actor/result.json,
QUEUE.jsonl, DELIVERY.jsonl, DECISIONS.jsonl, public actor files, the transport's STOP_REFUSALS.jsonl and the note's
NOTE.json / NOTE_LOCK.json, over every attempt of this run. This file names no score file.
"""
import argparse
import json
from pathlib import Path

from opus_medium_note_v1_20261107.review import public_row as previous_row
from opus_sparql_note_v1_20261105.adoption import judge
from rsiagent_return_v3.records import claim, utc
from .writer import present
from . import protocol as p

LOCK = 'PUBLIC_REVIEW.json'


def roots():
    return [r for r in p.attempts_before()+[p.OUTPUT] if r.exists()]


def public_row(root, folder):
    row = previous_row(root, folder)          # its fields come from public files only
    row['task'], row['pair'], row['arm'] = p.split(folder.name)
    return row


def rows_of():
    out = []
    for root in roots():
        folders = sorted((root/'positions').glob('*')) if (root/'positions').is_dir() else []
        out += [public_row(root, f) for f in folders if p.split(f.name)[0] is not None]
    return out


def adoption(rows):
    note_root = p.OUTPUT/'notes'/'sched'
    lock, note = p.read(note_root/'NOTE_LOCK.json'), p.read(note_root/'NOTE.json')
    markers = [m for m in lock['markers'] if m['effective']]
    seen = []
    for r in rows:
        if not r['started']:
            continue
        folder = Path(p.OUT_ROOT/r['attempt']/'positions'/r['id'])
        texts = [x.read_text(errors='replace') for x in sorted((folder/'actor').glob('iter_*/program.*'))]
        seen.append(dict(id=r['id'], arm=r['arm'], hits=[any(present(m, t) for t in texts) for m in markers]))
    started = {a: sum(s['arm'] == a for s in seen) for a in ('M', 'N')}
    per_marker = [dict(marker=m['shown'], kind=m['kind'], baseline_attempts=m['baseline_attempts'],
                       **{a: sum(s['hits'][i] for s in seen if s['arm'] == a) for a in ('M', 'N')}) for i, m in enumerate(markers)]
    return dict(verdict=judge(per_marker, started, lock['table']), per_marker=per_marker, started=started,
                ineffective=[m['shown'] for m in lock['markers'] if not m['effective']],
                source_numbers_in_note=lock['source_numbers_in_note'], note=note['text'], note_sha256=note['sha256'])


def lock(comment):
    if not (p.OUTPUT/'TERMINAL.json').exists():
        raise RuntimeError('Review only after the run has ended')
    if not comment.strip():
        raise ValueError('Quote the reviewer comment')
    rows = rows_of()
    value = dict(utc=utc(), scores_read=False, reviewer_comment=comment, rows=rows, adoption=adoption(rows),
                 files_opened='START, PUBLIC_LOCK, actor/result, QUEUE, DELIVERY, DECISIONS, public actor files, '
                              'STOP_REFUSALS, the note; never a score')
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
        print(json.dumps(dict(locked=str(p.OUTPUT/LOCK), positions=len(value['rows']), adoption=value['adoption']['verdict']),
                         ensure_ascii=False))
    elif args.show:
        rows = rows_of()
        print(json.dumps(dict(rows=rows, adoption={k: v for k, v in adoption(rows).items() if k != 'note'}),
                         ensure_ascii=False, indent=1, default=str))
    else:
        parser.error('Use --show or --lock')

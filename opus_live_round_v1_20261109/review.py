"""The public review, locked before any score is read.

Per position: opus-medium-note1's public figures, its group, round and start, whether and when the group's note reached it,
and whether a program written at or after the delivery contains one of the note's integer runs or code spans (locked with
the note). Per group: GROUP.json's public times (first start, last Actor end, source, note ready, writer outcome, memory
wait). Opens only START.json, PUBLIC_LOCK.json, actor/result.json, QUEUE.jsonl, DELIVERY.jsonl, DELIVERED.json,
DECISIONS.jsonl, public actor files, STOP_REFUSALS.jsonl, GROUP.json and the notes' NOTE.json / NOTE_LOCK.json. Names no
score file.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from opus_medium_note_v1_20261107.review import public_row as previous_row
from opus_sparql_note_v1_20261105.writer import present
from opus_sched_timing_v1_20261107.shapes import program_epochs
from rsiagent_return_v3.records import claim, utc
from . import protocol as p

LOCK = 'PUBLIC_REVIEW.json'


def roots():
    return [r for r in p.attempts_before()+[p.OUTPUT] if r.exists()]


def note_markers(root, group):
    path = root/'notes'/group/'NOTE_LOCK.json'
    return p.read(path)['markers'] if path.exists() else []


def uses_note(folder, after, markers):
    if not markers:
        return None
    epochs = program_epochs(folder)
    for prog in sorted(Path(folder, 'actor').glob('iter_*/program.*')):
        moment = epochs.get(int(prog.parent.name.split('_', 1)[1]))
        if moment is not None and moment >= after and any(present(m, prog.read_text(errors='replace')) for m in markers):
            return True
    return False


def public_row(root, folder):
    row = previous_row(root, folder)
    m = p.POSITION.match(folder.name)
    row.update(task=p.TASK, block=int(m['block']), pair=int(m['block']), arm=m['arm'], k=int(m['k']),
               round=1 if int(m['k']) <= p.ROUND else 2, base=folder.name.split('-r')[0],
               group=p.group_of(int(m['block']), m['arm'], int(m['retry']) if m['retry'] else None))
    if not row['started']:
        return row
    start = p.read(folder/'START.json')['epoch']
    delivered = p.read(folder/'DELIVERED.json') if (folder/'DELIVERED.json').exists() else None
    row.update(start_epoch=start, delivered=delivered is not None,
               delivered_elapsed=delivered['elapsed_seconds'] if delivered else None,
               delivered_on_first_request=bool(delivered) and delivered['request_ordinal'] == 1,
               uses_note_after_delivery=uses_note(folder, delivered['epoch'], note_markers(root, row['group']))
                                        if delivered else False)
    return row


def group_row(root, folder):
    g = p.read(folder/'GROUP.json')
    first = g['first_start_epoch']
    note = g.get('note')
    return dict(group=g['group'], arm=g['arm'], block=g['block'], attempt=root.name, seconds=g['seconds'],
                source=g['source'], source_seconds=(g['source']['epoch']-first) if g.get('source') and first else None,
                note_ready_seconds=(note['ready_epoch']-first) if note and first else None,
                writer=g['writer'], memory_wait_seconds=g['memory_wait_seconds'])


def rows_of():
    out, groups = [], []
    for root in roots():
        folders = sorted((root/'positions').glob('*')) if (root/'positions').is_dir() else []
        out += [public_row(root, f) for f in folders if p.POSITION.match(f.name)]
        gs = sorted((root/'groups').glob('*')) if (root/'groups').is_dir() else []
        groups += [group_row(root, f) for f in gs if (f/'GROUP.json').exists()]
    return out, groups


def summary(rows, groups):
    out = {}
    for arm in p.ARMS:
        rs = [r for r in rows if r['arm'] == arm and r['started']]
        gs = [g for g in groups if g['arm'] == arm]
        out[arm] = dict(positions=len(rs), groups=len(gs),
                        groups_with_note=sum(g['note_ready_seconds'] is not None for g in gs),
                        delivered=sum(r['delivered'] for r in rs),
                        delivered_mid_run=sum(r['delivered'] and not r['delivered_on_first_request'] for r in rs),
                        delivered_at_start=sum(r['delivered_on_first_request'] for r in rs),
                        uses_note=sum(bool(r['uses_note_after_delivery']) for r in rs),
                        statuses=dict(Counter(str(r['actor_status']) for r in rs)))
    return out


def lock(comment):
    if not (p.OUTPUT/'TERMINAL.json').exists():
        raise RuntimeError('Review only after the run has ended')
    if not comment.strip():
        raise ValueError('Quote the reviewer comment')
    rows, groups = rows_of()
    value = dict(utc=utc(), scores_read=False, reviewer_comment=comment, rows=rows, groups=groups,
                 summary=summary(rows, groups),
                 files_opened='START, PUBLIC_LOCK, actor/result, QUEUE, DELIVERY, DELIVERED, DECISIONS, public actor files, '
                              'STOP_REFUSALS, GROUP, NOTE, NOTE_LOCK; never a score')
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
        print(json.dumps(dict(locked=str(p.OUTPUT/LOCK), positions=len(value['rows']), groups=len(value['groups']),
                              summary=value['summary']), ensure_ascii=False))
    elif args.show:
        rows, groups = rows_of()
        print(json.dumps(dict(rows=rows, groups=groups, summary=summary(rows, groups)), ensure_ascii=False, indent=1,
                         default=str))
    else:
        parser.error('Use --show or --lock')

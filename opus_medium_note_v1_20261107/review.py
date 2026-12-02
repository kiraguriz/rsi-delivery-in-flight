"""The public review, locked before any score is read: each position's public figures and each task's adoption verdict.

Opens only START.json, PUBLIC_LOCK.json, actor/result.json, QUEUE.jsonl, DELIVERY.jsonl, DECISIONS.jsonl, actor/iter_*
public files, the transport's STOP_REFUSALS.jsonl and the notes' NOTE.json / NOTE_LOCK.json, over every attempt of this run.
This file names no score file. The primary time metric (seconds to the first Verifier check) is fixed here, before scores.
"""
import argparse
import json
from pathlib import Path

from opus_effort_screen_v1_20261106.review import first_fix, window
from opus_sparql_note_v1_20261105.analyze import jsonl, verifier_time, first_check, summaries
from opus_sparql_note_v1_20261105.adoption import judge
from rsiagent_return_v3.records import claim, utc
from .writer import present
from . import protocol as p

LOCK = 'PUBLIC_REVIEW.json'


def roots():
    return [r for r in p.attempts_before()+[p.OUTPUT] if r.exists()]


def public_row(root, folder):
    name, pair, arm = p.split(folder.name)
    row = dict(id=folder.name, base=folder.name.split('-r')[0], task=name, pair=pair, arm=arm, attempt=root.name,
               started=(folder/'START.json').exists())
    if not row['started']:
        return row
    start = p.read(folder/'START.json')['epoch']
    lock = p.read(folder/'PUBLIC_LOCK.json') if (folder/'PUBLIC_LOCK.json').exists() else {}
    result = p.read(folder/'actor/result.json') if (folder/'actor/result.json').exists() else {}
    active = lock.get('active_seconds')
    verifier = sessions = check = None
    if active is not None:
        queue = jsonl(folder/'QUEUE.jsonl')
        verifier, sessions = verifier_time(start, active, queue, jsonl(folder/'DELIVERY.jsonl'))
        check = first_check(start, queue)
    fix = first_fix(folder)
    fix_seconds = fix-start if fix is not None else None
    count, _ = summaries(folder)
    delivery = jsonl(folder/'DELIVERY.jsonl')
    refused = [e for e in jsonl(root/'transport/STOP_REFUSALS.jsonl') if e.get('position') == folder.name]
    inspections = result.get('inspections') or []
    row.update(ended=bool(lock), actor_status=result.get('status'), active_seconds=active, verifier_seconds=verifier,
        verifier_sessions=sessions, actor_seconds=active-verifier if verifier is not None else None,
        first_check_seconds=check, first_fix_seconds=fix_seconds,
        experience_window_seconds=window(fix_seconds, check, active) if active is not None else None,
        checker_verdicts=[x[1] for x in inspections if isinstance(x, list) and len(x) == 2],
        stop_refusals=len(refused), summaries=count,
        material_on_first_request=bool(delivery) and bool(delivery[0].get('visible_note_hashes'))
                                  and delivery[0].get('first_injection') is True,
        iterations=len(list((folder/'actor').glob('iter_*'))) if (folder/'actor').exists() else 0)
    return row


def rows_of():
    out = []
    for root in roots():
        folders = sorted((root/'positions').glob('*')) if (root/'positions').is_dir() else []
        out += [public_row(root, f) for f in folders if p.split(f.name)[0] is not None]
    return out


def adoption(name, rows):
    """opus-sparql-note1's table on this task's locked note, M vs N; E counted beside."""
    note_root = p.OUTPUT/'notes'/p.SHORT[name]
    lock, note = p.read(note_root/'NOTE_LOCK.json'), p.read(note_root/'NOTE.json')
    markers = [m for m in lock['markers'] if m['effective']]
    arms = ('M', 'N', 'E') if name == p.SCHED else ('M', 'N')
    seen = []
    for r in rows:
        if r['task'] != name or not r['started']:
            continue
        folder = Path(p.OUT_ROOT/r['attempt']/'positions'/r['id'])
        texts = [x.read_text(errors='replace') for x in sorted((folder/'actor').glob('iter_*/program.*'))]
        seen.append(dict(id=r['id'], arm=r['arm'], hits=[any(present(m, t) for t in texts) for m in markers]))
    started = {a: sum(s['arm'] == a for s in seen) for a in arms}
    per_marker = [dict(marker=m['shown'], kind=m['kind'], baseline_attempts=m['baseline_attempts'],
                       **{a: sum(s['hits'][i] for s in seen if s['arm'] == a) for a in arms}) for i, m in enumerate(markers)]
    return dict(verdict=judge(per_marker, started, lock['table']), per_marker=per_marker, started=started,
                ineffective=[m['shown'] for m in lock['markers'] if not m['effective']],
                answer_reuse=lock['answer_reuse'], note=note['text'], note_sha256=note['sha256'])


def lock(comment):
    if not (p.OUTPUT/'TERMINAL.json').exists():
        raise RuntimeError('Review only after the run has ended')
    if not comment.strip():
        raise ValueError('Quote the reviewer comment')
    rows = rows_of()
    value = dict(utc=utc(), scores_read=False, reviewer_comment=comment, rows=rows,
                 adoption={name: adoption(name, rows) for name in p.TASKS},
                 files_opened='START, PUBLIC_LOCK, actor/result, QUEUE, DELIVERY, DECISIONS, public actor files, '
                              'STOP_REFUSALS, the notes; never a score')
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
        print(json.dumps(dict(locked=str(p.OUTPUT/LOCK), positions=len(value['rows']),
                              adoption={k: v['verdict'] for k, v in value['adoption'].items()}), ensure_ascii=False))
    elif args.show:
        rows = rows_of()
        print(json.dumps(dict(rows=rows, adoption={n: {k: v for k, v in adoption(n, rows).items() if k != 'note'}
                                                   for n in p.TASKS}), ensure_ascii=False, indent=1, default=str))
    else:
        parser.error('Use --show or --lock')

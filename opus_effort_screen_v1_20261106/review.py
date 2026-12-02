"""Public figures of each position, locked before any score is read. Reads only the Actor's public records; the source names no
score file. The rule in LOCK.json does not use these figures; they say what a task in range could carry in a later step.
"""
import argparse
import json
from pathlib import Path
import re

from opus_git_live_v2_20261103.mechanism import Trigger
from opus_sparql_note_v1_20261105.analyze import jsonl, verifier_time, first_check, summaries
from rsiagent_return_v3.records import claim, utc
from . import protocol as p

LOCK = 'PUBLIC_REVIEW.json'
PROGRAMS = ('program.sh', 'program.py')


def observations(folder):
    rows = []
    for d in jsonl(folder/'DECISIONS.jsonl'):
        if d.get('kind') != 'program':
            continue
        step = folder/'actor'/f"iter_{d['number']:02d}"
        if (step/'trace_meta.json').exists() and (step/'trace.txt').exists():
            meta = p.read(step/'trace_meta.json')
            rows.append(dict(number=d['number'], ended=d['epoch']+(meta.get('secs') or 0), meta=meta,
                             text=(step/'trace.txt').read_text(errors='replace')))
    return sorted(rows, key=lambda r: r['number'])


def first_fix(folder):
    """When a public observation first succeeded after failed ones (opus-git-live2's Trigger), or None."""
    trigger = Trigger()
    for row in observations(folder):
        if trigger.observe(row['text'], row['meta']):
            return row['ended']
    return None


def window(fix_seconds, check_seconds, active_seconds):
    if fix_seconds is None:
        return 0.
    end = check_seconds if check_seconds is not None else active_seconds
    return max(0., end-fix_seconds)


def flags(folder):
    found = {}
    for step in sorted((folder/'actor').glob('iter_*')):
        for name in PROGRAMS:
            if (step/name).exists():
                text = (step/name).read_text(errors='replace')
                for label, pattern in p.COMMON_PATTERNS.items():
                    if re.search(pattern, text, re.I):
                        found.setdefault(label, []).append(step.name)
    return found


def public_row(root, folder):
    name, effort, repeat = p.split(folder.name)
    row = dict(id=folder.name, task=name, effort=effort, repeat=repeat, attempt=root.name, started=(folder/'START.json').exists())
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
    refused = [e for e in jsonl(root/'transport/STOP_REFUSALS.jsonl') if e.get('position') == folder.name]
    inspections = result.get('inspections') or []
    row.update(ended=bool(lock), actor_status=result.get('status'), stop_reason=result.get('reason'),
        active_seconds=active, verifier_seconds=verifier, verifier_sessions=sessions,
        actor_seconds=active-verifier if verifier is not None else None, first_check_seconds=check,
        first_fix_seconds=fix_seconds, experience_window_seconds=window(fix_seconds, check, active) if active is not None else None,
        window_to_end_seconds=window(fix_seconds, None, active) if active is not None else None,
        checker_verdicts=[x[1] for x in inspections if isinstance(x, list) and len(x) == 2],
        stop_refusals=len(refused), summaries=count,
        iterations=len(list((folder/'actor').glob('iter_*'))) if (folder/'actor').exists() else 0,
        flags=flags(folder) if (folder/'actor').exists() else {})
    return row


def rows_of(root):
    folders = sorted((root/'positions').glob('*')) if (root/'positions').is_dir() else []
    return [public_row(root, f) for f in folders if p.split(f.name)[0] is not None]


def lock(root=None):
    root = root or p.OUTPUT
    if p.read(root/'STATUS.json')['stage'] not in ('completed', 'stopped_requires_review'):
        raise RuntimeError('Review only after the run has ended')
    value = dict(utc=utc(), scores_read=False, rows=rows_of(root))
    claim(root/LOCK, value)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    args = parser.parse_args()
    if not args.lock:
        parser.error('Use --lock')
    print(json.dumps(dict(locked=str(p.OUTPUT/LOCK), positions=len(lock()['rows']))))

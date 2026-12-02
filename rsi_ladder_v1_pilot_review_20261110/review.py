"""The pilot's public record, locked before any score is read.

Per position: its part, whether it is a practice attempt or an exam, start, end state and active seconds, whether an
exam carried memory, whether a practice attempt got the group's note. Per group: GROUP.json's public times. Per phase
of the original: its own result record. Per exam set and part: wall time from SCHEDULE.jsonl.
Opens only START.json, PUBLIC_LOCK.json, the INTERRUPTED_* / GRADE_FAILED markers' names, GROUP.json, phase-result.json,
phase*_INTERRUPTED.json, SCHEDULE.jsonl, TERMINAL.json and CLEANUP.json. Names no score file.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
import time

from . import PARTS, POSITION, PROCESSES, REVIEW, ROOT, lines, read


def epoch(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def position_row(process, folder):
    m = POSITION.match(folder.name)
    row = dict(id=folder.name, process=process, part=m['part'], kind='attempt' if m['kind'] == 'a' else 'exam',
               n=int(m['n']), started=(folder / 'START.json').exists())
    if not row['started']:
        return row
    start = read(folder / 'START.json')
    lock = read(folder / 'PUBLIC_LOCK.json') if (folder / 'PUBLIC_LOCK.json').exists() else {}
    outcome = lock.get('outcome') or {}
    marks = [n for n in ('INTERRUPTED_KNOWN', 'INTERRUPTED_UNKNOWN', 'INTERRUPTED_DOCKER', 'GRADE_FAILED', 'GRADE2_FAILED')
             if (folder / (n + '.json')).exists()]
    row.update(start_epoch=start.get('epoch') or epoch(start['utc']), ended=bool(lock),
               actor_status=outcome.get('actor_status'), state=outcome.get('state'),
               active_seconds=lock.get('active_seconds'), turns=outcome.get('turns'),
               round=(start.get('row') or {}).get('round'), marks=marks,
               memory=bool(start.get('memory_manifest')) if row['kind'] == 'exam' else None,
               note_delivered=lock.get('note_delivered') if row['kind'] == 'attempt' else None,
               graded=(folder / 'RESULT.json').exists())
    return row


def group_row(process, folder):
    g = read(folder / 'GROUP.json')
    first, note, source = g['first_start_epoch'], g.get('note'), g.get('source')
    return dict(group=g['group'], process=process, mode=g['mode']['name'], seconds=g['seconds'],
                practice_seconds=g['practice_seconds'],
                source_position=source['position'] if source else None,
                source_seconds=source['epoch'] - first if source else None,
                note_ready_seconds=note['ready_epoch'] - first if note else None,
                early_items=len(g.get('early_items') or []), memory_wait_seconds=g['memory_wait_seconds'],
                statuses=dict(Counter(v['status'] for v in g['actor_ends'].values())))


def phases(process, root):
    out = []
    base = root / 'blocks/b01/original'
    for name in ('phase1', 'phase2'):
        result, cut = base / name / 'phase-result.json', base / (name + '_INTERRUPTED.json')
        if result.exists():
            r = read(result)
            out.append(dict(process=process, phase=name, ended='result', status=r.get('status'),
                            reason=str(r.get('reason'))[:200], projects=r.get('projects'),
                            wall_seconds=r.get('wall_seconds'), memory_files=len(r.get('memory') or {})))
        elif cut.exists() or (base / name).exists():
            c = read(cut) if cut.exists() else {}
            out.append(dict(process=process, phase=name, ended='interrupted', detail=str(c)[:300]))
    return out


def sections(process, root):
    """Wall time of each stretch of the schedule: an exam set from its start to its last score, a group, a phase."""
    events, out = lines(root / 'SCHEDULE.jsonl'), []
    scored = {e['position']: e['epoch'] for e in events
              if e['kind'] in ('position_scored', 'position_unknown', 'position_docker_failure', 'position_grade_failed')}
    for e in events:
        if e['kind'] == 'exams_start':
            prefix = f"b{e['block']:02d}-{e['exam_kind']}-e"
            ends = [t for name, t in scored.items() if name.startswith(prefix)]
            out.append(dict(process=process, section=e['exam_kind'] + ' exams', memory=e.get('memory'),
                            start_epoch=e['epoch'], seconds=max(ends) - e['epoch'] if ends else None, ended=len(ends)))
        elif e['kind'] == 'group_end':
            out.append(dict(process=process, section=e['group'] + ' practice', seconds=e['seconds']))
        elif e['kind'] in ('phase_end', 'phase_interrupted'):
            out.append(dict(process=process, section=str(e.get('phase')) + ' ' + e['kind'], seconds=e.get('seconds')))
    return out


def collect():
    rows, groups, phase_rows, parts, processes = [], [], [], [], []
    for process in PROCESSES:
        root = ROOT / process
        if not root.exists():
            continue
        terminal = read(root / 'TERMINAL.json') if (root / 'TERMINAL.json').exists() else None
        cleanup = read(root / 'CLEANUP.json') if (root / 'CLEANUP.json').exists() else {}
        processes.append(dict(process=process, terminal=terminal is not None,
                              all_blocks_complete=(terminal or {}).get('all_blocks_complete'),
                              failure=((terminal or {}).get('failure') or {}).get('detail'),
                              elapsed_seconds=cleanup.get('elapsed_seconds'), vm_stopped=cleanup.get('vm_stopped')))
        folders = sorted((root / 'positions').iterdir()) if (root / 'positions').is_dir() else []
        rows += [position_row(process, f) for f in folders if POSITION.match(f.name)]
        gs = sorted((root / 'groups').iterdir()) if (root / 'groups').is_dir() else []
        groups += [group_row(process, f) for f in gs if (f / 'GROUP.json').exists()]
        phase_rows += phases(process, root)
        parts += sections(process, root)
    return dict(processes=processes, rows=rows, groups=groups, phases=phase_rows, sections=parts)


def summary(value):
    out = {}
    for part in PARTS:
        for kind in ('attempt', 'exam'):
            rs = [r for r in value['rows'] if r['part'] == part and r['kind'] == kind and r['started']]
            if rs:
                seconds = sorted(r['active_seconds'] for r in rs if r['active_seconds'] is not None)
                out[f'{part} {kind}'] = dict(
                    positions=len(rs), graded=sum(r['graded'] for r in rs),
                    statuses=dict(Counter(str(r['actor_status']) for r in rs)),
                    median_active_seconds=round(seconds[len(seconds) // 2]) if seconds else None,
                    with_memory=sum(bool(r['memory']) for r in rs) if kind == 'exam' else None,
                    got_note=sum(bool(r['note_delivered']) for r in rs) if kind == 'attempt' else None)
    return out


def lock(comment):
    value = collect()
    if not all(p['terminal'] for p in value['processes']):
        raise RuntimeError('Review only after every process has ended')
    if not comment.strip():
        raise ValueError('Give the reviewer comment')
    value = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), scores_read=False, reviewer_comment=comment,
                 pilot=True, judgments='none in a pilot', **value, summary=summary(value),
                 files_opened='START, PUBLIC_LOCK, GROUP, phase-result, phase*_INTERRUPTED, SCHEDULE, TERMINAL, CLEANUP '
                              'and the names of the ending markers; never a score')
    fd = os.open(REVIEW, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)          # written once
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
        value['summary'] = summary(value)
    else:
        parser.error('Use --show or --lock')
    print(json.dumps({k: value[k] for k in ('processes', 'phases', 'groups', 'sections', 'summary')},
                     ensure_ascii=False, indent=1, default=str))

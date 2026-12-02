"""Phase 2's public timeline from its own event record: target cycles, their Verifier verdicts, practice projects.

Reads blocks/b02/original/phase2/EVENTS.jsonl only (the framework's events: kinds, indices, verdicts, times). No
score, no transcript. Usable while the run is going.
"""
from datetime import datetime
import json

from . import BLOCK, PROCESS, ROOT


def epoch(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def events(root=None, block=BLOCK):
    path = (root or ROOT / PROCESS) / 'blocks' / f'b{block:02d}' / 'original' / 'phase2' / 'EVENTS.jsonl'
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def timeline(rows):
    """Steps with minutes from Phase 2's first event: target cycles (start, verdict), learning, practice projects
    (opened, how the Verifier ended them, closed), and the Curriculum's reviews."""
    if not rows:
        return dict(steps=[], target_cycles=[], projects=[], evolutions=[])
    start = epoch(rows[0]['utc'])
    steps, targets, projects, evolutions = [], [], [], []
    for e in rows:
        minute = round((epoch(e['utc']) - start) / 60, 1)
        kind, payload = e['kind'], e.get('payload') or {}
        if kind == 'TARGET_STARTED':
            targets.append(dict(cycle=payload.get('target_cycle'), start=minute,
                                final_after_stall=payload.get('final_after_curriculum_stall')))
        elif kind == 'TARGET_VERIFIED' and targets:
            targets[-1].update(verified=minute, verdict=payload.get('verdict'))
        elif kind == 'TARGET_LEARNING_COMPLETED' and targets:
            targets[-1].update(learned=minute)
        elif kind in ('PASS_NEXT_EXPERIENCE_REVIEW_STARTED', 'EVOLVE_TRIGGER_IMPORTED'):
            if kind == 'PASS_NEXT_EXPERIENCE_REVIEW_STARTED' or not evolutions or 'end' in evolutions[-1]:
                evolutions.append(dict(index=len(evolutions) + 1, start=minute, projects=0))
        elif kind == 'PROJECT_OPENED':
            projects.append(dict(index=payload.get('project_index'), evolution=len(evolutions), opened=minute))
            if evolutions:
                evolutions[-1]['projects'] += 1
        elif kind == 'MEMORY_PHASE_STARTED' and projects and 'closed' not in projects[-1] and e.get('project_open') != 'False' \
                and payload.get('terminal_outcome') and not (targets and 'learned' not in targets[-1] and 'verified' in targets[-1]):
            projects[-1]['outcome'] = payload.get('terminal_outcome')
        elif kind == 'PROJECT_CLOSED' and projects:
            projects[-1]['closed'] = minute
            if evolutions:
                evolutions[-1]['last_project_closed'] = minute
        if kind.startswith('TARGET') or kind.startswith('PROJECT') or 'REVIEW' in kind or 'CEILING' in kind or 'EVOLVE' in kind:
            steps.append((minute, kind, {k: payload.get(k) for k in ('target_cycle', 'verdict', 'project_index') if k in payload}))
    for i, t in enumerate(targets[1:], start=1):
        if evolutions and i - 1 < len(evolutions):
            evolutions[i - 1]['end'] = t['start']
    return dict(minutes=round((epoch(rows[-1]['utc']) - start) / 60, 1), kinds=sorted({e['kind'] for e in rows}),
                target_cycles=targets, evolutions=evolutions, projects=projects, steps=steps)


def boundaries(line, ceiling_minutes):
    """Where a ceiling of this many minutes would have ended Phase 2. The ceiling is looked at only when a target
    cycle or a round of practice is about to start (rsi_original_v1_20261109.phases), so Phase 2 would have ended at
    the first such start at or after the ceiling, with the memory it had then."""
    starts = sorted([(t['start'], 'target cycle %s' % t['cycle']) for t in line['target_cycles']]
                    + [(e['start'], 'practice round %s' % e['index']) for e in line['evolutions']])
    for minute, what in starts:
        if minute >= ceiling_minutes:
            return dict(ends_at_minute=minute, before=what,
                        target_cycles_done=sum('verified' in t and t['verified'] <= minute for t in line['target_cycles']),
                        projects_closed=sum('closed' in x and x['closed'] <= minute for x in line['projects']))
    return dict(ends_at_minute=None, reading='no start at or after the ceiling: Phase 2 would have run as it did')


if __name__ == '__main__':
    value = timeline(events())
    for key in ('minutes', 'kinds', 'target_cycles', 'evolutions', 'projects'):
        print(key, json.dumps(value.get(key), ensure_ascii=False))

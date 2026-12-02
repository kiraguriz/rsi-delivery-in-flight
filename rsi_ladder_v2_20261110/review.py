"""A cell's public record over all its legs, locked before any score is read.

Per position: its block and part, whether it is a practice attempt or an exam, start, end state and active seconds,
whether an exam carried memory, whether a practice attempt got the group's note. Per group: GROUP.json's public times
and the writer's state. Per phase of the original: its own result record. Per block: whether it ran to its end, which
of its parts are clean, whether it is whole (protocol.clean, protocol.whole).
Opens only START.json, PUBLIC_LOCK.json, the names of the ending markers, GROUP.json, phase-result.json,
phase*_INTERRUPTED.json, BLOCK.json, LEG.json, SCHEDULE.jsonl, TERMINAL.json, CLEANUP.json, ABANDONED.json and the
records of waits before a refused connection was tried again and of requests that ended without a result
(transport/LUNA_UNSENT_RETRIES.jsonl, transport/LUNA_RESENDS.jsonl).
Names no score file. The record is written once, into the directory given with --out (a result directory of the
cell, outside this package).
"""
import argparse
import json
import os
from pathlib import Path
import time

from . import protocol as c
from . import cell
from rsi_ladder_v1_pilot_review_20261110.review import group_row, position_row, sections
from rsi_ladder_v1_pilot_review_20261110 import POSITION

NAME = 'PUBLIC_REVIEW.json'
FILES = ('START, PUBLIC_LOCK, GROUP, phase-result, phase*_INTERRUPTED, BLOCK, LEG, SCHEDULE, TERMINAL, CLEANUP, '
         'ABANDONED and the names of the ending markers; never a score')


def legs(roots=None):
    """{leg number: run directory} of the legs that exist, in order."""
    if roots is not None:
        return dict(roots)
    out, n = {}, 1
    while c.output(n).exists():
        out[n] = c.output(n)
        n += 1
    return out


def phase_rows(process, root, block):
    out = []
    base = Path(root) / 'blocks' / f'b{block:02d}' / 'original'
    for name in ('phase1', 'phase2'):
        result, cut = base / name / 'phase-result.json', base / (name + '_INTERRUPTED.json')
        if result.exists():
            r = cell.read(result)
            out.append(dict(process=process, block=block, phase=name, ended='result', status=r.get('status'),
                            reason=str(r.get('reason'))[:200], wall_seconds=r.get('wall_seconds'),
                            **{k: r.get(k) for k in ('projects', 'target_cycles', 'practice_projects', 'learning_updates',
                                                     'time_limits_inspected', 'machine_ceiling_reached', 'verdict',
                                                     'transition_ready')}))
        elif cut.exists() or (base / name).exists():
            out.append(dict(process=process, block=block, phase=name, ended='interrupted',
                            detail=str(cell.read(cut) if cut.exists() else {})[:300]))
    return out


def block_row(process, leg, root, block, record):
    if record is None:
        return dict(block=block, leg=leg, process=process, finished=False, whole=False, clean={}, pairs=[])
    groups = cell.groups_of(root, record)
    parts = record.get('parts') or {}
    return dict(block=block, leg=leg, process=process, finished=True, order=record.get('order'),
                clean={name: c.clean(name, parts.get(name), groups.get(name)) for name in c.PARTS},
                whole=c.whole(record, groups), pairs=c.pairs_of(record, groups),
                part_seconds={name: round(part.get('part_seconds') or 0) for name, part in parts.items()},
                groups={name: (parts.get(name) or {}).get('group') for name in c.OURS})


def collect(roots=None):
    rows, groups, phases, parts, processes, blocks = [], [], [], [], [], []
    for leg, root in sorted(legs(roots).items()):
        root, process = Path(root), Path(root).name
        terminal = cell.read(root / 'TERMINAL.json') if (root / 'TERMINAL.json').exists() else None
        cleanup = cell.read(root / 'CLEANUP.json') if (root / 'CLEANUP.json').exists() else {}
        abandoned = cell.read(root / 'ABANDONED.json') if (root / 'ABANDONED.json').exists() else None
        waits = root / 'transport' / 'LUNA_UNSENT_RETRIES.jsonl'
        waits = [json.loads(x) for x in waits.read_text().splitlines() if x.strip()] if waits.exists() else []
        errors = root / 'transport' / 'LUNA_RESENDS.jsonl'
        errors = [json.loads(x) for x in errors.read_text().splitlines() if x.strip()] if errors.exists() else []
        leg_record = cell.read(root / 'LEG.json') if (root / 'LEG.json').exists() else {}
        processes.append(dict(process=process, leg=leg, terminal=terminal is not None, abandoned=abandoned,
                              fixes=[f['package'] for f in leg_record.get('fixes') or []],
                              unsent_retries=[dict(lane=w.get('lane'), wait_seconds=w.get('wait_seconds')) for w in waits],
                              requests_without_result=[
                                  dict(lane=e.get('lane'), kind=e.get('unknown_kind'), resent=e.get('resent'),
                                       stream_seconds=e.get('stream_seconds'), wait_seconds=e.get('wait_seconds'))
                                  for e in errors if e.get('kind') == 'luna_request_without_result'],
                              failure=((terminal or {}).get('failure') or {}).get('detail'),
                              elapsed_seconds=cleanup.get('elapsed_seconds') or (abandoned or {}).get('elapsed_seconds'),
                              vm_stopped=cleanup.get('vm_stopped')))
        folders = sorted((root / 'positions').iterdir()) if (root / 'positions').is_dir() else []
        for folder in folders:
            m = POSITION.match(folder.name)
            if m:
                rows.append(dict(position_row(process, folder), block=int(m['block'])))
        gs = sorted((root / 'groups').iterdir()) if (root / 'groups').is_dir() else []
        for folder in gs:
            if (folder / 'GROUP.json').exists():
                g = cell.read(folder / 'GROUP.json')
                seconds = [g['actor_ends'][x]['epoch'] - g['starts'][x] for x in g['positions']]
                groups.append(dict(group_row(process, folder), block=g['block'], writer=g.get('writer'),
                                   attempt_seconds=seconds))
        for block, record in cell.blocks_in(root).items():
            blocks.append(block_row(process, leg, root, block, record))
            phases += phase_rows(process, root, block)
        parts += sections(process, root)
    return dict(cell_id=c.CELL_ID, processes=processes, blocks=blocks, rows=rows, groups=groups, phases=phases,
                sections=parts)


def summary(value):
    whole = [b['block'] for b in value['blocks'] if b['whole']]
    pairs = {name: [b['block'] for b in value['blocks'] if name in b['pairs']] for name in c.COMPARISONS}
    return dict(blocks_started=[b['block'] for b in value['blocks']], whole=whole, pairs=pairs,
                pairs_needed=c.PAIRS_STOP, primary_pairs_count_from_block=c.DEFAULTS_FROM,
                pairs_counted={name: c.counted(name, blocks) for name, blocks in pairs.items()},
                cell_has_its_pairs=c.enough(pairs),
                not_whole={b['block']: ('cut by the end of a leg' if not b['finished'] else
                                        [name for name, ok in b['clean'].items() if not ok])
                           for b in value['blocks'] if not b['whole']},
                positions=sum(r['started'] for r in value['rows']), graded=sum(bool(r.get('graded')) for r in value['rows']),
                ended_without_score=[r['id'] for r in value['rows'] if r['started'] and not r.get('graded')])


def lock(comment, out, roots=None):
    value = collect(roots)
    if not value['processes'] or not all(x['terminal'] or x['abandoned'] for x in value['processes']):
        raise RuntimeError('Review only after every leg has ended')
    if not comment.strip():
        raise ValueError('Give the reviewer comment')
    value = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), scores_read=False, reviewer_comment=comment,
                 **value, summary=summary(value), files_opened=FILES)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    fd = os.open(out / NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)       # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--comment', default='')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.lock and args.out:
        value = lock(args.comment, args.out)
    elif args.show:
        value = collect()
        value['summary'] = summary(value)
    else:
        parser.error('Use --show, or --lock with --out and --comment')
    print(json.dumps({k: value[k] for k in ('processes', 'blocks', 'phases', 'groups', 'summary')},
                     ensure_ascii=False, indent=1, default=str))

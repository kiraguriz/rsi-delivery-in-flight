"""Score-free invariants shared by public review and the admission to analysis."""
from collections import Counter
import math

from . import plan


def check_split(cell, group, ready, source, split):
    peers = split['in_flight']
    if (split['group'] != group or split['cell'] != cell or split['schema'] != 'rsi-eline/1-split'
            or split['seed_label'] != plan.seed_label(cell, group) or split['ready_epoch'] != ready
            or not math.isfinite(ready) or not split['utc']
            or set(peers) != set(split['starts']) or source in peers or len(peers) > 4
            or not set(peers) <= {f'{group}-a{k}' for k in range(1, 9)}
            or peers != sorted(set(peers), key=plan.number)):
        raise ValueError(f'{group}: invalid split identity, roster or time')
    draw = plan.draw(cell, group, peers)
    if type(split['coin']) is not bool or any(split[k] != v for k, v in draw.items()):
        raise ValueError(f'{group}: split differs from seeded draw')


def peer_rows(cell, group, rows):
    split = group['split']
    if split is None:
        return []
    name, ready = group['group'], group['note_ready_epoch']
    # A dying writer may have exclusively created SPLIT before appending note_ready.
    # The roster still has a drawing time, but no receipt or publication can be inferred.
    if ready is None and not group.get('finished', True):
        ready = split['ready_epoch']
    check_split(cell, name, ready, group['source_position'], split)
    by_id = {r['id']: r for r in rows}
    peers = []
    for rid in split['in_flight']:
        row = by_id.get(rid, {})
        start, end = split['starts'][rid], row.get('end_epoch')
        if not math.isfinite(start) or start > ready + 2 or (end is not None and not math.isfinite(end)):
            raise ValueError(f'{rid}: split outside public attempt times')
        received = row.get('received', False)
        after = row.get('requests_after_note_ready')
        if row.get('audit_passed') and received != bool(after and rid in split['deliver']):
            raise ValueError(f'{rid}: receipt inconsistent with arm and post-note requests')
        peers.append(dict(id=rid, group=name, block=group['block'], arm='deliver' if rid in split['deliver']
                          else 'withhold', start_epoch=start, end_epoch=end, ready_epoch=ready,
                          remaining_seconds=max(0, end-ready) if end is not None else None,
                          actor_status=row.get('actor_status'), received=received,
                          received_after_seconds=row['receipt_epoch']-ready if received else None,
                          requests_after_ready=row.get('requests_after_note_ready'),
                          # The scheduler learns of an end only after the attempt's verifier sessions are closed,
                          # so an attempt can still be on the roster although its Actor ended before the note.
                          ended_before_ready=end is not None and end < ready,
                          boundary_within_2s=abs(start-ready) <= 2 or end is not None and abs(end-ready) <= 2))
    return peers


def reasons(group, rows):
    out = []
    if not group['finished']:
        out.append('missing GROUP.json')
    expected = {f"{group['group']}-a{k}" for k in range(1, 9)}
    if {r['id'] for r in rows} != expected or not all(
            r['started'] and r.get('ended') and r.get('end_epoch') is not None for r in rows):
        out.append('missing public attempt locks or end times')
    if not all(r.get('audit_passed') for r in rows):
        out.append('missing or failed delivery audit')
    if group['split'] is not None and not group['has_note']:
        out.append('split recorded before publication was confirmed')
    if group['has_note'] and group['split'] is None:
        out.append('missing SPLIT.json')
    return out


def summary(value):
    groups = value['groups']
    peers = [p for g in groups for p in g['peers']]
    counts = Counter(p['arm'] for p in peers)
    issues = [dict(block=g['block'], group=g['group'], reasons=g['reasons']) for g in groups if not g['clean']]
    have = {g['block'] for g in groups}
    issues.extend(dict(block=b['block'], group=f"b{b['block']:02d}-sp", reasons=['group did not start'])
                  for b in value['blocks'] if b['block'] not in have)
    return dict(blocks_started=[b['block'] for b in value['blocks']], clean_groups=sum(g['clean'] for g in groups),
                note_groups=sum(g['has_note'] for g in groups), randomized_peers=len(peers),
                deliver=counts['deliver'], withhold=counts['withhold'], unclean_groups=issues,
                positions=sum(r['started'] for r in value['rows']), graded=sum(bool(r.get('graded')) for r in value['rows']),
                ended_without_score=[r['id'] for r in value['rows'] if r['started'] and not r.get('graded')])

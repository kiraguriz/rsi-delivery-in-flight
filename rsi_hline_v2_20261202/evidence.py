"""Score-free invariants shared by public review and the admission to analysis."""
from collections import Counter
import math
from statistics import median

from . import plan, records


def check_split(cell, group, ready, source, split):
    peers = split['in_flight']
    hold = cell.startswith('hs-')
    if (split['group'] != group or split['cell'] != cell or split['schema'] != ('rsi-hline/2-hold' if hold else 'rsi-hline/2-split')
            or not hold and split['seed_label'] != plan.seed_label(cell, group) or split['ready_epoch'] != ready
            or not math.isfinite(ready) or not split['utc']
            or set(peers) != set(split['starts']) or source in peers or len(peers) > 4
            or not set(peers) <= {f'{group}-a{k}' for k in range(1, 9)}
            or peers != sorted(set(peers), key=plan.number)):
        raise ValueError(f'{group}: invalid split identity, roster or time')
    if hold:
        if split['withhold'] != peers or any(k in split for k in ('order', 'coin', 'seed_label', 'deliver')):
            raise ValueError(f'{group}: invalid HOLD roster')
        return
    draw = plan.draw(cell, group, peers)
    if type(split['coin']) is not bool or any(split[k] != v for k, v in draw.items()):
        raise ValueError(f'{group}: split differs from seeded draw')


def check_barrier(cell, group, rows):
    name = group['group']
    barrier, split = group['barrier'], group['split']
    starts = group['registered_starts']
    if barrier is None:
        # An interrupted publication can already have sealed its draw. Verify the
        # available public evidence and retain the roster for the fault table.
        if not group['finished'] and split is not None and group.get('barrier_start') and not group['late_note']:
            begin = group['barrier_start']
            if (any(split[k] != begin[k] for k in ('source_epoch', 'registered_epoch'))
                    or any(p not in group['starts_before_registration'] or stamp != starts[p]
                           for p, stamp in split['starts'].items())):
                raise ValueError(f'{name}: interrupted split differs from registration')
            return
        if split is not None or group['has_note'] or group['late_note'] or (
                group['finished'] and group['source_position'] is not None):
            raise ValueError(f'{name}: missing barrier')
        return
    reason = barrier['reason']
    source, registered, deadline, released = (barrier[k] for k in
        ('source_epoch', 'registered_epoch', 'deadline', 'released_epoch'))
    before = group['starts_before_registration']
    waited = barrier['waited_seconds']
    if (barrier['schema'] != 'rsi-hline/2-barrier' or barrier['group'] != name or barrier['cell'] != cell
            or barrier['source'] != group['source_position'] or barrier['source'] not in before
            or not all(map(math.isfinite, (source, registered, deadline, released, *starts.values())))
            or not math.isfinite(waited) or waited < 0 or deadline != registered + plan.WAIT_SECONDS
            or barrier['source_to_registered_seconds'] != registered - source
            or reason not in plan.BARRIER_RULE['release'] or (reason == 'timeout') != (waited >= plan.WAIT_SECONDS)
            or before != barrier['started_before_source'] or not set(before) <= starts.keys()
            or not set(barrier['running_at_release']) <= set(before)
            or barrier['free_slots'] != 4-len(barrier['running_at_release'])
            or barrier['unstarted'] != 8-len(before) or not 0 <= barrier['held_starts'] <= barrier['unstarted']):
        raise ValueError(f'{name}: barrier disagrees with registered starts or release')
    if (reason == 'note') != (split is not None) or (reason == 'note') != group['has_note']:
        raise ValueError(f'{name}: split or note disagrees with barrier release')
    if group['late_note'] and reason != 'timeout':
        raise ValueError(f'{name}: late note without timeout')
    if reason == 'note':
        if (split['registered_epoch'] != registered or split['source_epoch'] != source
                or split['ready_epoch'] != released or split['in_flight'] != barrier['running_at_release']
                or any(stamp != starts.get(p) or p not in before for p, stamp in split['starts'].items())):
            raise ValueError(f'{name}: split differs from barrier or registered roster')
    elif any(r.get('received') or r.get('saw_note') or r.get('note_delivered') for r in rows):
        raise ValueError(f'{name}: request carried a note after {reason}')


def barrier_summary(groups):
    barriers = [g['barrier'] for g in groups if g['barrier'] is not None]
    waits = [b['waited_seconds'] for b in barriers]
    opened = sum(g.get('barrier_start') is not None or g['barrier'] is not None for g in groups)
    return dict(groups=opened, unreleased=opened-len(barriers), reasons={r: sum(b['reason'] == r for b in barriers)
                for r in plan.BARRIER_RULE['release']}, seconds=dict(
                min=min(waits), median=median(waits), max=max(waits)) if waits else None)


def peer_rows(cell, group, rows):
    split = group['split']
    if split is None:
        return []
    name, ready = group['group'], group['note_ready_epoch']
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
        if row.get('audit_passed') and received != bool(after and rid in split.get('deliver', ())):
            raise ValueError(f'{rid}: receipt inconsistent with arm and post-note requests')
        peers.append(dict(id=rid, group=name, block=group['block'], arm='deliver' if rid in split.get('deliver', ())
                          else 'withhold', start_epoch=start, end_epoch=end, ready_epoch=ready,
                          remaining_seconds=max(0, end-ready) if end is not None else None,
                          age_at_ready=ready-start, started_after_source=start > split['source_epoch'],
                          met_later_start=end is not None and any(
                              ready <= t < end and later not in group.get('starts_before_registration', split['in_flight'])
                              and later != group['source_position']
                              for later, t in group['registered_starts'].items()),
                          met_deliver_then_start=end is not None and any(
                              ready < (by_id.get(d, {}).get('end_epoch') or 0) <= t < end
                              for d in split.get('deliver', ()) if d != rid
                              for later, t in group['registered_starts'].items()
                              if later not in group.get('starts_before_registration', group['split']['in_flight'])
                              and later != group['source_position']),
                          ending=row.get('actor_status') or next(iter(row.get('marks', [])), None) or row.get('state'),
                          actor_status=row.get('actor_status'), unknown_request='INTERRUPTED_UNKNOWN' in row.get('marks', []), received=received,
                          received_after_seconds=row['receipt_epoch']-ready if received else None,
                          requests_after_ready=row.get('requests_after_note_ready'),
                          # The scheduler learns of an end only after the attempt's verifier sessions are closed,
                          # so an attempt can still be on the roster although its Actor ended before the note.
                          ended_before_ready=end is not None and end <= ready,
                          boundary_within_2s=abs(start-ready) <= 2 or end is not None and abs(end-ready) <= 2))
    return peers


def audit_inputs(root, group):
    # Include absent evidence by omission. A later addition or deletion changes the manifest.
    folder = root / 'groups' / group
    paths = [folder / name for name in ('BARRIER.json', 'SPLIT.json', 'HOLD.json', 'BOARD.jsonl',
                                         'LATE_NOTE.json', 'GROUP.json')]
    paths.extend([root/'SCHEDULE.jsonl', root/'notes'/group/'SOURCE.json', root/'transport'/'MUSE_DISPATCH.jsonl'])
    for n in range(1, 9):
        rid = f'{group}-a{n}'
        pos = root / 'positions' / rid
        paths.extend(pos/name for name in ('START.json', 'PUBLIC_LOCK.json', 'DELIVERY.jsonl',
                                            'DELIVERED.json', 'EARLY_DELIVERED.jsonl', 'INTERRUPTED_UNKNOWN.json'))
        paths.append(root/'position_locks'/rid/'PUBLIC_LOCK.json')
    return records.value_digest({str(p.relative_to(root)): records.digest(p) for p in paths if p.is_file()})


def verify_inputs(review, data):
    for group in review['groups']:
        if 'audit_inputs_sha256' in group and group['audit_inputs_sha256'] != audit_inputs(
                data/group['process'], group['group']):
            raise ValueError(f"{group['group']}: sealed group evidence changed")


def reasons(group, rows):
    out = [group['audit_error']] if group.get('audit_error') else []
    if group.get('admission_refusal'):
        out.append('group admission guard reached')
    if not group['finished']:
        out.append('missing GROUP.json')
    expected = {f"{group['group']}-a{k}" for k in range(1, 9)}
    if {r['id'] for r in rows} != expected or not all(
            r['started'] and r.get('ended') and r.get('end_epoch') is not None for r in rows):
        out.append('missing public attempt locks or end times')
    # Unknown attempts receive the same delivery audit as graded attempts.
    if not all(r.get('audit_passed') for r in rows):
        out.append('missing or failed delivery audit')
    if group['split'] is not None and not group['has_note']:
        out.append('hold recorded before publication was confirmed' if group['group'].endswith('-sh')
                   else 'split recorded before publication was confirmed')
    if group['has_note'] and group['split'] is None:
        out.append('missing HOLD.json' if group['group'].endswith('-sh') else 'missing SPLIT.json')
    return out


def summary(value):
    groups = value['groups']
    peers = [p for g in groups for p in g['peers']]
    counts = Counter(p['arm'] for p in peers)
    ended = [p['id'] for p in peers if p['ended_before_ready']]
    issues = [dict(block=g['block'], group=g['group'], reasons=g['reasons']) for g in groups if not g['clean']]
    have = {g['block'] for g in groups}
    issues.extend(dict(block=b['block'], group=f"b{b['block']:02d}-{plan.SHORT[(b.get('planned') or [plan.SPLIT])[0]]}", reasons=['group did not start'])
                  for b in value['blocks'] if b['block'] not in have)
    return dict(gave_up=sum(r.get('ending') == 'gave_up' for r in value['rows']),
                stop_refusals=sum(r.get('stop_refusals', 0) for r in value['rows']),
                barrier=barrier_summary(groups), blocks_started=[b['block'] for b in value['blocks']],
                clean_groups=sum(g['clean'] for g in groups), ended_before_ready=ended,
                note_groups=sum(g['has_note'] for g in groups), randomized_peers=len(peers),
                unclean_peers=[dict(group=g['group'], id=p['id'], arm=p['arm'], ending=p['ending'],
                                   actor_status=p['actor_status'])
                               for g in groups if not g['clean'] for p in g['peers']],
                deliver=counts['deliver'], withhold=counts['withhold'], unclean_groups=issues,
                positions=sum(r['started'] for r in value['rows']), graded=sum(bool(r.get('graded')) for r in value['rows']),
                ended_without_score=[r['id'] for r in value['rows'] if r['started'] and not r.get('graded')])

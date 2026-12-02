"""Lock public timing and delivery evidence for every started attempt across all legs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from . import accounting, bind, evidence, plan
from .drive import cell_limit_stop
from rsiagent_return_v3.records import sha
from rsi_ours_v1_20261109.delivery import audit
from types import SimpleNamespace

c = bind()
from rsi_ladder_v1_pilot_review_20261110 import review as pilot
from rsi_ladder_v2_20261110 import review as ladder

shorts = '|'.join(plan.SHORT.values())
pilot.POSITION = ladder.POSITION = re.compile(rf'^b(?P<block>\d\d)-(?P<part>{shorts})-(?P<kind>a)(?P<n>\d+)$')
base_collect = ladder.collect
NAME, summary = ladder.NAME, evidence.summary


# Every transport log of a leg, counted by block and group (added 2026-11-19 after the external review; the version 3
# review counted three of them, this one had only the known reply cuts).
TRANSPORT = ('LUNA_RESENDS.jsonl', 'LUNA_UNSENT_RETRIES.jsonl', 'LUNA_INCOMPLETE_RESENDS.jsonl',
             'LUNA_WITHOUT_TOOL_CALL.jsonl', 'HAIKU_ERROR_RESENDS.jsonl', 'CAP_TRUNCATIONS.jsonl',
             'PRESSURE_STALE_WAITS.jsonl')
WHERE = re.compile(r'^(?:writer-)?b(?P<block>\d+)-(?P<part>[a-z]+)')


def optional(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def transport_counts(folder):
    """{log: {count, by: [{block, part, count}]}}; a line with no block or group is counted under block None."""
    out = {}
    for name in TRANSPORT:
        where = {}
        for e in pilot.lines(Path(folder) / name):
            m = WHERE.match(str(e.get('position') or e.get('lane') or ''))
            key = (int(m['block']), m['part']) if m else (None, None)
            where[key] = where.get(key, 0) + 1
        out[name] = dict(count=sum(where.values()), by=[dict(block=b, part=p, count=n) for (b, p), n in
                                                        sorted(where.items(), key=lambda x: (x[0][0] is None, x[0]))])
    return out


def delivery_row(folder, ready):
    public = optional(folder / 'PUBLIC_LOCK.json')
    receipt = optional(folder / 'DELIVERED.json')
    entries = pilot.lines(folder / 'DELIVERY.jsonl')
    return dict(received=(folder / 'DELIVERED.json').is_file(), receipt_epoch=receipt.get('epoch'),
                saw_note=any(e['visible_note_hashes'] or e['first_injection'] for e in entries),
                end_epoch=public.get('ended_epoch'),
                requests_after_note_ready=None if ready is None else sum(r['epoch'] >= ready for r in entries),
                delivery_request=receipt.get('request_ordinal'), delivery_seconds=receipt.get('elapsed_seconds'))


def ending(status):
    return {'done': 'submitted', 'stopped': 'gave_up', 'safety_ceiling': 'limit'}.get(status, 'other')


def check_board(folder, name, ready, split, note_hash, *, finished):
    log = pilot.lines(folder / 'BOARD.jsonl')
    notes = [e for e in log if e['kind'] == 'note_ready']
    hold = name.endswith('-sh')
    draws = [e for e in log if e['kind'] in ('hold', 'split')]
    if any(e['kind'] != ('hold' if hold else 'split') for e in draws):
        raise ValueError('Unexpected board assignment')
    fields = ('group', 'ready_epoch', 'withhold') if hold else (
        'group', 'ready_epoch', 'deliver', 'withhold', 'coin', 'order')
    if (len(notes) != int(ready is not None) or notes and
            (notes[0]['ready_epoch'] != ready or finished and notes[0]['sha256'] != note_hash)):
        raise ValueError(f'{name}: board note and group record differ')
    if split is not None and (finished or draws) and (
            len(draws) != 1 or any(draws[0].get(k) != split[k]
                                   for k in fields)):
        raise ValueError(f'{name}: board split and SPLIT.json differ')
    return notes[0] if notes else None


def check_delivery(root, name, row, ready, note, split):
    """Replay the runtime audit using public note metadata and verify its sealed input digests."""
    rid = row['id']
    pos = root / 'positions' / rid
    seal = optional(root / 'position_locks' / rid / 'PUBLIC_LOCK.json')
    hold = name.endswith('-sh')
    if hold and (row.get('received') or row.get('saw_note') or row.get('note_delivered')):
        raise ValueError(f'{rid}: screen request carried a note')
    if not seal or (ready is not None and split is None):
        return False
    visible = note if not hold and split and rid not in split['withhold'] else None
    facts = audit(pos, row, SimpleNamespace(get=lambda: visible, items=[]), SimpleNamespace(early=False))
    receipt = optional(pos / 'DELIVERED.json')
    if receipt:
        sent = next(e for e in pilot.lines(pos / 'DELIVERY.jsonl') if e['first_injection'])
        if (receipt['epoch'] != sent['epoch'] or receipt['request_ordinal'] != sent['ordinal']
                or receipt['note_sha256'] != visible['sha256'] or receipt['note_ready_epoch'] != ready):
            raise ValueError(f'{rid}: receipt differs from delivery log')
    if (seal['position'] != rid or seal['group'] != name or seal['mode'] != (plan.HOLD if hold else plan.SPLIT)
            or seal['public_lock_sha256'] != sha(pos / 'PUBLIC_LOCK.json')
            or seal['delivery_sha256'] != sha(pos / 'DELIVERY.jsonl')
            or any(seal[k] != v for k, v in facts.items())
            or optional(pos / 'PUBLIC_LOCK.json')['note_delivered'] != facts['note_delivered']):
        raise ValueError(f'{rid}: public lock and delivery audit differ')
    return True


def barrier_records(cell, folder, group, record, events, attempts):
    name = group['group']
    events = [e for e in events if e.get('group') == name]
    begins = [e for e in events if e['kind'] == 'barrier_start']
    ends = [e for e in events if e['kind'] == 'barrier_end']
    starts = [e for e in events if e['kind'] == 'position_start']
    registered = {e['position']: e['epoch'] for e in starts}
    path = folder / 'BARRIER.json'
    barrier = optional(path) if path.exists() else None
    late = (folder / 'LATE_NOTE.json').is_file()
    group.update(barrier=barrier, barrier_start=begins[0] if begins else None,
                 late_note=late, registered_starts=registered)
    if (len(starts) != len(registered) or len(begins) > 1 or len(ends) > 1
            or ends and barrier is None or record and len(ends) != int(barrier is not None)
            or record and (record['starts'] != registered or record['barrier'] != barrier)):
        raise ValueError(f'{name}: barrier or start events disagree with group record')
    if begins:
        b = begins[0]
        group['starts_before_registration'] = sorted(
            (e['position'] for e in events[:events.index(b)] if e['kind'] == 'position_start'), key=plan.number)
        if not record and group['source_position'] is None:
            group['source_position'] = b['source']
        if (group['source_position'] != b['source'] or b['epoch'] != b['registered_epoch']
                or b['deadline'] != b['registered_epoch'] + plan.WAIT_SECONDS
                or record and record['source']['epoch'] != b['source_epoch']):
            raise ValueError(f'{name}: barrier_start differs from source')
        # Check sequence too, including equal timestamps at the boundary.
        segment = events[events.index(b)+1:events.index(ends[0]) if ends else len(events)]
        if any(e['kind'] == 'position_start' for e in segment):
            raise ValueError(f'{name}: position_start inside barrier')
    if barrier is not None:
        if (not begins or any(barrier[k] != begins[0][k] for k in
                               ('source', 'source_epoch', 'registered_epoch', 'deadline'))
                or ends and (events.index(ends[0]) <= events.index(begins[0])
                             or ends[0]['epoch'] != barrier['released_epoch'] or ends[0]['reason'] != barrier['reason']
                             or ends[0]['waited_seconds'] != barrier['waited_seconds'])):
            raise ValueError(f'{name}: barrier release differs from schedule')
    if late:
        item = optional(folder / 'LATE_NOTE.json')
        outcome = record.get('writer') or {}
        if (not barrier or item['source'] != barrier['source'] or item['deadline'] != barrier['deadline']
                or barrier['reason'] != 'timeout' or record and
                (outcome.get('state') != 'no_note_late' or outcome.get('sha256') != item['sha256'])):
            raise ValueError(f'{name}: late writer record differs')
    elif (record.get('writer') or {}).get('state') == 'no_note_late':
        raise ValueError(f'{name}: missing late note record')
    evidence.check_barrier(cell, group, attempts)


def infrastructure_faults(root, terminal, docker_events):
    """Use external fault evidence. An absent lock or a single unresolved API call has no causal label."""
    details = ' '.join(str(e.get('stderr', '')) for e in docker_events).lower()
    failure = (terminal.get('failure') or {})
    faults = []
    if 'cannot connect to the docker daemon' in details or 'daemon is not running' in details:
        faults.append('docker_daemon')
    if any('no space left on device' in str(e.get('stderr', '')).lower()
           and str(root).lower() + '/' in str(e.get('stderr', '')).lower() for e in docker_events):
        # Only Docker failing to write into this leg's own directory on the host volume (snapshot export).
        faults.append('host_disk')
    if failure.get('type') in ('OperationalError', 'DatabaseError') and 'database' in failure.get('detail', '').lower():
        faults.append('ledger')
    trace = root / 'FAILURE_TRACE.txt'
    if failure.get('type') in ('AssertionError', 'TypeError', 'NameError', 'AttributeError', 'KeyError') and trace.exists():
        frames = [line for line in trace.read_text().splitlines() if line.startswith('  File ')]
        if frames and str(c.HERE)+'/' in frames[-1]:
            faults.append('driver')
    return faults


def fault_group(event):
    match = accounting.LANE.fullmatch(event.get('position') or event.get('lane') or '')
    return (match[1] or match[2]) if match else None


def cut_counts(lines):
    return dict(log_lines=len(lines), replies=len({e['request_id'] for e in lines
                if e['kind']=='cap_truncation' and e.get('request_id')}))


def memory_evidence(root, rows, *, per_position=False):
    """Join counters to leases. Attribute a hard OOM stop using the monitor's first hard sample."""
    owners = {}
    for row in rows:
        name = row['id']
        for event in pilot.lines(root / 'positions' / name / 'CONTAINERS.jsonl'):
            if event['kind'] == 'lease' and event.get('role') in ('target', 'actor', 'verifier'):
                owners[event['name']] = name
    faults = {}
    hard_sample_seen = False
    hard_stop_groups = None
    log = root / 'PRESSURE_EVENTS.jsonl'
    if owners and log.is_file():
        with log.open() as stream:
            for line in stream:
                event = json.loads(line)
                frame = event['frame']
                guests = (frame.get('guest') or {}).get('containers', [])
                state = event.get('state') or {}
                if state.get('mode') == 'hard' and not hard_sample_seen:
                    hard_sample_seen = True  # The monitor keeps its first hard reason in later samples.
                    reasons = set(state['reason'].split(','))
                    if 'new_container_OOM' in reasons and reasons <= {'new_container_OOM', 'new_guest_OOM'}:
                        killed = set((frame.get('task_cgroup_oom') or {}).get('container_ids', []))
                        by_id = {g.get('id'): owners.get(g.get('name')) for g in guests}
                        if killed and killed <= by_id.keys():
                            # An empty list identifies a stop outside these positions.
                            # None leaves the owner undetermined when the sample is incomplete.
                            hard_stop_groups = sorted({by_id[cid].rsplit('-a', 1)[0]
                                                       for cid in killed if by_id[cid]})
                for guest in guests:
                    position = owners.get(guest.get('name'))
                    if not position:
                        continue
                    key = position if per_position else position.rsplit('-a', 1)[0]
                    counters = guest.get('memory.events', {})
                    if counters.get('oom_kill', 0):
                        faults.setdefault(key, set()).add('task container OOM')
                    elif counters.get('max', 0) or counters.get('oom', 0):
                        faults.setdefault(key, set()).add('task container reached memory limit')
    return faults, hard_stop_groups


def memory_faults(root, rows):
    return memory_evidence(root, rows)[0]


def position_faults(root, rows):
    faults = set()
    for row in rows:
        for mark in [*row.get('marks', []), 'PUBLIC_LOCK']:
            if mark in ('INTERRUPTED_DOCKER', 'INTERRUPTED_KNOWN', 'PUBLIC_LOCK'):
                evidence = optional(root / 'positions' / row['id'] / (mark + '.json'))
                detail = json.dumps(evidence.get('outcome', {}) if mark=='PUBLIC_LOCK' else evidence,
                                    ensure_ascii=False).lower()
                if any(s in detail for s in ('out of memory', 'oomkill', 'exit code 137', 'oom_kill', 'container killed')):
                    faults.add('task container OOM')
                elif 'download failed' in detail:
                    faults.add('external download failed')
                elif mark == 'INTERRUPTED_DOCKER':
                    faults.add('docker interruption: ' + str(evidence.get('detail', 'unclassified')))
    return sorted(faults)


def collect(roots=None, *, ledgers=None):
    roots = ladder.legs(roots)
    value = base_collect(roots)
    for block in value['blocks']:
        planned = c.order(block['block'])
        block['planned'] = list(planned)
        for key in ('clean', 'groups'):
            if key in block:
                block[key] = {k: v for k, v in block[key].items() if k in planned}
    for root in map(Path, roots.values()):
        process = next(p for p in value['processes'] if p['process'] == root.name)
        process['lock_sha256'] = optional(root / 'WORK_START.json').get('lock_sha256')
        transport = root / 'transport'
        process['known_reply_cuts'] = [
            dict(provider='luna', request_id=e['request_id'], kind=e['kind'], attempt=e['attempt'], resent=e['resent'])
            for e in pilot.lines(transport / 'LUNA_INCOMPLETE_RESENDS.jsonl') if e['kind'] == 'luna_reply_cut_short']
        cuts = {e['request_id']: e for e in pilot.lines(transport / 'CAP_TRUNCATIONS.jsonl')
                if e['kind'] == 'cap_truncation'}
        process['known_reply_cuts'] += [dict(provider='haiku', request_id=rid, kind=e['kind'], attempt=e['attempt'])
                                        for rid, e in cuts.items()]
        cap_lines = pilot.lines(transport / 'CAP_TRUNCATIONS.jsonl')
        process['checker_cuts'] = cut_counts(cap_lines)
        proxy_refusals = pilot.lines(transport / 'CPA_REFUSALS.jsonl')
        process['proxy_refusals'] = proxy_refusals
        process['reverse_check'] = optional(root / 'REVERSE_CHECK.json')
        terminal = optional(root / 'TERMINAL.json')
        process['failure_type'] = (terminal.get('failure') or {}).get('type')
        process['secured'] = (bool(terminal) and not terminal.get('cleanup_errors') and
                              optional(root / 'CLEANUP.json').get('passed') is True)
        process['stop_reason'] = cell_limit_stop(terminal)
        process['infrastructure_faults'] = infrastructure_faults(root, terminal,
                                                                 pilot.lines(root / 'DOCKER_EVENTS.jsonl'))
        process['abandoned_reason'] = optional(root / 'ABANDONED.json').get('reason')
        process['preflight_fault'] = optional(root / 'PREFLIGHT_FAULT.json')
        pressure = optional(root / 'PRESSURE.json')
        process['pressure'] = pressure.get('reason') if pressure.get('mode') == 'hard' else None
        process['transport'] = transport_counts(transport)
        refusals = Counter(e['position'] for e in pilot.lines(transport / 'STOP_REFUSALS.jsonl')
                          if e['kind'] == 'stop_refused')
        schedule = pilot.lines(root / 'SCHEDULE.jsonl')
        starts = [e for e in schedule if e['kind'] == 'group_start']
        for block in (b for b in value['blocks'] if b['process'] == root.name):
            folder = root / 'blocks' / f"b{block['block']:02d}"
            block['groups_started_order'] = [e['mode'] for e in starts if e['block'] == block['block']]
            if block['finished']:
                record = optional(folder / 'BLOCK.json')
                block['attempt_states'] = {m: part.get('attempts', {}) for m, part in record['parts'].items()}
            else:
                block['order'] = optional(folder / 'START.json').get('order')
                record, _ = c.partial(root, block['block'])
                block['attempt_states'] = {m: p['attempts'] for m, p in record['parts'].items()}
        groups = {g['group']: g for g in value['groups'] if g['process'] == root.name}
        rows = [r for r in value['rows'] if r['process'] == root.name]
        pressure_faults, process['pressure_groups'] = memory_evidence(root, rows, per_position=True)
        for row in rows:
            row['position_faults'] = sorted(set(position_faults(root, [row])) |
                                            pressure_faults.get(row['id'], set()))
        # Include groups interrupted before GROUP.json. Only board metadata and
        # the writer's public source manifest are needed to recover their readiness.
        scheduled = {e['group']: e for e in starts}
        names = set(groups) | set(scheduled) | {r['id'].rsplit('-', 1)[0] for r in rows}
        for name in sorted(names):
            folder = root / 'groups' / name
            record = optional(folder / 'GROUP.json')
            attempts = [r for r in rows if r['id'].rsplit('-', 1)[0] == name]
            first = record.get('first_start_epoch')
            ready = (record.get('note') or {}).get('ready_epoch')
            if name not in groups:
                start = scheduled.get(name, {})
                first = min((r['start_epoch'] for r in attempts if r['started']), default=None)
                ready = next((e['ready_epoch'] for e in pilot.lines(folder / 'BOARD.jsonl')
                              if e['kind'] == 'note_ready'), None)
                source = optional(root / 'notes' / name / 'SOURCE.json').get('source')
                block, short = name.split('-')
                group = dict(group=name, process=root.name, mode=start.get('mode') or
                             next(m for m, s in plan.SHORT.items() if s == short),
                             block=int(block[1:]), source_position=source, practice_seconds=None,
                             note_ready_seconds=ready-first if ready is not None and first is not None else None)
                groups[name] = group
                value['groups'].append(group)
            groups[name].update(first_start_epoch=first, note_ready_epoch=ready, finished=bool(record))
            for row in attempts:
                actor_end = (record.get('actor_ends') or {}).get(row['id'], {})
                if row.get('actor_status') is None and actor_end.get('status') is not None:
                    row['actor_status'] = actor_end['status']
                mode = plan.MODE[row['part']]
                row.update(mode=mode, stop_tool=False, stop_refusals=refusals[row['id']],
                           ending=ending(row.get('actor_status')))
                row.update(delivery_row(root / 'positions' / row['id'], ready))
            group = groups[name]
            hold = name.endswith('-sh')
            if (folder / ('SPLIT.json' if hold else 'HOLD.json')).exists():
                raise ValueError('Unexpected assignment record')
            path = folder / ('HOLD.json' if hold else 'SPLIT.json')
            split = optional(path) if path.is_file() else None
            group.update(split=split, has_note=ready is not None)
            if any(r['stop_refusals'] or r['ending'] == 'gave_up' for r in attempts):
                raise ValueError(f'{name}: stop observed in a free group')
            barrier_records(c.CELL_ID, folder, group, record, schedule, attempts)
            group['peers'] = evidence.peer_rows(c.CELL_ID, group, attempts)
            group['in_flight_count'] = len(group['peers'])
            group['timing_boundaries'] = [p['id'] for p in group['peers'] if p['boundary_within_2s']]
            if split is not None:
                # A completed group independently records all scheduler starts and callback ends.
                for rid, stamp in record.get('starts', {}).items():
                    end = record['actor_ends'][rid]['epoch']
                    if rid in split['starts'] and split['starts'][rid] != stamp:
                        raise ValueError(f'{rid}: registered start differs from split')
                    if stamp < ready - 2 and end > ready + 2 and rid not in split['in_flight']:
                        raise ValueError(f'{rid}: in-flight peer missing from split')
            note_hash = (record.get('note') or {}).get('sha256') if record else None
            note = check_board(folder, name, ready, split, note_hash, finished=bool(record))
            for row in attempts:
                row['audit_passed'] = check_delivery(root, name, row, ready, note, split)
            note_dir = root / 'notes' / name
            writer = note_dir / 'writer'
            group['writer_replies'] = sum(1 for _ in writer.glob('*/RESULT.json'))
            no_note = optional(note_dir / 'NO_NOTE.json')
            # A retry may have prepared its public input just as the deadline expired.
            completed_late = no_note.get('replies') if no_note.get('reason') == 'late' else None
            group['empty_retries'] = sum(1 for path in writer.glob('*/NOTE_REJECTED.json')
                                         if optional(path).get('reason') == 'empty note'
                                         and (completed_late is None or int(path.parent.name) < completed_late)
                                         and (writer / str(int(path.parent.name)+1) / 'PUBLIC_INPUT.json').exists())
            group['no_note_reason'] = None if ready is not None else (
                '写手超时' if (group['barrier'] or {}).get('reason') == 'timeout' else
                no_note.get('reason') or (record.get('writer') or {}).get('state')
                or ('no source' if group.get('finished') else 'unfinished'))
            group['writer_rejections'] = [optional(p) for p in sorted(writer.glob('*/NOTE_REJECTED.json'))]
            group['faults'] = [e for e in proxy_refusals if fault_group(e) == name]
            group['checker_cuts'] = cut_counts([e for e in cap_lines if fault_group(e) == name])
            group['task_faults'] = sorted({fault for row in attempts for fault in row['position_faults']})
            group['hold'] = split if hold else None
            group['reasons'] = evidence.reasons(group, attempts)
            group['clean'] = not group['reasons']
    for block in value['blocks']:
        block.pop('pairs', None)
        clean = next((g['clean'] for g in value['groups'] if g['block'] == block['block']
                      and g['process'] == block['process']), False)
        block.update(clean={c.order(block['block'])[0]: clean}, whole=block['finished'] and clean)
    group_index = {(g['process'], g['group']): g for g in value['groups']}
    accounts = accounting.ledger([p['process'] for p in value['processes']], group_index, ledgers)
    for process in value['processes']:
        process['cost_by_provider'] = {p: accounts.providers[process['process'], p] for p in ('luna','haiku')}
    for key, group in group_index.items():
        group.update(haiku_usd=accounts.haiku[key]['usd'], total_usd=accounts.groups[key]['usd'])
    return value


# Reuse the ladder's single-write lock, including its ended-leg and reviewer checks.
ladder.collect, ladder.summary = collect, summary
ladder.FILES += (', delivery inputs and receipt, BOARD, SOURCE, known reply cut logs, transport log counts and the '
                 'WORK_START lock digest, SPLIT, BARRIER, LATE_NOTE, writer reply markers, attempt audit seals, stop refusal counts and provider ledgers')
def lock(comment, out, roots=None):
    import time
    from .records import once
    path = Path(out) / NAME
    if path.exists():
        raise FileExistsError(path)
    public = collect(roots)
    if not comment.strip() or not public['processes'] or not all(
            p['terminal'] or p['abandoned'] for p in public['processes']):
        raise RuntimeError('Public review requires ended legs and a reviewer comment')
    public.update(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), scores_read=False,
                  reviewer_comment=comment, summary=summary(public), files_opened=ladder.FILES)
    once(path, public)
    return public

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--comment', default='')
    args = parser.parse_args()
    if args.lock and args.out:
        value = lock(args.comment, args.out)
    elif args.show:
        value = collect()
        value['summary'] = summary(value)
    else:
        parser.error('Use --show or --lock --out DIR --comment TEXT')
    print(json.dumps(value, ensure_ascii=False, indent=1))

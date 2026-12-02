"""Lock public timing and delivery evidence for every started attempt across all legs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from . import accounting, bind, plan

c = bind()
from rsi_ladder_v1_pilot_review_20261110 import review as pilot
from rsi_ladder_v2_20261110 import review as ladder

shorts = '|'.join(plan.SHORT.values())
pilot.POSITION = ladder.POSITION = re.compile(rf'^b(?P<block>\d\d)-(?P<part>{shorts})-(?P<kind>a)(?P<n>\d+)$')
base_collect = ladder.collect
NAME, summary = ladder.NAME, ladder.summary


# Every transport log of a leg, counted by block and group (added 2026-11-19 after the external review; the version 3
# review counted three of them, this one had only the known reply cuts).
TRANSPORT = ('LUNA_RESENDS.jsonl', 'LUNA_UNSENT_RETRIES.jsonl', 'LUNA_INCOMPLETE_RESENDS.jsonl',
             'LUNA_WITHOUT_TOOL_CALL.jsonl', f"{c.CHECKER['provider'].upper()}_ERROR_RESENDS.jsonl", 'CAP_TRUNCATIONS.jsonl',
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


def delivery_row(folder, row, ready, group_end):
    public = optional(folder / 'PUBLIC_LOCK.json')
    delivered = optional(folder / 'DELIVERED.json')
    entries = pilot.lines(folder / 'DELIVERY.jsonl')
    start = row.get('start_epoch')
    end = public.get('ended_epoch', group_end)
    if end is None and start is not None and row.get('active_seconds') is not None:
        end = start + row['active_seconds']
    after = None if ready is None else sum(r['epoch'] >= ready for r in entries)
    running = None
    if ready is not None and start is not None:
        if start > ready:
            running = False
        elif end is not None:
            running = start <= ready < end
        elif after:
            running = True
    return dict(end_epoch=end, running_at_note_ready=running, requests_after_note_ready=after,
                note_delivered=True if delivered else row.get('note_delivered'),
                delivery_request=delivered.get('request_ordinal'), delivery_seconds=delivered.get('elapsed_seconds'))


def ending(status):
    return {'done': 'submitted', 'stopped': 'gave_up', 'safety_ceiling': 'limit'}.get(status, 'other')


def declarations(data, row):
    pos = Path(data) / row['process'] / 'positions' / row['id']
    path = pos / 'transport/luna/EVENTS.jsonl'
    if not path.exists():
        return None, None
    submitted = 0
    with path.open() as stream:
        for line in stream:
            event = json.loads(line)
            if (event['kind'], event.get('role'), event.get('function')) == ('framework_action', 'target', 'done'):
                submitted += 1
    approved = 0
    # A checks marker identifies a declaration turn. Read only the public verdict field
    # written first by ArtifactSink.save_verify2; the rest includes a transcript.
    for checks in (pos / 'actor').glob('iter_*/checks.json'):
        verdict = checks.with_name('verify2.json')
        if verdict.is_file():
            with verdict.open('rb', buffering=0) as stream:
                first = stream.readline(8) + stream.readline(96)
            match = re.fullmatch(rb'\s*\{\s*"verdict":\s*"([^"]+)",\s*', first)
            if not match:
                raise ValueError(f'Unrecognized public verdict header: {verdict}')
            approved += match[1] == b'pass'
    if approved > submitted:
        raise ValueError(f'{path}: more checker passes than declarations')
    return submitted, approved


def collect(roots=None, *, ledgers=None):
    roots = ladder.legs(roots)
    value = base_collect(roots)
    value['checker'] = c.CHECKER
    for block in value['blocks']:
        planned = c.order(block['block'])
        block['planned'] = list(planned)
        for key in ('clean', 'groups'):
            if key in block:
                block[key] = {k: v for k, v in block[key].items() if k in planned}
    for root in map(Path, roots.values()):
        process = next(p for p in value['processes'] if p['process'] == root.name)
        leg = optional(root / 'LEG.json')
        if leg and leg.get('checker') != c.CHECKER:
            raise ValueError(f'{root.name}: checker differs from the leg record')
        process['checker'] = leg.get('checker')
        process['lock_sha256'] = optional(root / 'WORK_START.json').get('lock_sha256')
        transport = root / 'transport'
        process['known_reply_cuts'] = [
            dict(provider='luna', request_id=e['request_id'], kind=e['kind'], attempt=e['attempt'], resent=e['resent'])
            for e in pilot.lines(transport / 'LUNA_INCOMPLETE_RESENDS.jsonl') if e['kind'] == 'luna_reply_cut_short']
        cap_events = pilot.lines(transport / 'CAP_TRUNCATIONS.jsonl')
        # A repeated cut and a successful recovery each confirm one additional request.
        process['checker_cut_resends'] = sum(
            e['kind'] == 'cap_truncation_resampled' or (e['kind'] == 'cap_truncation' and e['attempt'] > 1)
            for e in cap_events)
        process['known_reply_cuts'] += [
            dict(provider=c.CHECKER['provider'], request_id=e['request_id'], kind=e['kind'], attempt=e['attempt'])
            for e in cap_events if e['kind'] == 'cap_truncation']
        process['transport'] = transport_counts(transport)
        refusals = Counter(e['position'] for e in pilot.lines(transport / 'STOP_REFUSALS.jsonl')
                          if e['kind'] == 'stop_refused')
        starts = [e for e in pilot.lines(root / 'SCHEDULE.jsonl') if e['kind'] == 'group_start']
        for block in (b for b in value['blocks'] if b['process'] == root.name):
            folder = root / 'blocks' / f"b{block['block']:02d}"
            block['groups_started_order'] = [e['mode'] for e in starts if e['block'] == block['block']]
            if block['finished']:
                record = optional(folder / 'BLOCK.json')
                block['attempt_states'] = {m: part.get('attempts', {}) for m, part in record['parts'].items()}
            else:
                block['order'] = optional(folder / 'START.json').get('order')
                record, finished_groups = c.partial(root, block['block'])
                parts = record['parts']
                block.update(pairs=c.pairs_of(record, finished_groups),
                             clean={m: c.clean(m, parts.get(m), finished_groups.get(m)) for m in c.order(block['block'])},
                             attempt_states={m: p['attempts'] for m, p in parts.items()})
        groups = {g['group']: g for g in value['groups'] if g['process'] == root.name}
        rows = [r for r in value['rows'] if r['process'] == root.name]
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
                end = actor_end.get('epoch')
                if row.get('actor_status') is None and actor_end.get('status') is not None:
                    row['actor_status'] = actor_end['status']
                mode = plan.MODE[row['part']]
                row.update(mode=mode, stop_tool=mode not in plan.FREE, stop_refusals=refusals[row['id']],
                           ending=ending(row.get('actor_status')))
                if not row['stop_tool'] and (row['stop_refusals'] or row['ending'] == 'gave_up'):
                    raise ValueError('Free arm recorded a stop: ' + row['id'])
                row.update(delivery_row(root / 'positions' / row['id'], row, ready, end))
            started = [r for r in attempts if r['started']]
            for row in started:
                row['submitted'], row['approved'] = declarations(root.parent, row)
            for field in ('submitted', 'approved'):
                counts = [r[field] for r in started]
                groups[name][field] = None if None in counts else sum(counts)
            groups[name]['peers_at_ready'] = [
                dict(id=r['id'], ending=r['ending'], received=r['note_delivered'],
                     seconds_after_ready=None if r['end_epoch'] is None else r['end_epoch'] - ready)
                for r in attempts if r['id'] != groups[name].get('source_position') and r['running_at_note_ready']]
    group_index = {(g['process'], g['group']): g for g in value['groups']}
    accounts = accounting.ledger([p['process'] for p in value['processes']], group_index, ledgers)
    value['ledger'] = accounting.report(accounts)
    for key, group in group_index.items():
        group.update(checker=c.CHECKER, checker_usd=accounts.checker[key]['usd'], total_usd=accounts.groups[key]['usd'])
    return value


# Reuse the ladder's single-write lock, including its ended-leg and reviewer checks.
ladder.collect = collect
ladder.FILES += (', delivery inputs and receipt, BOARD, SOURCE, known reply cut logs, transport log counts and the '
                 'WORK_START lock digest, stop refusal counts, framework done events, verify2 verdict headers '
                 'and provider ledgers')
lock = ladder.lock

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

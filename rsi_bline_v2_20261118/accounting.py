"""Read only the two ledgers' calls and release audits for the named formal legs."""
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import tomllib

from . import budget, plan

SHORTS = '|'.join(plan.SHORT.values())
LANE = re.compile(rf'(?:writer-(b\d{{2}}-(?:{SHORTS}))|(b\d{{2}}-(?:{SHORTS}))-a[1-8])(?:-r\d+)?')
LUNA_RESENDS = ('upstream_error_before_output', 'broke', 'cut_at_deadline')
HAIKU_STATUSES = (500, 502, 503, 529)
PROFILE = Path(__file__).resolve().parent.parent / 'opus_live_round_v1_20261109'


def zero():
    return dict(requests=0, count_requests=0, tokens=0, tokens_upper=0, booked_tokens=0,
                usd=0., unknown=0, resent=0)


def add(total, cost):
    for key in total:
        total[key] += cost[key]


def charge(row, provider, luna_cap, haiku_context, counted=None):
    receipt = json.loads(row['receipt'] or '{}')
    audit = json.loads(row['audit_json'] or '{}')
    status = receipt.get('http_status')
    kind = audit.get('kind')
    count = row['operation'].endswith('count_tokens')
    authorized = (provider == 'luna' and kind in LUNA_RESENDS or
                  provider == 'haiku' and kind == 'haiku_error_status' and audit.get('status') in HAIKU_STATUSES
                  and status in (None, audit['status']))
    known = row['state'] in ('known', 'rejected')
    resent = not known and authorized and audit.get('resent') is True
    reserved = row['reserved_tokens']
    tokens = upper = row['actual_tokens'] if known else reserved
    if not known and provider == 'luna' and status == 504 and not receipt.get('stream_events'):
        kind = 'gateway_504_no_stream'
    elif not known and kind == 'haiku_error_status':
        kind = f"haiku_error_{audit.get('status')}"
    if resent and not count:
        if provider == 'luna':
            tokens = int(receipt['input_bound'])
            upper = tokens + luna_cap
        else:
            # The Haiku client reserves context_window + the outgoing body's max_tokens and records no per-body input
            # on an HTTP error. Its generate() counts the same body's input just before (/messages/count_tokens, same
            # lane); that count is the input here. Only without one does the context window stand in (until
            # 2026-11-19 it always did, which put a million tokens on a group for one resent 503).
            output = reserved - haiku_context
            if output < 0:
                raise ValueError('Haiku reservation below the configured context window')
            tokens = int(receipt.get('input_bound', haiku_context if counted is None else counted))
            upper = tokens + output
    booked = row['actual_tokens'] if row['actual_tokens'] is not None else reserved
    cost = dict(requests=1, count_requests=int(count), tokens=tokens, tokens_upper=upper, booked_tokens=booked,
                usd=row['estimated_usd'] if known else row['reserved_usd'], unknown=int(not known and not resent),
                resent=int(resent))
    if cost['usd'] is None or tokens is None:
        raise ValueError(f"Missing settled usage for {provider} {row['id']}")
    return receipt.get('lane'), cost, kind or (None if known else 'unknown')


@dataclass
class Accounts:
    groups: dict = field(default_factory=lambda: defaultdict(zero))
    before_note: dict = field(default_factory=lambda: defaultdict(zero))
    providers: dict = field(default_factory=lambda: defaultdict(zero))
    unassigned: list = field(default_factory=list)
    uncertain_groups: set = field(default_factory=set)
    events: list = field(default_factory=list)


def ledger(processes, groups, ledgers=None):
    """groups maps (process, group id) to public timing records, including unfinished groups."""
    caps = tomllib.loads((PROFILE / 'luna-cpa.toml').read_text())['request']['output_cap']
    context = tomllib.loads((PROFILE / 'haiku-5-5.toml').read_text())['context_window']
    accounts = Accounts()
    marks = ','.join('?' for _ in processes)
    for provider, path in (ledgers or budget.LEDGERS).items():
        for run in processes:
            accounts.providers[run, provider] = zero()
        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            query = (f'SELECT c.*, a.audit_json FROM calls c LEFT JOIN capacity_releases a ON a.request_id=c.id '
                     f'WHERE c.run_id IN ({marks}) ORDER BY c.created, c.id')
            counted = {}           # (run, lane) -> the input of the last known Haiku count_tokens on that lane
            for row in db.execute(query, tuple(processes)):
                run = row['run_id']
                receipt = json.loads(row['receipt'] or '{}')
                route = run, receipt.get('lane')
                lane, cost, kind = charge(row, provider, caps, context, counted.get(route))
                if (provider == 'haiku' and row['operation'].endswith('count_tokens') and row['state'] == 'known'
                        and type(receipt.get('counted_input_tokens')) is int):
                    counted[route] = receipt['counted_input_tokens']
                match = LANE.fullmatch(lane or '')
                name = (match[1] or match[2]) if match else None
                add(accounts.providers[run, provider], cost)
                ref = dict(process=run, provider=provider, request_id=row['id'], lane=lane, group=name,
                           created=row['created'])
                if kind:
                    accounts.events.append(dict(ref, kind=kind, resent=bool(cost['resent']),
                                                unknown=bool(cost['unknown'])))
                if not name:
                    accounts.unassigned.append(dict(ref, cost=cost))
                    # A crash can leave a reservation without route metadata. Where its timestamp
                    # overlaps measured practice, we cannot certify that group's cost.
                    for key, g in groups.items():
                        first, seconds = g.get('first_start_epoch'), g.get('practice_seconds')
                        if key[0] == run and first is not None and seconds is not None:
                            if first <= row['created'] <= first + seconds:
                                accounts.uncertain_groups.add(key)
                    continue
                key = (run, name)
                add(accounts.groups[key], cost)
                ready = groups.get(key, {}).get('note_ready_epoch')
                if ready is not None and row['created'] < ready:
                    add(accounts.before_note[key], cost)
    return accounts


def report(accounts):
    return dict(by_process_provider={run: {p: accounts.providers[run, p] for p in ('luna', 'haiku')}
                                     for run in sorted({k[0] for k in accounts.providers})},
                events=accounts.events, event_counts=dict(Counter(e['kind'] for e in accounts.events)),
                unassigned=accounts.unassigned)

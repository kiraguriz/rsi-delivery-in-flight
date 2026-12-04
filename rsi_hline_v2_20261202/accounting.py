"""Read only the two ledgers' calls and release audits for the named H-line legs."""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import tomllib

from . import budget, plan
from rsi_bline_v2_20261118.accounting import add, charge, zero
from rsi_cline_v3_20261124.accounting import charge_checker, report

SHORTS = '|'.join(plan.SHORT.values())
LANE = re.compile(rf'(?:writer-(b\d{{2}}-(?:{SHORTS}))|(b\d{{2}}-(?:{SHORTS}))-a[1-8])(?:-r\d+)?')
USAGE = ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')


def muse_zero():
    return dict(zero(), **dict.fromkeys(USAGE, 0), missing_usage=0, rate_limits=0, rate_limit_retries=0)


def muse_usage(cost, row, receipt):
    values = receipt.get('usage') or {}
    raw = {k: values[k] if type(values.get(k)) is int else 0 for k in USAGE}
    # Report measured tokens separately from the conservative booked amounts.
    return dict(cost, **raw, missing_usage=int(row['operation'] == '/messages' and
                row['state'] not in ('known', 'rejected')), rate_limits=int(receipt.get('http_status') == 429),
                rate_limit_retries=int(receipt.get('attempt', 1) > 1))


@dataclass
class Accounts:
    groups: dict = field(default_factory=lambda: defaultdict(zero))
    muse: dict = field(default_factory=lambda: defaultdict(muse_zero))
    muse_processes: dict = field(default_factory=lambda: defaultdict(muse_zero))
    positions: dict = field(default_factory=lambda: defaultdict(zero))
    haiku: dict = field(default_factory=lambda: defaultdict(zero))
    before_note: dict = field(default_factory=lambda: defaultdict(zero))
    providers: dict = field(default_factory=lambda: defaultdict(zero))
    unassigned: list = field(default_factory=list)
    uncertain_groups: set = field(default_factory=set)
    events: list = field(default_factory=list)


def ledger(processes, groups, ledgers=None):
    """groups maps (process, group id) to public timing records, including unfinished groups."""
    caps = budget.MUSE['max_output_tokens']
    context = tomllib.loads(budget.HAIKU_CONFIG.read_text())['context_window']
    accounts = Accounts()
    marks = ','.join('?' for _ in processes)
    for provider, path in (ledgers or budget.LEDGERS).items():
        for run in processes:
            accounts.providers[run, provider] = zero()
        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            has_audits = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='capacity_releases'").fetchone()
            audit = ('a.audit_json FROM calls c LEFT JOIN capacity_releases a ON a.request_id=c.id'
                     if has_audits else 'NULL AS audit_json FROM calls c')
            query = (f'SELECT c.*, {audit} '
                     f'WHERE c.run_id IN ({marks}) ORDER BY c.created, c.id')
            counted = {}           # (run, lane) -> the input of the last known Haiku count_tokens on that lane
            for row in db.execute(query, tuple(processes)):
                run = row['run_id']
                receipt = json.loads(row['receipt'] or '{}')
                route = run, receipt.get('lane')
                if provider == 'muse':
                    lane, cost, kind = charge_checker(row, caps, budget.MUSE['context_window'], counted.get(route))
                    if (row['state'] not in ('known', 'rejected') and row['operation'] == '/messages'
                            and 'input_bound' in receipt):
                        cost['tokens'] = receipt['input_bound']
                        cost['tokens_upper'] = cost['tokens'] + row['reserved_tokens'] - budget.MUSE['context_window']
                    measured = muse_usage(cost, row, receipt)
                    add(accounts.muse_processes[run], measured)
                elif provider == 'haiku':
                    lane, cost, kind = charge(row, provider, caps, context, counted.get(route))
                else:
                    raise ValueError('Unexpected H-line provider: ' + provider)
                if (row['operation'].endswith('count_tokens') and row['state'] == 'known'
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
                if match[2]:
                    add(accounts.positions[run, lane.split('-r')[0]], cost)
                if provider == 'haiku':
                    add(accounts.haiku[key], cost)
                else:
                    add(accounts.muse[key], measured)
                ready = groups.get(key, {}).get('note_ready_epoch')
                if ready is not None and row['created'] < ready:
                    add(accounts.before_note[key], cost)
    return accounts

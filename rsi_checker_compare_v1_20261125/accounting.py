"""Read only the provider ledgers' calls and release audits for the named comparison legs."""
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import tomllib

from . import budget, plan
from rsi_bline_v2_20261118.accounting import add, charge, zero

SHORTS = '|'.join(plan.SHORT.values())
LANE = re.compile(rf'(?:writer-(b\d{{2}}-(?:{SHORTS}))|(b\d{{2}}-(?:{SHORTS}))-a[1-8])(?:-r\d+)?')
PROFILE = Path(__file__).resolve().parent.parent / 'opus_live_round_v1_20261109'


@dataclass
class Accounts:
    groups: dict = field(default_factory=lambda: defaultdict(zero))
    checker: dict = field(default_factory=lambda: defaultdict(zero))
    checker_ids: dict = field(default_factory=lambda: defaultdict(set))
    checker_cuts: dict = field(default_factory=lambda: defaultdict(set))
    checker_without_result: dict = field(default_factory=Counter)
    before_note: dict = field(default_factory=lambda: defaultdict(zero))
    providers: dict = field(default_factory=lambda: defaultdict(zero))
    unassigned: list = field(default_factory=list)
    uncertain_groups: set = field(default_factory=set)
    events: list = field(default_factory=list)


def provider_for(run):
    cell, _, leg = run.removeprefix(plan.PREFIX).rpartition('-')
    if not leg.isdecimal() or run != plan.run_id(cell, int(leg)):
        raise ValueError(f'Invalid comparison run: {run}')
    return plan.POINTS[cell]['checker']


def charge_checker(row, caps, context, counted):
    """The B line's rule for a resent Haiku request, applied to a resent Muse request (user, 2026-11-24: Muse as
    Haiku on 500/502/503/529). Its audit kind reads muse_error_status; its reservation is Muse's context window plus
    the body's max_tokens, and the input counted just before on the same lane stands for its input."""
    row = dict(row)
    audit = json.loads(row['audit_json'] or '{}')
    if audit.get('kind') == 'muse_error_status':
        row['audit_json'] = json.dumps(dict(audit, kind='haiku_error_status'))
    lane, cost, kind = charge(row, 'haiku', caps, context, counted)
    return lane, cost, kind.replace('haiku_error_', 'muse_error_') if kind else kind


def report(accounts):
    by_run = defaultdict(dict)
    for (run, provider), cost in accounts.providers.items():
        by_run[run][provider] = cost
    return dict(by_process_provider=dict(by_run), events=accounts.events, unassigned=accounts.unassigned,
                event_counts=dict(Counter(e['kind'] for e in accounts.events)))


def ledger(processes, groups, ledgers=None):
    """groups maps (process, group id) to public timing records, including unfinished groups."""
    caps = tomllib.loads((PROFILE / 'luna-cpa.toml').read_text())['request']['output_cap']
    context = tomllib.loads((PROFILE / 'haiku-5-5.toml').read_text())['context_window']
    accounts = Accounts()
    paths = ledgers or budget.LEDGERS
    for provider in ('luna', *sorted({provider_for(run) for run in processes})):
        path = paths[provider]
        runs = [run for run in processes if provider == 'luna' or provider == provider_for(run)]
        marks = ','.join('?' for _ in runs)
        for run in runs:
            accounts.providers[run, provider] = zero()
        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            has_audits = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='capacity_releases'").fetchone()
            audit = ('a.audit_json FROM calls c LEFT JOIN capacity_releases a ON a.request_id=c.id'
                     if has_audits else 'NULL AS audit_json FROM calls c')
            query = (f'SELECT c.*, {audit} '
                     f'WHERE c.run_id IN ({marks}) ORDER BY c.created, c.id')
            counted = {}           # (run, lane) -> the input of the last known Haiku count_tokens on that lane
            for row in db.execute(query, tuple(runs)):
                run = row['run_id']
                receipt = json.loads(row['receipt'] or '{}')
                route = run, receipt.get('lane')
                if provider == 'muse':
                    lane, cost, kind = charge_checker(row, caps, budget.MUSE_PROFILE['context_window'],
                                                      counted.get(route))
                else:
                    lane, cost, kind = charge(row, provider, caps, context, counted.get(route))
                if (provider != 'luna' and row['operation'].endswith('count_tokens') and row['state'] == 'known'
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
                if provider != 'luna':
                    accounts.checker_ids[key].add(row['id'])
                    if receipt.get('stop_reason') == 'max_tokens':
                        accounts.checker_cuts[key].add(row['id'])
                    if row['state'] in ('pending', 'unknown', 'unknown_released'):
                        accounts.checker_without_result[key] += 1
                    add(accounts.checker[key], cost)
                ready = groups.get(key, {}).get('note_ready_epoch')
                if ready is not None and row['created'] < ready:
                    add(accounts.before_note[key], cost)
    return accounts

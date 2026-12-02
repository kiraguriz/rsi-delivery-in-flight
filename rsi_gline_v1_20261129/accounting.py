"""Read only the two ledgers' calls and release audits for the named G-line legs."""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import tomllib

from . import budget, plan
from rsi_bline_v2_20261118.accounting import add, charge, zero, report

SHORTS = '|'.join(plan.SHORT.values())
LANE = re.compile(rf'(?:writer-(b\d{{2}}-(?:{SHORTS}))|(b\d{{2}}-(?:{SHORTS}))-a[1-8])(?:-r\d+)?')
PROFILE = Path(__file__).resolve().parent.parent / 'opus_live_round_v1_20261109'


@dataclass
class Accounts:
    groups: dict = field(default_factory=lambda: defaultdict(zero))
    positions: dict = field(default_factory=lambda: defaultdict(zero))
    haiku: dict = field(default_factory=lambda: defaultdict(zero))
    before_note: dict = field(default_factory=lambda: defaultdict(zero))
    providers: dict = field(default_factory=lambda: defaultdict(zero))
    unassigned: list = field(default_factory=list)
    uncertain_groups: set = field(default_factory=set)
    events: list = field(default_factory=list)


def ledger(processes, groups, ledgers=None):
    """groups maps (process, group id) to public timing records, including unfinished groups."""
    caps = tomllib.loads((PROFILE / 'luna-cpa.toml').read_text())['request']['output_cap']
    context = tomllib.loads(budget.HAIKU_CONFIG.read_text())['context_window']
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
                if match[2]:
                    add(accounts.positions[run, lane.split('-r')[0]], cost)
                if provider == 'haiku':
                    add(accounts.haiku[key], cost)
                ready = groups.get(key, {}).get('note_ready_epoch')
                if ready is not None and row['created'] < ready:
                    add(accounts.before_note[key], cost)
    return accounts

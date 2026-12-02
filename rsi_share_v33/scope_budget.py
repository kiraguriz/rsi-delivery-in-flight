"""Additional finite limits over the original CPA identity; no budget resets."""
import fcntl
import json
from pathlib import Path
import sqlite3
import time

from claude_platform_v1.accounting import BudgetError
from rsiagent_return_v3.records import claim, utc
from .client import Client


def scope_clock(directory, manifest, *, clock=time.time):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'SCOPE_CLOCK.json'
    if path.exists():
        value = json.loads(path.read_text())
        if value['original_started_unix'] != manifest['original_clock']['started_unix']:
            raise BudgetError('Supplement clock belongs to another original campaign')
        return value
    started = clock(); limits = manifest['incremental_limits']
    work = min(started + limits['work_seconds'], manifest['original_clock']['work_deadline'])
    value = dict(utc=utc(), started_unix=started, work_deadline=work,
                 cleanup_deadline=min(work + limits['cleanup_seconds'], manifest['original_clock']['cleanup_deadline']),
                 original_started_unix=manifest['original_clock']['started_unix'])
    claim(path, value)
    return value


class ScopedLedger:
    """Serialize scope admission before the unchanged shared Ledger.reserve()."""
    def __init__(self, base, manifest, directory, *, clock=time.time):
        self.base, self.manifest, self.directory, self.clock = base, manifest, Path(directory), clock
        self.baseline = set(manifest['baseline_request_ids'])
        self.limits = manifest['incremental_limits']

    def __getattr__(self, name):
        return getattr(self.base, name)

    def snapshot(self):
        with sqlite3.connect(self.base.path.resolve().as_uri() + '?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            rows = [dict(r) for r in db.execute('SELECT id,state,reserved_usd,reserved_tokens,estimated_usd,actual_tokens '
                                                'FROM calls WHERE run_id=?', ('opus-six1',))]
            held = [dict(r) for r in db.execute("SELECT * FROM calls WHERE state IN ('pending','unknown')")]
        by_id = {r['id']: r for r in rows}
        if not self.baseline <= set(by_id):
            raise BudgetError('Original request history disappeared')
        for old in self.manifest['retained_unknown_requests']:
            if next((r for r in held if r['id']==old['id']),None) != old:
                raise BudgetError('Original unknown reservation changed')
        new = [r for r in rows if r['id'] not in self.baseline]
        return dict(rows=new, held=held, requests=len(new),
                    usd=sum(r['estimated_usd'] if r['estimated_usd'] is not None else r['reserved_usd'] for r in new),
                    tokens=sum(r['actual_tokens'] if r['actual_tokens'] is not None else r['reserved_tokens'] for r in new))

    def reserve(self, run_id, operation, usd, tokens):
        if run_id != 'opus-six1':
            raise BudgetError('Supplement must attach the original identity')
        with (self.directory / 'BUDGET_ADMISSION.lock').open('a') as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            bounds = json.loads((self.directory / 'SCOPE_CLOCK.json').read_text())
            if self.clock() >= bounds['work_deadline']:
                raise BudgetError('Supplement work deadline reached')
            state = self.snapshot()
            expected = {r['id'] for r in self.manifest['retained_unknown_requests']}
            if any(r['state'] == 'unknown' and r['id'] not in expected for r in state['held']):
                raise BudgetError('New unknown requires a new audited continuation; no automatic replay')
            if (state['requests'] >= self.limits['model_http']
                    or state['usd'] + usd > self.limits['model_estimated_usd'] + 1e-9
                    or state['tokens'] + tokens > self.limits['actual_plus_risk_tokens']):
                raise BudgetError('Supplement incremental reservation limit reached')
            return self.base.reserve(run_id, operation, usd, tokens)


class ScopedClient(Client):
    def __init__(self, *, scope_manifest, scope_root, **kwargs):
        if kwargs.get('attach') is not True:
            raise BudgetError('Only attachment to the original model budget is allowed')
        super().__init__(**kwargs)
        if self.deadline != scope_manifest['original_model_deadline']:
            raise BudgetError('Original model deadline changed')
        self.ledger = ScopedLedger(self.ledger, scope_manifest, scope_root, clock=self.clock)

"""One experiment ceiling across existing CPA and Anthropic ledgers; no mirrored charges."""
import contextlib
import contextvars
import fcntl
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import time

from claude_platform_v1.accounting import BudgetError
from rsi_share_v33.client import ROUTE, private_claim

ACTIVE_REQUEST = contextvars.ContextVar('hybrid_http_request', default=None)


class CombinedBudget:
    def __init__(self, paths, run_id, output, *, budget_usd, max_requests, max_tokens,
                 deadline, api_cap=6, guard=lambda: None, clock=time.time):
        if (set(paths) != {'luna', 'haiku'} or len({Path(x).resolve() for x in paths.values()}) != 2
                or not run_id or api_cap != 6 or not math.isfinite(budget_usd) or budget_usd <= 0
                or type(max_requests) is not int or max_requests < 1
                or type(max_tokens) is not int or max_tokens < 1 or not math.isfinite(deadline)):
            raise ValueError('Two distinct provider ledgers and finite combined limits are required')
        self.paths = {k: Path(v) for k, v in paths.items()}
        self.run_id, self.output, self.clock, self.guard = run_id, Path(output), clock, guard
        self.cash, self.requests, self.tokens = budget_usd, max_requests, max_tokens
        self.deadline, self.api_cap = deadline, api_cap
        self.output.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.output / 'CROSS_PROVIDER_ADMISSION.lock'
        self.mutex = threading.RLock()
        # Provider registration occurs a few milliseconds later than the caller's
        # clock. Persist the exact earlier deadline so a restart cannot regain it.
        binding = dict(run_id=run_id, paths={k: str(v.resolve()) for k, v in self.paths.items()},
                       budget_usd=budget_usd, max_requests=max_requests, max_tokens=max_tokens,
                       api_cap=api_cap)
        with self.locked():
            path = self.output / 'COMBINED_LIMITS.json'
            if path.exists():
                prior = json.loads(path.read_text())
                if {k: prior.get(k) for k in binding} != binding:
                    raise BudgetError('Combined budget identity/limits changed; use a new run')
                self.deadline = min(deadline, prior['deadline'])
            else:
                private_claim(path, dict(binding, deadline=deadline))

    @contextlib.contextmanager
    def locked(self):
        with self.mutex:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'r+') as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle, fcntl.LOCK_UN)

    def snapshot(self):
        providers = {}
        for name, path in self.paths.items():
            with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
                own = db.execute('SELECT COUNT(*),COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0),'
                    'COALESCE(SUM(COALESCE(actual_tokens,reserved_tokens)),0) FROM calls WHERE run_id=?',
                    (self.run_id,)).fetchone()
                active = db.execute("SELECT COUNT(*) FROM calls WHERE state IN ('pending','unknown')").fetchone()[0]
            providers[name] = dict(requests=own[0], estimated_plus_risk_usd=own[1],
                                   actual_plus_risk_tokens=own[2], occupied_slots=active)
        return dict(providers=providers, requests=sum(x['requests'] for x in providers.values()),
                    estimated_plus_risk_usd=sum(x['estimated_plus_risk_usd'] for x in providers.values()),
                    actual_plus_risk_tokens=sum(x['actual_plus_risk_tokens'] for x in providers.values()),
                    occupied_slots=sum(x['occupied_slots'] for x in providers.values()))

    def reserve(self, provider, ledger, run_id, operation, usd, tokens):
        if run_id != self.run_id or Path(ledger.path).resolve() != self.paths[provider].resolve():
            raise BudgetError('Provider reservation escaped the combined run')
        if not math.isfinite(usd) or usd < 0 or type(tokens) is not int or tokens < 0:
            raise BudgetError('Invalid combined reservation')
        while True:
            self.guard()
            with self.locked():
                if self.clock() >= self.deadline:
                    raise BudgetError('Original combined deadline reached')
                s = self.snapshot()
                if (s['requests'] >= self.requests or s['estimated_plus_risk_usd'] + usd > self.cash + 1e-9
                        or s['actual_plus_risk_tokens'] + tokens > self.tokens):
                    raise BudgetError('Combined request/token/cost budget exhausted, including reservations')
                if s['occupied_slots'] < self.api_cap:
                    # All new provider reservations use this same lock. A process crash
                    # leaves its original provider row pending, and therefore still charged.
                    rid = ledger.reserve(run_id, operation, usd, tokens)
                    ACTIVE_REQUEST.set((provider, rid))
                    return rid
            # Waiting is before HTTP dispatch, never a replay of an unknown request.
            time.sleep(.02)


class LedgerProxy:
    def __init__(self, ledger, provider, combined, receipt_root=None):
        self.inner, self.provider, self.combined = ledger, provider, combined
        self.receipt_root = Path(receipt_root) if receipt_root else None

    def __getattr__(self, key):
        return getattr(self.inner, key)

    def reserve(self, *args):
        return self.combined.reserve(self.provider, self.inner, *args)

    def finish(self, request_id, state, receipt, **usage):
        route = ROUTE.get() or {}
        enriched = dict(receipt, provider=self.provider, **{k: v for k, v in route.items() if k not in receipt})
        self.inner.finish(request_id, state, enriched, **usage)
        if self.receipt_root:
            private_claim(self.receipt_root / 'requests' / request_id / 'CLIENT_RECEIPT.json', enriched)

"""Bind the existing checker role, admission and interruption rules to Muse."""
from .plan import MUSE_EFFORTS

import json
import math
import os
from pathlib import Path
import threading
import time
import urllib.error

from claude_platform_v1.accounting import BudgetError
from claude_platform_v1.client import ClaudeError
from haiku_cache_v1_20261110 import Cached
from haiku_cap_closed_v1_20261111 import mark
from muse_platform_v1_20261118 import client as platform
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_transfer_hybrid_20261102.budget import ACTIVE_REQUEST, CombinedBudget, LedgerProxy
from opus_transfer_hybrid_20261102.recording import RecordedOpener, RecordedResponse
from rsi_share_v33.client import ROUTE, private_claim
from rsiagent_return_v3.records import event


class Checker(Cached, platform.MuseClient):
    record = None
    _note = verifier_cap.Client._note

    def generate(self, **kwargs):
        return self.with_cap_resends(super().generate, kwargs)

    def with_cap_resends(self, generate, kwargs):
        cuts = []
        for attempt in range(1 + verifier_cap.p.CAP_RESAMPLES):
            result = generate(**kwargs)
            mark(result.message)
            block = result.message.get('cap_truncated_block')
            if block is None:
                if cuts:
                    self._note('cap_truncation_resampled', cut=cuts, kept=result.request_id)
                return result
            if result.receipt.get('cost') is None:
                raise ClaudeError('cut_missing_usage', result.request_id)
            cuts.append(result.request_id)
            self._note('cap_truncation', request_id=result.request_id, attempt=attempt + 1,
                       block=block, usage=result.receipt['usage'], cost=result.receipt['cost'])
        self._note('cap_truncation_exhausted', cut=cuts)
        raise verifier_cap.CapTruncation(cuts[-1], cuts)

    def _request(self, *args, **kwargs):
        try:
            return super()._request(*args, **kwargs)
        except ClaudeError as exc:
            # Muse books malformed token counts unknown too.
            if exc.outcome == 'invalid_token_count':
                raise ClaudeError('unknown', exc.request_id) from exc
            raise


class Budget(CombinedBudget):
    """The shared atomic reserve/snapshot methods, with Muse named in the durable binding."""
    def __init__(self, paths, run_id, output, *, budget_usd, max_requests, max_tokens,
                 deadline, api_cap=6, guard=lambda: None, clock=time.time):
        if (set(paths) != {'luna', 'muse'} or len({Path(x).resolve() for x in paths.values()}) != 2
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


class Recorder(RecordedOpener):
    def open(self, request, timeout):
        active = ACTIVE_REQUEST.get()
        if not active or active[0] != 'muse':
            raise RuntimeError('Muse dispatch without its reservation')
        root = self.output / 'requests' / active[1]
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Persist the original body, never request headers.
        fd = os.open(root / 'HTTP_REQUEST.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(request.data)
        private_claim(root / 'ROUTE.json', dict(request_id=active[1], **(ROUTE.get() or {})))
        try:
            response = self.inner.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        return RecordedResponse(response, root / 'HTTP_RESPONSE.raw')


def install():
    from opus_hybrid_calibration_20261102.transport import Haiku
    from rsi_ladder_v1_20261109 import technical
    if not getattr(platform.assemble, 'cap_aware', False):
        platform.assemble = verifier_cap.cap_aware(platform.assemble)

    original_compact = Haiku.compact

    def compact(backend, *args, **kwargs):
        client = getattr(backend.client, 'client', backend.client)
        if isinstance(client, Checker):
            # Muse offers no signed history summary and its context holds a million tokens: the history stays whole and
            # the request that follows carries all of it. Nothing is sent or booked here; each skip is recorded.
            backend.guard()
            route = ROUTE.get() or {}
            event(Path(backend.output) / 'COMPACTIONS_SKIPPED.jsonl', 'history_kept',
                  turns=len(kwargs.get('history') or ()),
                  **{k: route[k] for k in ('lane', 'phase', 'position', 'framework_role') if k in route})
            return None
        return original_compact(backend, *args, **kwargs)
    Haiku.compact = compact

    class GateClient(technical.GateClient):
        def generate(self, **kwargs):
            if not isinstance(self.client, Checker):
                return super().generate(**kwargs)
            # Retain the gate's fixed prefix, tool choices and total generation bound.
            if not kwargs.get('tools'):
                raise ValueError('Technical tools must exist from the first request')
            turn = technical.TechnicalClient(self.client)
            turn.n, turn.binding = self.n + 1, self.binding

            def send(**body):
                if self.n >= technical.p.TECHNICAL_GENERATIONS:
                    raise RuntimeError('Technical generation cap reached')
                self.n += 1
                return technical.NativeGenerate.generate(turn, **body)

            try:
                return self.client.with_cap_resends(send, kwargs)
            finally:
                self.binding = turn.binding
    technical.GateClient = GateClient


def create_clients(output, *, effort, limit_seconds, run_id, limits, deadline, checker_cap, checker_effort, guard=lambda: None,
                   ledger_paths=None, luna_http=None, muse_opener=None, clock=None, sleep=time.sleep):
    from rsi_ladder_v1_20261109.runtime import live, sending
    if checker_effort not in MUSE_EFFORTS:
        raise ValueError(f'Invalid Muse effort: {checker_effort}')
    clock = clock or time.time
    root = Path(output)
    seconds = deadline - clock()
    if seconds <= 0:
        raise ValueError('Expired original run clock')
    params = dict(run_id=run_id, line='opus', **limits, max_seconds=seconds, clock=clock)
    if ledger_paths is not None and not {'luna', 'muse'} <= ledger_paths.keys():
        raise ValueError('Supply both Luna and Muse ledger paths')
    ledger_paths = ledger_paths or {}
    luna = sending.Luna(effort=effort, limit_seconds=limit_seconds, profile=live.HERE / 'luna-cpa.toml',
                        output=root / 'luna', guard=guard, ledger_path=ledger_paths.get('luna'), http=luna_http,
                        refusals=root / 'CPA_REFUSALS.jsonl', streams=root / 'LUNA_STREAMS.jsonl',
                        recoveries=root / 'LUNA_RECOVERIES.jsonl', stops=root / 'ACTOR_STOPS.jsonl',
                        trims=root / 'OBSERVATION_TRIMS.jsonl', sleep=sleep,
                        stop_refusals=root / 'STOP_REFUSALS.jsonl', **params)
    checker = Checker(ledger_path=ledger_paths.get('muse'), opener=muse_opener, sleep=sleep,
                      **dict(params, budget_usd=min(limits['budget_usd'], checker_cap)))
    checker.cfg = dict(checker.cfg, effort=checker_effort)
    combined = Budget(dict(luna=luna.ledger.path, muse=checker.ledger.path), run_id, root, **limits,
                      deadline=min(deadline, luna.deadline, checker.deadline), guard=guard, clock=clock)
    luna.ledger = LedgerProxy(luna.ledger, 'luna', combined)
    checker.ledger = LedgerProxy(checker.ledger, 'muse', combined, root / 'muse')
    checker.opener = Recorder(checker.opener, root / 'muse')
    checker.record = root / 'CAP_TRUNCATIONS.jsonl'
    return luna, checker, combined

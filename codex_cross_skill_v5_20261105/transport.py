"""The validated Luna/Haiku route of opus_transfer_hybrid, booked on the Codex line of both ledgers.

Same profiles, budget gate and recording as the Opus copy; only the ledger line differs, so the
per-line in-flight caps and the cost totals stay with the line that spent them. Haiku uses the
cap-aware client of verifier_cap (a provider-ended output-cap truncation is booked known and the
identical request resent at most twice; each cut-off is recorded in CAP_TRUNCATIONS.jsonl).

Luna waits out CPA's own refusals (protocol.CPA_REFUSAL_*): the refused attempt is booked rejected at
$0 and, when its Retry-After is at most CPA_RETRY_AFTER_MAX, the same request is sent again after it as
a new attempt with its own ledger row; a longer Retry-After ends it rejected without waiting. Each refusal
is recorded in CPA_REFUSALS.jsonl. Every other ambiguous Luna reply stays unknown, as before; lost() and
incomplete() find an unknown request or a known-incomplete reply behind a position's failure, so the
campaign can end only that position; too_large() finds a request the client never sent because it exceeded the
local input bound (no ledger row). LUNA_STREAMS.jsonl records, per Luna request, when its reply headers
came and its longest silences; nothing here changes when a request is cut off.
"""
from pathlib import Path
import threading
import time

from model_providers_v2.http import Client as HTTPClient, NotSent
from model_providers_v2.profile import load_key
from rsiagent_return_v3.records import event
from rsi_share_v33.client import Client as LunaClient, CPAError, KnownIncompleteAssessment, ROUTE
from .verifier_cap import Client as ClaudeClient, install as install_cap_aware_assembly
from opus_transfer_hybrid_20261102 import transport as hybrid
from opus_transfer_hybrid_20261102.budget import CombinedBudget, LedgerProxy
from opus_transfer_hybrid_20261102.recording import RecordedOpener
from . import protocol as p

ROUTE_FIELDS = ('lane', 'phase', 'position', 'framework_role')


class CPARefused(NotSent):
    """CPA answered by itself (no usable account) and forwarded nothing upstream."""
    def __init__(self, retry_after, message, elapsed):
        super().__init__(f'CPA refused locally; Retry-After {retry_after} s')
        self.retry_after, self.message, self.elapsed = retry_after, message, elapsed


def refusal(reply):
    """CPARefused when a non-stream reply has every part of CPA's own refusal signature, else None."""
    if getattr(reply, 'status', None) != p.CPA_REFUSAL_STATUS or hasattr(reply, 'events'):
        return None
    body = reply.body if isinstance(reply.body, dict) else {}
    error = body.get('error') if isinstance(body.get('error'), dict) else {}
    message = error.get('message')
    after = str((reply.headers or {}).get('retry-after', '')).strip()
    if (not isinstance(message, str) or not message.startswith(p.CPA_REFUSAL_PREFIX)
            or not after.isdigit() or int(after) <= 0
            or not 0 <= reply.elapsed <= p.CPA_REFUSAL_MAX_ELAPSED):
        return None
    return CPARefused(int(after), message[:400], reply.elapsed)


class RefusalAwareHTTP:
    """The parent's per-request HTTP client, unchanged on the wire.

    A refusal is raised as NotSent before it can be booked unknown. Each call leaves its timing (seconds until
    the reply headers or the failure, then the stream's silences) in a thread-local record for Luna.generate.
    """
    def __init__(self, profile, inner=None, *, clock=time.monotonic):
        self.profile, self.inner, self.local, self.clock = profile, inner, threading.local(), clock

    def call(self, *args, **kwargs):
        inner = self.inner or HTTPClient(self.profile.base_url, load_key(self.profile))
        timing = self.local.timing = dict(timeout_seconds=kwargs.get('timeout'))
        started = self.clock()
        try:
            reply = inner.call(*args, **kwargs)
        except BaseException as exc:
            timing.update(outcome='no_reply', error=type(exc).__name__, header_seconds=self.clock()-started)
            raise
        timing.update(header_seconds=self.clock()-started, status=getattr(reply, 'status', None))
        refused = refusal(reply)
        if refused is not None:
            timing.update(outcome='cpa_refusal')
            self.local.refused = refused
            raise refused
        if hasattr(reply, 'events'):
            timing.update(outcome='stream')
            return TimedStream(reply, self.clock, timing)
        timing.update(outcome='reply')
        return reply

    def take(self):
        refused, self.local.refused = getattr(self.local, 'refused', None), None
        return refused

    def take_timing(self):
        timing, self.local.timing = getattr(self.local, 'timing', None), None
        return timing


class TimedStream:
    """The reply stream, passed through unchanged; it records its longest silences and how it ended."""
    def __init__(self, inner, clock, timing):
        self.inner, self.clock, self.timing = inner, clock, timing

    def __getattr__(self, key):
        return getattr(self.inner, key)

    def events(self):
        last = progress = self.clock()
        gap = progress_gap = 0.
        count = keepalives = 0
        error = None
        try:
            for item in self.inner.events():
                now = self.clock()
                gap, last = max(gap, now-last), now
                if isinstance(item, dict) and item.get('type') == 'keepalive':
                    keepalives += 1
                else:
                    progress_gap, progress, count = max(progress_gap, now-progress), now, count+1
                yield item
        except GeneratorExit:
            raise
        except BaseException as exc:
            error = type(exc).__name__
            raise
        finally:
            now = self.clock()
            self.timing.update(max_gap_seconds=max(gap, now-last), max_progress_gap_seconds=max(progress_gap, now-progress),
                               events=count, keepalives=keepalives, stream_error=error)


class Luna(LunaClient):
    """The frozen CPA client; only a CPA refusal is waited out and sent again, as a new attempt."""
    def __init__(self, *, refusals=None, streams=None, sleep=time.sleep, **kwargs):
        super().__init__(**kwargs)
        self.http = RefusalAwareHTTP(self.profile, self.http)
        self.refusals, self.streams, self.sleep = refusals, streams, sleep

    def generate(self, **kwargs):
        for attempt in range(1, p.CPA_REFUSALS_PER_REQUEST+2):
            self.http.take()
            self.http.take_timing()
            try:
                result = super().generate(**kwargs)
            except CPAError as exc:
                self.record(exc.request_id, exc.outcome)
                refused = self.http.take()
                if exc.outcome != 'not_sent' or refused is None:
                    raise
                wait = refused.retry_after+1
                # A long Retry-After (no usable account for minutes or days) is a known refusal, not waited out.
                final = (attempt > p.CPA_REFUSALS_PER_REQUEST or refused.retry_after > p.CPA_RETRY_AFTER_MAX
                         or self.clock()+wait >= self.deadline)
                if self.refusals is not None:
                    route = dict(ROUTE.get() or {})
                    event(Path(self.refusals), 'cpa_refusal', request_id=exc.request_id, attempt=attempt,
                          retry_after=refused.retry_after, elapsed_seconds=round(refused.elapsed, 3),
                          message=refused.message, wait_seconds=0 if final else wait, final=final,
                          **{k: route[k] for k in ROUTE_FIELDS if k in route})
                if final:
                    raise
                self.pause(wait)
                continue
            self.record(result.request_id, 'known')
            return result

    def record(self, request_id, outcome):
        timing = self.http.take_timing()
        if self.streams is None or timing is None:
            return
        route = dict(ROUTE.get() or {})
        event(Path(self.streams), 'luna_request', request_id=request_id, client_outcome=outcome,
              **{k: round(v, 3) if isinstance(v, float) else v for k, v in timing.items()},
              **{k: route[k] for k in ROUTE_FIELDS if k in route})

    def pause(self, seconds):
        # Waiting before a new attempt is admission; the refused attempt was never forwarded upstream.
        end = self.clock()+seconds
        while True:
            self.guard()
            left = end-self.clock()
            if left <= 0:
                return
            self.sleep(min(1., left))


def _behind(exc, match):
    seen = set()
    while exc is not None and id(exc) not in seen:
        found = match(exc)
        if found:
            return found
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def lost(exc):
    """The request id of an unknown Luna request behind an exception, through any wrapping, or None."""
    return _behind(exc, lambda e: e.request_id if isinstance(e, CPAError) and e.outcome == 'unknown' else None)


def incomplete(exc):
    """The request id of a known-incomplete Luna reply behind an exception (usage booked, never resent), or None."""
    return _behind(exc, lambda e: e.request_id if isinstance(e, KnownIncompleteAssessment) else None)


def too_large(exc):
    """Whether a Luna request above the client's local input bound (never sent, no ledger row) is behind an exception."""
    return bool(_behind(exc, lambda e: isinstance(e, CPAError) and e.outcome == 'local_input_bound_exceeded'))


def create_clients(output, *, run_id, limits, deadline, guard=lambda: None,
                   ledger_paths=None, luna_http=None, haiku_opener=None, clock=None, sleep=time.sleep):
    """Only an authorized run calls this; construction registers both provider budgets, no generation."""
    clock = clock or time.time
    root = Path(output)
    seconds = deadline-clock()
    if seconds <= 0:
        raise ValueError('Expired original run clock')
    params = dict(run_id=run_id, line=p.LINE, **limits, max_seconds=seconds, clock=clock)
    ledger_paths = ledger_paths or {}
    install_cap_aware_assembly()
    luna = Luna(profile=hybrid.HERE/'luna-cpa.toml', output=root/'luna', guard=guard,
                ledger_path=ledger_paths.get('luna'), http=luna_http, refusals=root/'CPA_REFUSALS.jsonl',
                streams=root/'LUNA_STREAMS.jsonl', sleep=sleep, **params)
    haiku = ClaudeClient(config=hybrid.HERE/'haiku-5-5.toml', ledger_path=ledger_paths.get('haiku'),
                         opener=haiku_opener, **params)
    haiku.record = root/'CAP_TRUNCATIONS.jsonl'
    combined = CombinedBudget(dict(luna=luna.ledger.path, haiku=haiku.ledger.path), run_id, root,
                              **limits, deadline=min(deadline, luna.deadline, haiku.deadline), guard=guard, clock=clock)
    luna.ledger = LedgerProxy(luna.ledger, 'luna', combined)
    haiku.ledger = LedgerProxy(haiku.ledger, 'haiku', combined, root/'haiku')
    haiku.opener = RecordedOpener(haiku.opener, root/'haiku')
    return luna, haiku, combined

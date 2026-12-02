"""Reuse immutable v1 implementation; all mutable state is injected.

v1.5 (Claude, 2026-10-25): one request may be given up to 900 s instead of 600. opus-r2's three
first cancel-async-tasks requests (10,240-token cap) all hit 600 s; that task's first reply often
fills its whole output cap, and at night NRP wrote 24-31 tokens/s per request. The sender has no
limit of its own; only the broker's frame check said 600. Callers still choose their own
timeout (Codex's runner sends at most 600), every other check is v1's.

v1.18 (Claude, 2026-10-27): a gateway 503 that gateway_guard gave up retrying within its caller's deadline is a
known reply without model output, so it settles as a known rejection instead of an unknown outcome.

v1.20 (Claude, 2026-10-28): the ledger view tells gateway_guard which request it is sending (DISPATCH, set when
the request is marked dispatched), and a request that ends unknown after gateway 503s keeps those attempts in
its ledger receipt instead of only in GATEWAY_EVENTS.

v1.20 (Claude, 2026-10-29; user: "我们现在既然不用nrp就不要这个限制，但是你也保留一下"): this broker sends only to NRP,
so ledger.NRP_LIMITS admit every request it accepts. A model_route 'direct_provider' run sends to its own provider
and may not use NRP: the ledger refuses its enqueue, so its send is answered request_rejected (accepted and sent
false) before any slot or token is reserved. Its status and get_receipt reads are unchanged.
"""
import math

from shared_nrp_v1.broker import BrokerServer as _V1BrokerServer
from .gateway_guard import DISPATCH

# v1.9 (Claude, 2026-10-26): up to 2,400 s, so Opus v8's 32,768-token replies can finish (about 800-1,400 s
# at 24-42 tokens/s). Callers still choose their own timeout; Codex sends what its runner sets.
MAX_REQUEST_SECONDS = 2400


class _GatewayLedger:
    """The broker's view of the ledger: only an upstream reply marked gateway_failure is settled differently."""

    def __init__(self, ledger, sender=None):
        self._ledger, self._sender = ledger, sender

    def __getattr__(self, name):
        return getattr(self._ledger, name)

    def mark_dispatched(self, request_id):
        result = self._ledger.mark_dispatched(request_id)
        DISPATCH.set({'request_id': request_id, 'run_id': (self._ledger.request(request_id) or {}).get('run_id')})
        return result

    def mark_unknown(self, request_id, reason='dispatch outcome unknown', *, receipt=None):
        if reason == 'upstream_outcome_unknown' and isinstance(receipt, dict) and receipt.get('gateway_failure') is True:
            return self._ledger.settle_rejected(request_id, reason='gateway_503_retries_exhausted', receipt=receipt)
        take = getattr(self._sender, 'take_attempts', None)
        attempts = take(request_id) if take else None
        if attempts and receipt is None:
            receipt = {'gateway_attempts': attempts, 'last_attempt': 'outcome_unknown'}
        return self._ledger.mark_unknown(request_id, reason, receipt=receipt)


class BrokerServer(_V1BrokerServer):
    def __init__(self, socket_path, *, sender, estimator, ledger, **kwargs):
        super().__init__(socket_path, sender=sender, estimator=estimator, ledger=_GatewayLedger(ledger, sender),
                         **kwargs)

    def _body(self, frame):
        timeout = frame.get('timeout')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= MAX_REQUEST_SECONDS:
            raise ValueError('Invalid body or bounded timeout')
        body, count, cap, _, body_hash = super()._body(dict(frame, timeout=min(timeout, 600)))
        return body, count, cap, float(timeout), body_hash

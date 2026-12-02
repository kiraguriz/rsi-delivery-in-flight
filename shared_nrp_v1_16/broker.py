"""Reuse immutable v1 implementation; all mutable state is injected.

v1.5 (Claude, 2026-10-25): one request may be given up to 900 s instead of 600. opus-r2's three
first cancel-async-tasks requests (10,240-token cap) all hit 600 s; that task's first reply often
fills its whole output cap, and at night NRP wrote 24-31 tokens/s per request. The sender has no
limit of its own; only the broker's frame check said 600. Callers still choose their own
timeout (Codex's runner sends at most 600), every other check is v1's.
"""
import math

from shared_nrp_v1.broker import BrokerServer as _V1BrokerServer

# v1.9 (Claude, 2026-10-26): up to 2,400 s, so Opus v8's 32,768-token replies can finish (about 800-1,400 s
# at 24-42 tokens/s). Callers still choose their own timeout; Codex sends what its runner sets.
MAX_REQUEST_SECONDS = 2400


class BrokerServer(_V1BrokerServer):
    def _body(self, frame):
        timeout = frame.get('timeout')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= MAX_REQUEST_SECONDS:
            raise ValueError('Invalid body or bounded timeout')
        body, count, cap, _, body_hash = super()._body(dict(frame, timeout=min(timeout, 600)))
        return body, count, cap, float(timeout), body_hash

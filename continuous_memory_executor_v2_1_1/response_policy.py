"""How the next transport treats each NRP outcome (offline policy, no network).

Carried over from v1: a request whose remote outcome is unknown (timeout,
connection lost after sending, 408/5xx) is never resent and stops the run.

New in the 4-lane design: HTTP 429 is NRP's gateway rejecting the request before
the model runs it (the 200k output tokens/min limit). It lowers the lane limit,
and the same request may be sent again after `x-ratelimit-reset`, a bounded
number of times. NRP also recommends retrying through model outages; 5xx stays
"unknown" here, because a resend could duplicate work that was already charged.
"""
from __future__ import annotations

FATAL_STATUSES = frozenset({400, 401, 403, 404, 405, 409, 413, 415, 422})


def _reset_seconds(headers: dict | None) -> float:
    value = None
    for key, v in (headers or {}).items():
        if key.lower() == "x-ratelimit-reset":
            value = v
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        seconds = 60.0
    return min(60.0, max(1.0, seconds)) + 0.5


def classify(*, sent: bool, status: int | None = None, headers: dict | None = None,
             timed_out: bool = False, connection_lost: bool = False) -> dict:
    """Return outcome, whether a resend is allowed, the wait, and whether to stop or degrade."""
    if not sent:
        # Proved not sent (e.g. connection refused before any request bytes).
        return {"outcome": "not_sent", "retry": True, "retry_after_s": 5.0, "stop": False, "degrade": False}
    if timed_out or connection_lost or status is None:
        return {"outcome": "unknown", "retry": False, "retry_after_s": None, "stop": True, "degrade": False}
    if status == 200:
        return {"outcome": "known", "retry": False, "retry_after_s": None, "stop": False, "degrade": False}
    if status == 429:
        return {"outcome": "rate_limited", "retry": True, "retry_after_s": _reset_seconds(headers),
                "stop": False, "degrade": True}
    if status in FATAL_STATUSES:
        return {"outcome": "known_error", "retry": False, "retry_after_s": None, "stop": True, "degrade": False}
    return {"outcome": "unknown", "retry": False, "retry_after_s": None, "stop": True, "degrade": False}


class RetryBudget:
    """Per logical request: at most `max_rate_limited` 429 resends and `max_not_sent` resends."""

    def __init__(self, max_rate_limited: int = 3, max_not_sent: int = 3):
        self.limits = {"rate_limited": max_rate_limited, "not_sent": max_not_sent}
        self.used = {"rate_limited": 0, "not_sent": 0}

    def allow(self, decision: dict) -> bool:
        outcome = decision["outcome"]
        if not decision["retry"] or outcome not in self.limits:
            return False
        if self.used[outcome] >= self.limits[outcome]:
            return False
        self.used[outcome] += 1
        return True

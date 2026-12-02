"""Next-generation multi-lane admission for one NRP model (design prototype, offline).

v1 used one lane (`FairGate`), a fixed 3 s gap after every response, and ran
learning streams one at a time. This module replaces that with an admission
policy driven by the actual limits:

* at most `lanes` requests in flight (NRP per-user concurrency for the model);
* in-flight footprint <= `context_budget` (NRP's 35%-of-context rule). The
  footprint is prompt + output cap, or prompt only, by configuration, because
  NRP has not said which one counts. `external_reserved` holds footprint that
  never frees, such as an unreconciled old request in a shared pool;
* a request whose footprint reaches the whole budget runs alone;
* output tokens in a rolling window <= `output_tokens_per_window` (NRP's
  enforced 200k/min). In-flight requests count their output cap until they
  finish, then their actual completion tokens;
* an optional `min_gap_s` after each response (default 0; v1 used 3).

Fairness: streams get weighted fair shares, so arms that learn at the same
time see the same API conditions. Within a stream the order is FIFO, except
that maintenance (reflection/verification) may take at most `maintenance_burst`
grants in a row while an actor of that stream waits. A waiter older than
`starvation_s` that does not fit holds back newer grants until it fits.

`AdmissionCore` is a pure state machine with explicit `now` arguments. The live
`AsyncAdmission` wrapper and the discrete-event simulator use the same core.
"""
from __future__ import annotations

import asyncio
import math
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

FOREGROUND = {"actor", "evaluation"}


@dataclass(frozen=True)
class AdmissionConfig:
    lanes: int = 4
    context_budget: int = 71_680          # floor(0.35 * 204,800), MiniMax context on NRP
    reservation: str = "prompt_plus_cap"  # or "prompt_only"
    external_reserved: int = 0            # e.g. old Kimi 11,344 if NRP pools models
    output_tokens_per_window: int = 200_000
    window_s: float = 60.0
    min_gap_s: float = 0.0
    maintenance_burst: int = 2
    starvation_s: float = 30.0

    def __post_init__(self):
        if self.lanes < 1 or self.context_budget < 1 or self.output_tokens_per_window < 1:
            raise ValueError("lanes, budget and output window must be positive")
        if self.reservation not in {"prompt_plus_cap", "prompt_only"}:
            raise ValueError("reservation must be prompt_plus_cap or prompt_only")
        if self.external_reserved < 0 or self.min_gap_s < 0 or self.maintenance_burst < 1:
            raise ValueError("invalid admission parameters")


class AdmissionCore:
    def __init__(self, config: AdmissionConfig, weights: dict | None = None):
        self.cfg = config
        self.weights = defaultdict(lambda: 1.0, weights or {})
        self.queues: dict[str, deque] = {}
        self.waiters: dict[str, dict] = {}
        self.inflight: dict[str, dict] = {}
        self.window: deque = deque()          # (finished_at, output_tokens)
        self.served = defaultdict(float)      # stream -> grants / weight
        self.maintenance_run = defaultdict(int)
        self.external = config.external_reserved
        self.lanes = config.lanes             # adjustable at run time (AdaptiveLanes)
        self.last_release = -math.inf
        self.stats = {"granted": 0, "released": 0, "cancelled": 0, "unknown": 0}

    def set_lanes(self, lanes: int) -> None:
        """Change the in-flight limit. Requests already running are never cancelled."""
        if type(lanes) is not int or lanes < 1:
            raise ValueError("lanes must be a positive integer")
        self.lanes = lanes

    # ---- accounting ----
    def footprint(self, input_tokens: int, output_cap: int) -> int:
        return input_tokens + (output_cap if self.cfg.reservation == "prompt_plus_cap" else 0)

    def reserved(self) -> int:
        return self.external + sum(p["footprint"] for p in self.inflight.values())

    def _expire(self, now: float) -> None:
        while self.window and self.window[0][0] <= now - self.cfg.window_s:
            self.window.popleft()

    def output_in_window(self, now: float) -> int:
        self._expire(now)
        return sum(t for _, t in self.window) + sum(p["cap"] for p in self.inflight.values())

    # ---- queue operations ----
    def submit(self, wid: str, stream: str, role: str, input_tokens: int, output_cap: int, now: float) -> None:
        if wid in self.waiters or wid in self.inflight:
            raise ValueError("duplicate waiter id")
        if input_tokens < 0 or output_cap < 1:
            raise ValueError("invalid request size")
        fp = self.footprint(input_tokens, output_cap)
        if output_cap > self.cfg.output_tokens_per_window:
            raise ValueError("output cap exceeds the rolling output limit")
        if fp >= self.cfg.context_budget and self.external:
            raise ValueError("request needs the whole budget while an external reservation is held")
        self.waiters[wid] = {"stream": stream, "role": role, "footprint": fp, "cap": output_cap,
                             "submitted": now}
        self.queues.setdefault(stream, deque()).append(wid)

    def cancel(self, wid: str) -> bool:
        """Remove a waiter that was never granted. Returns False if it is not waiting."""
        waiter = self.waiters.pop(wid, None)
        if waiter is None:
            return False
        self.queues[waiter["stream"]].remove(wid)
        self.stats["cancelled"] += 1
        return True

    def release(self, wid: str, now: float, output_tokens: int | None = None) -> None:
        permit = self.inflight.pop(wid)
        tokens = permit["cap"] if output_tokens is None else max(0, int(output_tokens))
        self.window.append((now, tokens))
        self.last_release = now
        self.stats["released"] += 1

    def release_unknown(self, wid: str) -> None:
        """Remote outcome unknown: the footprint and output cap are never freed."""
        permit = self.inflight.pop(wid)
        self.external += permit["footprint"]
        self.window.append((math.inf, permit["cap"]))
        self.stats["unknown"] += 1

    # ---- admission ----
    def _head(self, stream: str) -> str | None:
        queue = self.queues.get(stream)
        if not queue:
            return None
        if self.maintenance_run[stream] >= self.cfg.maintenance_burst:
            for wid in queue:
                if self.waiters[wid]["role"] in FOREGROUND:
                    return wid
        return queue[0]

    def fits(self, wid: str, now: float) -> bool:
        w = self.waiters[wid]
        if now < self.last_release + self.cfg.min_gap_s:
            return False
        if any(p["exclusive"] for p in self.inflight.values()):
            return False
        if w["footprint"] >= self.cfg.context_budget:
            return not self.inflight and self.output_in_window(now) + w["cap"] <= self.cfg.output_tokens_per_window
        if len(self.inflight) >= self.lanes:
            return False
        if self.reserved() + w["footprint"] > self.cfg.context_budget:
            return False
        return self.output_in_window(now) + w["cap"] <= self.cfg.output_tokens_per_window

    def _admit(self, wid: str, now: float) -> None:
        w = self.waiters.pop(wid)
        self.queues[w["stream"]].remove(wid)
        self.inflight[wid] = dict(w, started=now, exclusive=w["footprint"] >= self.cfg.context_budget)
        self.served[w["stream"]] += 1.0 / self.weights[w["stream"]]
        if w["role"] in FOREGROUND:
            self.maintenance_run[w["stream"]] = 0
        else:
            self.maintenance_run[w["stream"]] += 1
        self.stats["granted"] += 1

    def grant(self, now: float) -> list[str]:
        """Admit as many waiters as the limits allow, fairest stream first."""
        granted = []
        while self.waiters:
            oldest = min(self.waiters, key=lambda w: self.waiters[w]["submitted"])
            if now - self.waiters[oldest]["submitted"] > self.cfg.starvation_s:
                if not self.fits(oldest, now):
                    break
                self._admit(oldest, now)
                granted.append(oldest)
                continue
            heads = [(self.served[s], self.waiters[h]["submitted"], s, h)
                     for s in self.queues if (h := self._head(s)) is not None]
            heads.sort()
            for _, _, _, wid in heads:
                if self.fits(wid, now):
                    self._admit(wid, now)
                    granted.append(wid)
                    break
            else:
                break
        return granted

    def next_wakeup(self, now: float) -> float | None:
        """Earliest future time at which a blocked waiter might fit (gap or window expiry)."""
        if not self.waiters:
            return None
        times = []
        if now < self.last_release + self.cfg.min_gap_s:
            times.append(self.last_release + self.cfg.min_gap_s)
        self._expire(now)
        if self.window and math.isfinite(self.window[0][0]):
            times.append(self.window[0][0] + self.cfg.window_s)
        future = [t for t in times if t > now]
        return min(future) if future else None


def speed_sample(completion_tokens: int, latency_s: float, *, min_tokens: int = 128) -> float | None:
    """Per-request generation speed (tokens/s); short outputs are dominated by prefill."""
    if completion_tokens < min_tokens or latency_s <= 0:
        return None
    return completion_tokens / latency_s


class AdaptiveLanes:
    """Lower the lane limit on overload signals and restore it after a quiet period.

    Follows NRP's fair-use advice to reduce concurrency automatically when latency
    rises. Signals: an HTTP 429; the public status showing queued requests or KV
    usage above `kv_limit`; our median generation speed (last `window` samples)
    staying below `slow_ratio` x baseline for `slow_s` seconds. The baseline is
    given or taken from the first `warmup` samples. Only the limit changes;
    in-flight requests are never cancelled.
    """

    def __init__(self, core: AdmissionCore, *, ceiling: int, floor: int, quiet_s: float = 900.0,
                 slow_ratio: float = 0.6, slow_s: float = 600.0, kv_limit: float = 0.8,
                 baseline_tok_s: float | None = None, warmup: int = 20, window: int = 10):
        if not 1 <= floor <= ceiling:
            raise ValueError("need 1 <= floor <= ceiling")
        self.core, self.ceiling, self.floor = core, ceiling, floor
        self.quiet_s, self.slow_ratio, self.slow_s, self.kv_limit = quiet_s, slow_ratio, slow_s, kv_limit
        self.baseline, self.warmup, self.window = baseline_tok_s, warmup, window
        self._warm: list = []
        self._recent: deque = deque(maxlen=window)
        self._slow_since = None
        self.last_signal = -math.inf
        self.log: list = []
        core.set_lanes(ceiling)

    def _degrade(self, now: float, reason: str) -> None:
        self.last_signal = now
        if self.core.lanes != self.floor:
            self.core.set_lanes(self.floor)
            self.log.append({"t": now, "event": "degrade", "reason": reason, "lanes": self.floor})

    def on_rate_limited(self, now: float) -> None:
        self._degrade(now, "http_429")

    def on_server_status(self, now: float, *, waiting: float, kv_usage: float) -> None:
        if waiting > 0:
            self._degrade(now, "server_queue")
        elif kv_usage > self.kv_limit:
            self._degrade(now, "server_kv")

    def on_speed_sample(self, now: float, tok_s: float | None) -> None:
        if tok_s is None:
            return
        if self.baseline is None:
            self._warm.append(tok_s)
            if len(self._warm) >= self.warmup:
                ordered = sorted(self._warm)
                self.baseline = ordered[len(ordered) // 2]
            return
        self._recent.append(tok_s)
        if len(self._recent) < self.window:
            return
        median = sorted(self._recent)[len(self._recent) // 2]
        if median < self.slow_ratio * self.baseline:
            if self._slow_since is None:
                self._slow_since = now
            elif now - self._slow_since >= self.slow_s:
                self._slow_since = None
                self._degrade(now, "slow_generation")
        else:
            self._slow_since = None

    def tick(self, now: float) -> None:
        if self.core.lanes < self.ceiling and now - self.last_signal >= self.quiet_s:
            self.core.set_lanes(self.ceiling)
            self.log.append({"t": now, "event": "restore", "lanes": self.ceiling})


@dataclass
class Permit:
    wid: str
    output_tokens: int | None = None
    unknown: bool = False
    granted_at: float = field(default=0.0)


class AsyncAdmission:
    """asyncio wrapper: cancellation-safe waiting, timer-driven re-checks."""

    def __init__(self, core: AdmissionCore, clock=time.monotonic):
        self.core = core
        self.clock = clock
        self.futures: dict[str, asyncio.Future] = {}
        self._timer: asyncio.TimerHandle | None = None

    @asynccontextmanager
    async def permit(self, stream: str, role: str, input_tokens: int, output_cap: int):
        loop = asyncio.get_running_loop()
        wid = uuid.uuid4().hex
        future = loop.create_future()
        self.futures[wid] = future
        self.core.submit(wid, stream, role, input_tokens, output_cap, self.clock())
        self._pump()
        try:
            await future
        except BaseException:
            self.futures.pop(wid, None)
            if wid in self.core.inflight:
                # Granted in the same loop turn as the cancellation: hand it back.
                self.core.release(wid, self.clock(), 0)
            else:
                self.core.cancel(wid)
            self._pump()
            raise
        permit = Permit(wid, granted_at=self.clock())
        try:
            yield permit
        finally:
            if permit.unknown:
                self.core.release_unknown(wid)
            else:
                self.core.release(wid, self.clock(), permit.output_tokens)
            self._pump()

    def _pump(self) -> None:
        now = self.clock()
        for wid in self.core.grant(now):
            future = self.futures.pop(wid, None)
            if future is not None and not future.done():
                future.set_result(True)
            else:
                self.core.release(wid, now, 0)
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        wake = self.core.next_wakeup(now)
        if wake is not None:
            loop = asyncio.get_running_loop()
            self._timer = loop.call_later(max(0.0, wake - now), self._pump)

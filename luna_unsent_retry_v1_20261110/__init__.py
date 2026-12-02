"""A Luna request whose connection is refused waits and connects again, before anything is written.

model_providers_v2.http raises NotSent when the TCP connection to the local CPA proxy is refused (or its name does not
resolve): the request was never written, so the provider never received it. Until now that ended the request at once
(booked rejected at zero cost) and, inside a phase of the original, stopped the whole run: on 2026-11-10 at 18:43 the
proxy's local port refused one connection and was open again within a minute, and rsi-ladder-low-sched5 stopped in
its first block.

Here the connection is tried again inside the same request, after the waits in WAITS (about ten minutes in all). The
request keeps its one ledger row; nothing is sent twice, because nothing was sent. Every wait is recorded. What is not
touched: a refusal CPA answers by itself (CPARefused: its own rule, opus_hard_screen_v7_20261104.cpa_refusal), a
connection that broke after the request was written (Broken: result unknown, never resent), and every rule about
unknown results.

While it waits the run's guard is asked every second; a run that is stopping, or a wait that would pass the run's
deadline, ends the request as not sent, as before.
"""
from pathlib import Path
import time

from model_providers_v2.http import NotSent
from opus_hard_screen_v7_20261104.cpa_refusal import CPARefused
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.records import event

WAITS = (2, 5, 10, 20, 30) + (60,) * 9           # seconds before each new connection attempt; 607 s in all


class Patient:
    """Mixed into the client's per-request HTTP object (adopt)."""
    unsent_retry = True

    def call(self, *args, **kwargs):
        for attempt, wait in enumerate(WAITS + (None,), start=1):
            try:
                return super().call(*args, **kwargs)
            except CPARefused:
                raise
            except NotSent as exc:
                if wait is None or self.patience['clock']() + wait >= self.patience['deadline']:
                    raise
                route = dict(ROUTE.get() or {})
                event(Path(self.patience['log']), 'luna_unsent_retry', attempt=attempt, wait_seconds=wait,
                      error=str(exc)[:200], epoch=time.time(),
                      **{k: route[k] for k in ('lane', 'phase', 'position', 'framework_role') if k in route})
                self.rest(wait)

    def rest(self, seconds):
        end = self.patience['clock']() + seconds
        while True:
            try:
                self.patience['guard']()
            except BaseException as exc:
                raise NotSent('Run stopped while waiting to connect') from exc
            left = end - self.patience['clock']()
            if left <= 0:
                return
            self.patience['sleep'](min(1., left))


def adopt(client, log):
    """Make this Luna client's HTTP object patient; returns the client. log: where the waits are recorded."""
    http = client.http
    if not getattr(type(http), 'unsent_retry', False):
        http.__class__ = type('Patient' + type(http).__name__, (Patient, type(http)), {})
    http.patience = dict(guard=client.guard, deadline=client.deadline, clock=client.clock, sleep=client.sleep, log=str(log))
    return client

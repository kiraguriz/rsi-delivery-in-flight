"""opus-effort-screen's client, unchanged: the reasoning effort of each request comes from its position (protocol.effort_of:
medium for every run position and the gate, high for the two writer requests); the rest is opus-persist1's client.

opus-persist1's rule, now part of the setup: a stop call made while most of the time is left is refused.

opus-new-screen1: ten positions called stop after 2%-21% of their time. Here a stop call before half the task's own limit
is refused, at most protocol.STOP_REFUSALS_MAX times per position: the reply is discarded (usage booked) and the same turn is
sent again with protocol.STOP_REFUSAL_NOTE appended, the way the frozen client already handles a tool-less reply. Each refusal
is recorded in STOP_REFUSALS.jsonl. Past half the limit, or past the cap, a stop call ends the attempt as before. The note
stays only on that re-sent request; the Actor's history holds what it did next. The stop tool's own description is unchanged,
so everything else matches opus-new-screen1.
"""
from pathlib import Path
import time

from model_providers_v2 import responses
from opus_hard_screen_v7_20261104.cpa_refusal import (ActorStop, CombinedBudget, LedgerProxy, Luna as FrozenLuna, ROUTE,
                                                      RecordedOpener, actor_turn, event, hybrid, verifier_cap)
from . import protocol as p


class Luna(FrozenLuna):
    def __init__(self, *, stop_refusals=None, **kwargs):
        super().__init__(**kwargs)
        self.stop_refusals = stop_refusals
        self.first_turn, self.refused = {}, {}

    def body(self, system, items, tools=None, *, cache_key=None):
        """Never falls back to the profile's effort: a request outside the run's positions is an error."""
        out = super().body(system, items, tools, cache_key=cache_key)
        effort = p.effort_of((ROUTE.get() or {}).get('position'))
        if effort is None:
            raise ValueError('A Luna request without a position has no effort in this run')
        out['reasoning']['effort'] = effort
        return out

    def generate(self, **kwargs):
        route = dict(ROUTE.get() or {})
        if actor_turn(route, kwargs.get('tools')):
            with self.mutex:
                self.first_turn.setdefault(route['position'], self.clock())
        items = kwargs.get('items')
        while True:
            try:
                return super().generate(**kwargs)
            except ActorStop as exc:
                note = self.refusal(exc, route)
                if note is None:
                    raise
                kwargs = dict(kwargs, items=list(items)+[responses.message('user', note)])

    def refusal(self, exc, route):
        """The note for a refused stop, or None when this stop ends the attempt."""
        limit = p.limit_of(exc.position)
        with self.mutex:
            first = self.first_turn.get(exc.position)
            used = self.refused.get(exc.position, 0)
            elapsed = self.clock()-first if first is not None else None
            if (limit is None or elapsed is None or elapsed >= limit*p.STOP_REFUSAL_FRACTION
                    or used >= p.STOP_REFUSALS_MAX):
                return None
            self.refused[exc.position] = used+1
        if self.stop_refusals is not None:
            event(Path(self.stop_refusals), 'stop_refused', request_id=exc.request_id, position=exc.position,
                  lane=route.get('lane'), number=used+1, elapsed_seconds=round(elapsed, 1), limit_seconds=limit,
                  epoch=self.clock(), reason=exc.reason[:2000])
        return p.STOP_REFUSAL_NOTE.format(elapsed=int(elapsed), limit=limit)


def create_clients(output, *, run_id, limits, deadline, guard=lambda: None,
                   ledger_paths=None, luna_http=None, haiku_opener=None, clock=None, sleep=time.sleep):
    """cpa_refusal.create_clients with this Luna; only an authorized runtime calls this (no generation)."""
    clock = clock or time.time
    root = Path(output)
    seconds = deadline-clock()
    if seconds <= 0:
        raise ValueError('Expired original run clock')
    params = dict(run_id=run_id, line='opus', **limits, max_seconds=seconds, clock=clock)
    ledger_paths = ledger_paths or {}
    luna = Luna(profile=p.HERE/'luna-cpa.toml', output=root/'luna', guard=guard,
                ledger_path=ledger_paths.get('luna'), http=luna_http, refusals=root/'CPA_REFUSALS.jsonl',
                streams=root/'LUNA_STREAMS.jsonl', recoveries=root/'LUNA_RECOVERIES.jsonl',
                stops=root/'ACTOR_STOPS.jsonl', trims=root/'OBSERVATION_TRIMS.jsonl', sleep=sleep,
                stop_refusals=root/'STOP_REFUSALS.jsonl', **params)
    haiku = hybrid.ClaudeClient(config=p.HERE/'haiku-5-5.toml', ledger_path=ledger_paths.get('haiku'),
                                opener=haiku_opener, **params)
    combined = CombinedBudget(dict(luna=luna.ledger.path, haiku=haiku.ledger.path), run_id, root,
                              **limits, deadline=min(deadline, luna.deadline, haiku.deadline), guard=guard, clock=clock)
    luna.ledger = LedgerProxy(luna.ledger, 'luna', combined)
    haiku.ledger = LedgerProxy(haiku.ledger, 'haiku', combined, root/'haiku')
    haiku.opener = RecordedOpener(haiku.opener, root/'haiku')
    verifier_cap.adopt(haiku, root/'CAP_TRUNCATIONS.jsonl')
    return luna, haiku, combined

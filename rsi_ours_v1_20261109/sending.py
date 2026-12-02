"""A block's one Luna client: the Actor's effort, the writer's effort, and which turns carry our stop tool.

A block mixes three kinds of Luna request:
  our group attempts    the block's effort; our stop tool, and a stop before half the task's time refused
                        (opus-live-round1's rule and wording, at most STOP_REFUSALS_MAX refusals an attempt)
  the group's writer    WRITER_EFFORT at every block effort
  everything else       the original's roles and every exam: the block's effort, no stop tool
                        (rsi_original_v1_20261109.routing.Luna, which this client extends)
Whether a request is one of our attempts is read from its position id (protocol.own); exams are positions of another
shape, so an exam never carries the stop tool whatever it is examined with.
"""
from pathlib import Path

from model_providers_v2 import responses
from opus_hard_screen_v7_20261104 import protocol as frozen
from opus_hard_screen_v7_20261104.cpa_refusal import ActorStop, Luna as FrozenLuna, ROUTE, actor_turn
from rsi_original_v1_20261109 import routing as original
from rsiagent_return_v3.records import event
from . import protocol as p


class Luna(original.Luna):
    def __init__(self, *, limit_seconds, stop_refusals=None, **kwargs):
        super().__init__(**kwargs)
        self.limit_seconds, self.stop_refusals = limit_seconds, stop_refusals
        self.first_turn, self.refused = {}, {}

    def body(self, system, items, tools=None, *, cache_key=None):
        out = super().body(system, items, tools, cache_key=cache_key)
        route = ROUTE.get() or {}
        if route.get('framework_role') == 'writer' or p.WRITER.match(str(route.get('position') or '')):
            out['reasoning']['effort'] = p.WRITER_EFFORT
        return out

    def recovery_note(self, route):
        return frozen.RECOVERY_NOTE if p.own(route.get('position')) else super().recovery_note(route)

    def generate(self, **kwargs):
        route = dict(ROUTE.get() or {})
        if not (p.own(route.get('position')) and actor_turn(route, kwargs.get('tools'))):
            return super().generate(**kwargs)
        with self.mutex:
            self.first_turn.setdefault(route['position'], self.clock())
        items = kwargs.get('items')
        while True:
            try:
                return FrozenLuna.generate(self, **kwargs)        # the frozen client's turn, with the stop tool
            except ActorStop as exc:
                note = self.refusal(exc, route)
                if note is None:
                    raise
                kwargs = dict(kwargs, items=list(items) + [responses.message('user', note)])

    def refusal(self, exc, route):
        """opus-live-round1's rule with this block's task limit: the note for a refused stop, or None."""
        with self.mutex:
            first = self.first_turn.get(exc.position)
            used = self.refused.get(exc.position, 0)
            elapsed = self.clock() - first if first is not None else None
            if (elapsed is None or elapsed >= self.limit_seconds * p.STOP_REFUSAL_FRACTION
                    or used >= p.STOP_REFUSALS_MAX):
                return None
            self.refused[exc.position] = used + 1
        if self.stop_refusals is not None:
            event(Path(self.stop_refusals), 'stop_refused', request_id=exc.request_id, position=exc.position,
                  lane=route.get('lane'), number=used + 1, elapsed_seconds=round(elapsed, 1),
                  limit_seconds=self.limit_seconds, epoch=self.clock(), reason=exc.reason[:2000])
        return p.STOP_REFUSAL_NOTE.format(elapsed=int(elapsed), limit=self.limit_seconds)

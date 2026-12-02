"""Which provider a role's requests go to, and the Actor's effort.

Our own runs send the Verifier to Haiku and everything else to Luna. The original runs its Actor on one model and its
Verifier and Curriculum on another, so here the Curriculum goes to Haiku as well (protocol.PROVIDER). The Actor, and
the same Actor writing its memory, run on Luna at the block's one effort.

Everything else is the sending layer our own runs use (opus_hard_screen_v7_20261104.cpa_refusal and what it builds
on): CPA refusals waited out, a stalled stream ended, an unknown request never resent, an oversized observation
trimmed, the Verifier's reply cap. The one thing left out is our stop tool: the original's Actor has none, in practice
or in an exam, so no Luna request of a block carries it (user, 2026-11-09: exams follow the original).
"""
from pathlib import Path

from model_providers_v2 import responses
from opus_hard_screen_v7_20261104.cpa_refusal import KnownIncompleteAssessment, Luna as FrozenLuna, ROUTE, actor_turn
from opus_hybrid_calibration_20261102.transport import Haiku as LiveHaiku, Hybrid as LiveHybrid
from rsiagent_return_v3.records import event
from rsiagent_return_v3.transport import InfrastructureFailure
from rsi_share_v33 import protocol as shared
from . import protocol as p


def provider_of(model):
    """'luna' or 'haiku' for a role alias; anything else is refused (no model fallback)."""
    role = model[4:] if isinstance(model, str) and model.startswith('rsi/') else None
    if role not in p.PROVIDER or role not in shared.ROLE_KIND:
        raise InfrastructureFailure('Unrecognized role; no model fallback')
    return p.PROVIDER[role]


class Luna(FrozenLuna):
    """Our runs' CPA client with one effort for every request of the block and without the stop tool."""
    def __init__(self, *, effort, recoveries=None, **kwargs):
        super().__init__(**kwargs)
        self.effort, self.recovery_log = p.effort_check(effort), recoveries

    def body(self, system, items, tools=None, *, cache_key=None):
        out = super().body(system, items, tools, cache_key=cache_key)
        out['reasoning']['effort'] = self.effort
        return out

    def recovery_note(self, route):
        return p.EXAM_RECOVERY_NOTE

    def recover(self, exc, route):
        """The frozen client's rule (one corrective turn per position, only for a reply without any tool call); the
        record names the note this client sends."""
        granted = super().recover(exc, route)
        if granted and self.recovery_log is not None:
            event(Path(self.recovery_log), 'luna_recovery', request_id=exc.request_id, position=route['position'],
                  lane=route.get('lane'), note=self.recovery_note(route))
        return granted

    def generate(self, **kwargs):
        """The frozen client's turn with the tools the framework offers and nothing added.

        An exam reply that ends incomplete without any tool call still earns its position's one corrective turn, as
        in our own runs; the note names the two tools there are.
        """
        route = dict(ROUTE.get() or {})
        exam = actor_turn(route, kwargs.get('tools'))
        self.fit(kwargs, route)
        while True:
            try:
                return self.refusing(**kwargs)
            except KnownIncompleteAssessment as exc:
                if not exam or not self.recover(exc, route):
                    raise
                kwargs['items'] = list(kwargs['items']) + [responses.message('user', self.recovery_note(route))]


class Haiku(LiveHaiku):
    """The live round's Haiku backend for the two roles the original gives its second model."""
    def role_kind(self, model, system):
        if provider_of(model) != 'haiku':
            raise InfrastructureFailure('Haiku serves the Verifier and the Curriculum only')
        from core.actor import SUMMARIZER_SYSTEM
        role = model[4:]
        return role, None if system == SUMMARIZER_SYSTEM else shared.ROLE_KIND[role]


class Routed(LiveHybrid):
    """One position's or phase's backend: a request goes to the provider of its role."""
    def __init__(self, output, **kwargs):
        super().__init__(output, **kwargs)
        self.verifier.__class__ = Haiku          # no request has been made; same state, one more role accepted

    def chat(self, *args, **kwargs):
        if self.fatal.is_set() or self.halted.is_set():
            raise InfrastructureFailure('Hybrid lane stopped')
        model = kwargs.get('model', args[0] if args else '')
        target = self.verifier if provider_of(model) == 'haiku' else self.actor
        try:
            return target.chat(*args, **kwargs)
        except BaseException:
            self.fatal.set()
            self.request_drain()
            raise

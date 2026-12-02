"""Add experience after the native action-contract rewrite. Old frozen run is unchanged."""
from rsi_share_v33.transport import Backend
from opus_transfer_live_20261102.mechanism import CURRENT


class CorrectedBackend(Backend):
    def wire_text(self, system, user, kind):
        wire_system, wire_user=super().wire_text(system,user,kind)
        delivery=CURRENT.get()
        if delivery is not None and kind in ('actor','actor_ask'):
            wire_user=delivery.inject(wire_user)
        return wire_system,wire_user

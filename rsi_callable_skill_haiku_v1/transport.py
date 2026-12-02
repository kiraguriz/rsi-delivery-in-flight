"""Reuse the exact Actor boundary, callable tools and peer catalog of skill v18."""
import hashlib

from claude_platform_v1.backend import Backend as NativeBackend, request_scope
from rsi_callable_skill_v18 import native
from rsi_callable_skill_v18.library import notice_text
from rsi_callable_skill_v18.runtime import actor_context, current_actor
from rsiagent_return_v3.transport import InfrastructureFailure


class Backend(NativeBackend):
    line = 'codex'

    def actor_boundary(self, model, system):
        active = current_actor.get()
        return (active is not None and model == 'provider/target'
                and active['actor_system'] is not None and system == active['actor_system'])

    def role_kind(self, model, system):
        if not model.startswith('provider/'):
            raise InfrastructureFailure('Codex route requires its provider/* role alias')
        return model[9:], native.kind(self, model, system)

    def wire_text(self, system, user, kind):
        return native.system_prompt(system, kind), native.observation(user, kind)

    def chat(self, model, system, user, **kwargs):
        durable = kwargs.pop('_durable_user', user)
        active, catalog = current_actor.get(), None
        if self.actor_boundary(model, system):
            library = active['library']
            with library.lock:
                if library.revision != active['last_revision']:
                    candidate = library.delta(active['owner'], active['last_revision'])
                    if candidate['items']:
                        catalog = candidate
                        user += notice_text(catalog)
        result = super().chat(model=model, system=system, user=user, _durable_user=durable, **kwargs)
        if catalog:
            expected, wire = notice_text(catalog), self.last_wire_user.get()
            if expected not in wire:
                self.signal_failure('catalog_notice_missing_from_native_wire', position=active['owner'])
                raise InfrastructureFailure('Peer catalog absent from actual native request')
            library.emit('catalog_notice', owner=active['owner'], revision=catalog['revision'],
                versions=[x['version'] for x in catalog['items']], peer_versions=[x['version'] for x in catalog['items']],
                owner_inflight=active['owner'] in library.active, request_id=self.last_request_id.get(),
                actor_system_verified=True, wire_notice_sha256=hashlib.sha256(expected.encode()).hexdigest(),
                wire_current_sha256=hashlib.sha256(wire.encode()).hexdigest(), notice_payload=catalog)
            active['last_revision'] = catalog['revision']
        return result


def configure(cfg):
    cfg.model = 'provider/target'
    cfg.verifier_model = 'provider/verifier'
    cfg.reasoning_effort = 'high'
    cfg.max_tokens = cfg.verifier_max_tokens = 128000
    cfg.history_keep_pairs = 0
    return cfg

"""Keep the Opus rsi/* role ABI and its framework-owned prompt transformation."""
from claude_platform_v1.backend import Backend as NativeBackend, request_scope
from rsi_share_v15 import framework_patch, protocol
from rsi_share_v15.transport import _framework_text
from rsiagent_return_v3.transport import InfrastructureFailure


class Backend(NativeBackend):
    line = 'opus'

    def role_kind(self, model, system):
        if not model.startswith('rsi/'):
            raise InfrastructureFailure('Opus route requires its rsi/* role alias')
        role = model[4:]
        from core.actor import SUMMARIZER_SYSTEM
        if system == SUMMARIZER_SYSTEM:
            return role, None
        if role not in protocol.ROLE_KIND:
            raise InfrastructureFailure('Unknown Opus framework role')
        return role, protocol.ROLE_KIND[role]

    def wire_text(self, system, user, kind):
        return framework_patch.tool_system(system, kind), framework_patch.tool_user(user, kind)

    def durable_user(self, user, supplied):
        raw = _framework_text.get()
        return supplied if supplied is not None else (raw if isinstance(raw, str) and user.startswith(raw) else user)


def configure(cfg):
    cfg.model = 'rsi/target'
    cfg.verifier_model = 'rsi/verifier'
    cfg.reasoning_effort = 'high'
    cfg.max_tokens = cfg.verifier_max_tokens = 128000
    cfg.history_keep_pairs = 0
    return cfg

"""Previously calibrated CPA client summaries, with the v17 role boundary."""
import contextlib
import contextvars
import json
from pathlib import Path

from cpa_platform_v2.backend import Backend as CPA
from claude_platform_v1.backend import request_scope
from rsi_share_v17 import framework_patch, protocol as old_protocol
from rsiagent_return_v3.transport import InfrastructureFailure
from .client import Client, CPAError
from . import protocol

CURRENT = contextvars.ContextVar('budget_cpa_backend', default=None)


class Backend(CPA):
    line = 'opus'

    def __init__(self, output, *, client=None, **kwargs):
        client = client or Client(output=output, line=self.line, profile=protocol.PROFILE_PATH,
            **{k: kwargs[k] for k in ('run_id','budget_usd','max_requests','max_tokens','max_seconds')})
        super().__init__(output, client=client, **kwargs)

    def role_kind(self, model, system):
        if not model.startswith('rsi/'):
            raise InfrastructureFailure('Expected the frozen rsi/* role ABI')
        role = model[4:]
        from core.actor import SUMMARIZER_SYSTEM
        return role, None if system == SUMMARIZER_SYSTEM else old_protocol.ROLE_KIND[role]

    def wire_text(self, system, user, kind):
        return framework_patch.tool_system(system, kind), framework_patch.tool_user(user, kind)


def dispatch(**kwargs):
    backend = CURRENT.get()
    if backend is None:
        raise InfrastructureFailure('Model call outside a registered position')
    return backend.chat(**kwargs)


@contextlib.contextmanager
def position(backend, position_id, seed):
    token = CURRENT.set(backend)
    try:
        with request_scope('phase3', position_id, seed):
            yield
    finally:
        CURRENT.reset(token)

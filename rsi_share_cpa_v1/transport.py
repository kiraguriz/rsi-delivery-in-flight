"""Reuse the reviewed Opus role/prompt boundary, replace only the transport."""
from cpa_platform_v1.backend import Backend as CPABackend, request_scope
from rsi_share_haiku_v1.transport import Backend as OpusBoundary, configure


class Backend(OpusBoundary, CPABackend):
    pass

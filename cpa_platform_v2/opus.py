"""Opus CPA successor retaining its existing role/prompt boundary."""
from cpa_platform_v2.backend import Backend as CPABackend, request_scope
from rsi_share_haiku_v1.transport import Backend as OpusBoundary, configure


class Backend(OpusBoundary, CPABackend):
    pass


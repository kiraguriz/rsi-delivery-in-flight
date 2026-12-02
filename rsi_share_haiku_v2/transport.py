"""Opus Haiku route plus native on-demand compaction; v1 freeze remains intact."""
from claude_platform_v2.backend import CompactMixin
from rsi_share_haiku_v1.transport import Backend as BaseBackend, configure, request_scope


class Backend(CompactMixin, BaseBackend):
    pass

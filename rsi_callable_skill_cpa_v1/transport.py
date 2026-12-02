"""Keep the exact skill Actor/catalog boundary and existing native tool ABI."""
from cpa_platform_v1.backend import Backend as CPABackend, request_scope
from rsi_callable_skill_haiku_v1.transport import Backend as SkillBoundary, configure, actor_context


class Backend(SkillBoundary, CPABackend):
    pass

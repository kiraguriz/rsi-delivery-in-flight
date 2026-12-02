"""Skill CPA successor retaining exact Actor and peer-card boundaries."""
from cpa_platform_v2.backend import Backend as CPABackend, request_scope
from rsi_callable_skill_haiku_v1.transport import Backend as SkillBoundary, configure, actor_context


class Backend(SkillBoundary, CPABackend):
    pass


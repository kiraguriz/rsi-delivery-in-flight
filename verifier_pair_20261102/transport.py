"""Role-restricted native bridges with the same public verifier contract."""
from claude_platform_v1.backend import Backend as ClaudeBackend, digest
from claude_platform_v1.client import ClaudeClient
from cpa_platform_v2.backend import Backend as CPABackend
from cpa_platform_v2.client import estimate
from rsi_callable_skill_v22.transport import Client as CPAClient
from rsi_callable_skill_v18 import native
from rsi_share_v17 import framework_patch
from rsiagent_return_v3.records import event
from rsiagent_return_v3.transport import InfrastructureFailure


class ContextBoundary(InfrastructureFailure):
    pass


class GuardedHaikuClient(ClaudeClient):
    def __init__(self, *, guard, **kwargs):
        self.guard = guard
        super().__init__(**kwargs)

    def _request(self, path, body, **kwargs):
        self.guard()  # Also before generation after a token-count HTTP call.
        if hasattr(self, 'public_output'):
            public = {k:body[k] for k in ('model','system','tools','tool_choice','thinking',
                      'output_config','max_tokens','stream','service_tier') if k in body}
            public['messages'] = []
            for message in body.get('messages',[]):
                content = message['content']
                if isinstance(content,list):
                    content = [part for part in content if part.get('type') in
                               ('text','tool_use','tool_result')]
                public['messages'].append(dict(role=message['role'],content=content))
            event(self.public_output/'PUBLIC_HTTP.jsonl','http_attempt',endpoint=path,
                  body=public,private_reasoning_included=False)
        return super()._request(path, body, **kwargs)


class GuardedLunaClient(CPAClient):
    def __init__(self, *, guard, **kwargs):
        self.guard = guard
        super().__init__(guard=guard, **kwargs)

    def generate(self, **kwargs):
        self.guard()
        return super().generate(**kwargs)


class CommonVerifier:
    line = 'codex'

    def actor_boundary(self, model, system):
        return False

    def role_kind(self, model, system):
        kind = native.kind(self, model, system)
        if model != 'provider/verifier' or kind != 'agentic_verifier':
            raise InfrastructureFailure('This calibration admits only the original agentic Verifier role')
        return 'verifier', kind

    def wire_text(self, system, user, kind):
        result = (framework_patch.tool_system(system, kind), framework_patch.tool_user(user, kind))
        event(self.output/'PUBLIC_PROMPTS.jsonl', 'public_contract', system=result[0], user=result[1],
              system_sha256=digest(result[0]), user_sha256=digest(result[1]),
              tool_kind=kind, private_reasoning_included=False)
        return result


class HaikuVerifierBackend(CommonVerifier, ClaudeBackend):
    """Inject an existing account client; no Actor policy or model fallback."""


class LunaVerifierBackend(CommonVerifier, CPABackend):
    def _summarize(self, state, system, messages, tools):
        # A summary would change what is being compared. Both arms retain their
        # complete native history; hitting this boundary is an unresolved cell.
        if estimate(self.client.body(system, messages, tools)) > self.threshold:
            raise ContextBoundary('Calibration input boundary; no summary or replay')
        return messages

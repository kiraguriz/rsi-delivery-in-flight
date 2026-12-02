"""Position-scoped CPA bridge and public evidence at the final POST boundary.

The shared CPA client owns accounting, summaries and private canonical history.
This successor does not patch it, expose private reasoning or add retries.
Skills use the ordinary native ``program`` action and the runner's direct
command interceptor; no additional publication/catalog mechanism is installed.
"""
import contextlib
import contextvars
import copy
import hashlib
import json
from pathlib import Path
import uuid

from cpa_platform_v2.backend import Backend as CPABackend
from cpa_platform_v2.client import Client as CPAClient, DEFAULT_PROFILE, CPAError
from claude_platform_v1.backend import request_scope
from model_providers_v2.http import Client as HTTPClient
from model_providers_v2.responses import TERMINAL_EVENTS
from model_providers_v2.profile import load_key
from rsi_callable_skill_v18 import native
from rsi_callable_skill_v18.protocol import safety_identifier
from rsi_share_v17 import framework_patch
from rsiagent_return_v3.records import claim, event
from rsiagent_return_v3.transport import InfrastructureFailure, _scope

CURRENT = contextvars.ContextVar('skill19_position_backend', default=None)
ACTOR = contextvars.ContextVar('skill19_actor_system', default=None)
WIRE_CALL = contextvars.ContextVar('skill19_wire_call', default=None)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    allow_nan=False).encode()).hexdigest()


def public_body(body):
    """Only public input items; opaque state is omitted, never unpacked."""
    keep = ('model', 'instructions', 'tools', 'tool_choice', 'parallel_tool_calls',
            'stream', 'store', 'prompt_cache_key', 'safety_identifier')
    result = {key: copy.deepcopy(body[key]) for key in keep if key in body}
    result['input'] = [copy.deepcopy(item) for item in body.get('input', [])
                       if item.get('type') in ('message', 'function_call', 'function_call_output')]
    return result


def terminal_metadata(response):
    """Read only public terminal fields, never output/thinking/encrypted data."""
    result = {}
    for key in ('id', 'model', 'status'):
        value = response.get(key)
        if isinstance(value, str):
            result['terminal_'+key] = value[:200]
    details = response.get('incomplete_details')
    if isinstance(details, dict) and isinstance(details.get('reason'), str):
        result['incomplete_details'] = {'reason': details['reason'][:200]}
    error = response.get('error')
    if isinstance(error, dict):
        result['terminal_error'] = {key: error[key][:200] for key in ('code', 'type')
                                    if isinstance(error.get(key), str)}
    return result


class TerminalStream:
    def __init__(self, base, current):
        self.base, self.current = base, current

    def __getattr__(self, name):
        return getattr(self.base, name)

    def events(self):
        for item in self.base.events():
            if item.get('type') in TERMINAL_EVENTS and isinstance(item.get('response'), dict):
                metadata = terminal_metadata(item['response'])
                self.current['terminal_metadata'] = metadata
                claim(Path(self.current['path']).with_name('PUBLIC_TERMINAL.json'), metadata)
            yield item


class TerminalLedger:
    """Enrich the ordinary single settlement with safe final event metadata."""
    def __init__(self, base):
        self.base = base

    def __getattr__(self, name):
        return getattr(self.base, name)

    def finish(self, request_id, state, receipt, **kwargs):
        call = WIRE_CALL.get()
        if call:
            receipt.update(call.get('terminal_metadata', {}))
            if call.get('path'):
                receipt.update(public_wire_path=call['path'],
                               wire_body_sha256=call['body_sha256'])
        return self.base.finish(request_id, state, receipt, **kwargs)


class PublicHTTP:
    """Record the body passed to the HTTP client's real call, not a preview."""
    def __init__(self, output, profile, base=None):
        self.output, self.profile, self.base = Path(output), profile, base

    def call(self, method, path, body=None, **kwargs):
        if method != 'POST' or path != '/responses' or not isinstance(body, dict):
            raise InfrastructureFailure('CPA successor permits only foreground Responses POST')
        current = WIRE_CALL.get()
        if current is None:
            raise InfrastructureFailure('HTTP call outside an accounted generation')
        if current.get('path'):
            raise InfrastructureFailure('Multiple HTTP attempts are forbidden')
        body = copy.deepcopy(body)
        if body.get('safety_identifier') not in (None, safety_identifier()):
            raise InfrastructureFailure('The fixed skill safety identifier changed')
        body['safety_identifier'] = safety_identifier()
        phase, position_id, seed = _scope.get()
        path_out = self.output/'wire'/current['id']/'PUBLIC_REQUEST.json'
        record = dict(schema='skill19-public-http-wire/1', phase=phase,
                      position=position_id, operation=current['operation'],
                      method=method, endpoint=path, body_sha256=_digest(body),
                      public_body=public_body(body), private_reasoning_included=False,
                      attempted=True, delivery_requires_completed_receipt=True)
        # Secret lookup happens only when an actual request is about to be sent.
        # Authentication headers never enter this evidence surface.
        base = self.base or HTTPClient(self.profile.base_url, load_key(self.profile))
        claim(path_out, record)
        current['path'] = str(path_out)
        current['body_sha256'] = record['body_sha256']
        stream = base.call(method, path, body, **kwargs)
        return TerminalStream(stream, current) if hasattr(stream, 'events') else stream


class Client(CPAClient):
    def __init__(self, *, output, guard=lambda: None, **kwargs):
        self.guard = guard
        original_deadline = None
        from .protocol import RUN_ID
        if kwargs.get('run_id') == RUN_ID:
            from .budget import continuation_limits, original_clock
            original_deadline = original_clock()['work_deadline']
            kwargs.update(continuation_limits(kwargs.get('ledger_path')))
            kwargs['max_seconds'] = min(kwargs['max_seconds'], original_deadline-__import__('time').time())
            if kwargs['max_seconds'] <= 0:
                raise InfrastructureFailure('Original campaign deadline already passed')
        super().__init__(**kwargs)
        if original_deadline is not None:
            self.deadline = min(self.deadline, original_deadline)
        self.ledger = TerminalLedger(self.ledger)
        self.http = PublicHTTP(output, self.profile, self.http)

    def generate(self, **kwargs):
        # A single chat may first summarize and then generate. Check separately
        # before EACH shared client invocation can reserve a new request.
        self.guard()
        call = dict(id=uuid.uuid4().hex, operation=kwargs.get('operation', 'generation'))
        token = WIRE_CALL.set(call)
        try:
            result = super().generate(**kwargs)
            if not call.get('path'):
                raise InfrastructureFailure('Completed CPA result has no HTTP wire record')
            result.receipt.update(public_wire_path=call['path'],
                                  wire_body_sha256=call['body_sha256'])
            return result
        finally:
            WIRE_CALL.reset(token)


class Backend(CPABackend):
    line = 'codex'

    def __init__(self, output, *, run_id, budget_usd, max_requests, max_tokens,
                 max_seconds, guard=lambda: None, lane='run', profile=DEFAULT_PROFILE,
                 client=None, summary_threshold=None, ledger_path=None, http=None):
        limits = dict(run_id=run_id, budget_usd=budget_usd, max_requests=max_requests,
                      max_tokens=max_tokens, max_seconds=max_seconds)
        client = client or Client(output=output, line=self.line, profile=profile,
                                  ledger_path=ledger_path, http=http, guard=guard, **limits)
        super().__init__(output, client=client, guard=guard, lane=lane,
                         summary_threshold=summary_threshold, **limits)
        self.required_actor_markers = ()
        self._opening_delivery_verified = False

    def actor_boundary(self, model, system):
        active = ACTOR.get()
        return active is not None and (model, system) == active

    def role_kind(self, model, system):
        if not model.startswith('provider/'):
            raise InfrastructureFailure('Codex route requires provider/* roles')
        if model not in ('provider/target', 'provider/verifier', 'provider/source',
                         'provider/writer', 'provider/receiver', 'provider/meta'):
            raise InfrastructureFailure('Unknown provider role')
        return model[9:], native.kind(self, model, system)

    def wire_text(self, system, user, kind):
        return framework_patch.tool_system(system, kind), framework_patch.tool_user(user, kind)

    def _record(self, result, **extra):
        super()._record(result, **extra)
        wire_path = result.receipt.get('public_wire_path')
        if not wire_path:
            raise InfrastructureFailure('No final POST evidence for completed CPA result')
        event(self.output/'PUBLIC_WIRE.jsonl', 'completed_request',
              request_id=result.request_id, public_wire_path=wire_path,
              body_sha256=result.receipt['wire_body_sha256'],
              operation=result.receipt.get('operation'),
              phase=_scope.get()[0], position=_scope.get()[1])
        required = self.required_actor_markers
        if (required and not self._opening_delivery_verified
                and extra.get('framework_role') == 'target'
                and extra.get('native_tool_kind') == 'actor_ask'):
            if not isinstance(required, tuple) or not all(isinstance(value, str) and value for value in required):
                raise InfrastructureFailure('Invalid required public Actor markers')
            path = Path(wire_path)
            if path.is_symlink() or not path.resolve().is_relative_to((self.output/'wire').resolve()):
                raise InfrastructureFailure('Actor delivery proof must use its actual public POST record')
            wire = json.loads(path.read_text())
            if wire.get('body_sha256') != result.receipt['wire_body_sha256']:
                raise InfrastructureFailure('Actor public wire identity changed')
            texts = []
            for item in wire.get('public_body', {}).get('input', []):
                value = item.get('output') if item.get('type') == 'function_call_output' else item.get('content')
                if isinstance(value, str):
                    texts.append(value)
                elif isinstance(value, list):
                    texts += [part['text'] for part in value if isinstance(part, dict)
                              and part.get('type') in ('input_text', 'output_text') and isinstance(part.get('text'), str)]
            # All markers must occur in one delivered public observation/card,
            # not be assembled from unrelated historical fragments.
            if not any(all(marker in text for marker in required) for text in texts):
                raise InfrastructureFailure('Required opening card absent from actual Actor POST; action withheld')
            claim(self.output/'OPENING_DELIVERY_PROOF.json', dict(request_id=result.request_id,
                public_wire_path=wire_path, wire_body_sha256=result.receipt['wire_body_sha256'],
                markers=list(required), framework_role='target', native_tool_kind='actor_ask',
                actual_post_verified=True, before_action_execution=True, private_reasoning_included=False))
            self._opening_delivery_verified = True

    def install(self):
        from rsiagent_return_v3.bootstrap import activate
        activate()
        from llm.client import install_transport
        install_transport(dispatch)


def configure(cfg):
    cfg.model = 'provider/target'
    cfg.verifier_model = 'provider/verifier'
    cfg.reasoning_effort = 'high'
    cfg.max_tokens = cfg.verifier_max_tokens = 128000
    cfg.history_keep_pairs = 0
    return cfg


def dispatch(**kwargs):
    backend = CURRENT.get()
    if backend is None:
        raise InfrastructureFailure('Model call outside a registered position')
    return backend.chat(**kwargs)


@contextlib.contextmanager
def position(backend, position_id, seed=0, *, phase='receiver'):
    token = CURRENT.set(backend)
    try:
        with request_scope(phase, position_id, seed):
            yield
    finally:
        CURRENT.reset(token)


@contextlib.contextmanager
def actor_context(actor_system, *, model='provider/target'):
    token = ACTOR.set((model, actor_system))
    try:
        yield
    finally:
        ACTOR.reset(token)

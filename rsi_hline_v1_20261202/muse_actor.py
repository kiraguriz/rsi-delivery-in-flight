"""Muse Messages transport for H-line actors and writers, sharing admission with the original Haiku verifier."""
import copy
import json
import math
from pathlib import Path
import sqlite3
import threading
import time

from claude_platform_v1.accounting import BudgetError
from claude_platform_v1.backend import Backend as NativeBackend, digest
from claude_platform_v1.client import ClaudeError, native_tools
from claude_platform_v2.client import ClaudeClient
from haiku_cache_v1_20261110 import Cached
from luna_auto_reply_v1_20261113 import for_framework
from model_providers_v2.native_tools import definitions, terminal_ack
from rsi_share_v33.native_decode import decode
from muse_platform_v1_20261118 import client as platform
from opus_transfer_hybrid_20261102.budget import ACTIVE_REQUEST, CombinedBudget, LedgerProxy
from opus_transfer_hybrid_20261102.recording import RecordedOpener
from opus_transfer_live_20261102.mechanism import CURRENT
from rsi_cline_v3_20261124 import muse_error_resend
from rsi_cline_v3_20261124.muse import Recorder
from rsi_ladder_v1_20261109 import runtime as shared
from rsi_original_v1_20261109 import routing
from rsi_ours_v1_20261109 import protocol as ours
from rsi_share_v33 import framework_patch, lanes, protocol
from rsi_share_v33.client import ROUTE, estimate, private_claim
from rsiagent_return_v3.records import claim, event, utc
from rsiagent_return_v3.transport import InfrastructureFailure, _scope

from . import budget

OUTPUT_CAP = 128_000
COMPACT_AT = 244_800  # The actor profile's client_summary threshold, in estimated input units.


class MuseEnding(ClaudeError):
    """A Muse outcome distinct from a Haiku exception, including through framework wrappers."""


def ending(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, MuseEnding):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


class Client(muse_error_resend.Resending, Cached, platform.MuseClient):
    def _body(self, *args):
        body = super()._body(*args)
        role = (ROUTE.get() or {}).get('framework_role')
        body['output_config']['effort'] = ours.WRITER_EFFORT if role == 'writer' else self.effort
        return body

    def generate(self, **kwargs):
        try:
            result = super().generate(**kwargs)
        except ClaudeError as exc:
            outcome = 'unknown' if exc.outcome == 'invalid_token_count' else exc.outcome
            raise MuseEnding(outcome, exc.request_id, exc.status) from exc
        if result.message.get('model') != 'muse-ember-1.0':
            raise MuseEnding('unexpected_model', result.request_id)
        if not result.receipt.get('cost'):
            raise InfrastructureFailure('Incomplete Muse usage; reservation retained')
        if result.message.get('stop_reason') not in ('end_turn', 'tool_use'):
            raise MuseEnding('incomplete_reply', result.request_id)
        return result


class WriterRecorder(Recorder):
    def open(self, request, timeout):
        from .writer import wire_check
        check = wire_check.get()
        if check and check():
            # The transport has reserved, but the opener has not dispatched anything.
            provider, rid = ACTIVE_REQUEST.get()
            if provider != 'muse':
                raise RuntimeError('Wrong writer reservation')
            self.ledger.finish(rid, 'rejected', dict(operation=request.full_url.rsplit('/v1', 1)[-1],
                               outcome='writer_deadline_before_send'), usd=0., tokens=0)
            raise ClaudeError('not_sent', rid)
        return super().open(request, timeout)


class Budget(CombinedBudget):
    """The shared reserve/snapshot algorithm with both real provider names in its durable binding."""
    def __init__(self, paths, run_id, output, *, budget_usd, max_requests, max_tokens,
                 deadline, api_cap=6, guard=lambda: None, clock=time.time):
        if (set(paths) != {'haiku', 'muse'} or len({Path(x).resolve() for x in paths.values()}) != 2
                or not run_id or api_cap != 6 or not math.isfinite(budget_usd) or budget_usd <= 0
                or type(max_requests) is not int or max_requests < 1
                or type(max_tokens) is not int or max_tokens < 1 or not math.isfinite(deadline)):
            raise ValueError('Two distinct provider ledgers and finite combined limits are required')
        self.paths = {k: Path(v) for k, v in paths.items()}
        self.run_id, self.output, self.clock, self.guard = run_id, Path(output), clock, guard
        self.cash, self.requests, self.tokens = budget_usd, max_requests, max_tokens
        self.deadline, self.api_cap = deadline, api_cap
        self.output.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.output / 'CROSS_PROVIDER_ADMISSION.lock'
        self.mutex = threading.RLock()
        # Provider registration occurs a few milliseconds later than the caller's
        # clock. Persist the exact earlier deadline so a restart cannot regain it.
        binding = dict(run_id=run_id, paths={k: str(v.resolve()) for k, v in self.paths.items()},
                       budget_usd=budget_usd, max_requests=max_requests, max_tokens=max_tokens,
                       api_cap=api_cap)
        with self.locked():
            path = self.output / 'COMBINED_LIMITS.json'
            if path.exists():
                prior = json.loads(path.read_text())
                if {k: prior.get(k) for k in binding} != binding:
                    raise BudgetError('Combined budget identity/limits changed; use a new run')
                self.deadline = min(deadline, prior['deadline'])
            else:
                private_claim(path, dict(binding, deadline=deadline))

    def reserve(self, provider, ledger, run_id, operation, usd, tokens):
        while True:
            try:
                return super().reserve(provider, ledger, run_id, operation, usd, tokens)
            except BudgetError as exc:
                # The trial Haiku pool is smaller than four concurrent full reservations.
                # Only wait on this run's actual outstanding sends. A permanent shortfall stops the leg.
                if str(exc) not in ('Cash budget cannot admit this request including in-flight/unknown risk',
                                    'Shared request lanes are occupied; retry admission after a request settles'):
                    raise
                with sqlite3.connect(ledger.path.as_uri() + '?mode=ro', uri=True) as db:
                    pending = db.execute("SELECT 1 FROM calls WHERE run_id=? AND state='pending' LIMIT 1",
                                         (run_id,)).fetchone()
                if not pending:
                    # It may have settled since the failed transaction.
                    return super().reserve(provider, ledger, run_id, operation, usd, tokens)
                time.sleep(.05)


def clients(output, *, effort, limit_seconds, run_id, limits, deadline, caps, guard=lambda: None,
            ledger_paths=None, muse_opener=None, haiku_opener=None, clock=time.time, sleep=time.sleep):
    from rsi_ladder_v2_20261110 import runner as ladder
    from opus_git_stagger_v1_20261103 import verifier_cap
    import haiku_error_resend_v1_20261113 as haiku_resend

    paths = budget.LEDGERS if ledger_paths is None else ledger_paths
    if set(paths) != {'muse', 'haiku'} or effort not in ('low', 'medium', 'high', 'xhigh', 'max'):
        raise ValueError('Expected Muse and Haiku ledgers and a supported Muse effort')
    root = Path(output)
    params = dict(run_id=run_id, line='opus', **limits, max_seconds=deadline-clock(), clock=clock)
    actor = Client(config=budget.MUSE_CONFIG, ledger_path=paths['muse'], opener=muse_opener, sleep=sleep,
                   **dict(params, budget_usd=min(params['budget_usd'], caps['muse'])))
    actor.ledger.budget = dict(actor.ledger.budget, ceiling_usd=budget.MUSE_CEILING_USD)
    actor.effort, actor.log_root = effort, root
    actor.error_resend_log = root / 'MUSE_ERROR_RESENDS.jsonl'
    haiku = ClaudeClient(config=budget.HAIKU_CONFIG, ledger_path=paths['haiku'], opener=haiku_opener,
                         **dict(params, budget_usd=min(params['budget_usd'], caps['haiku'])))
    haiku.ledger.budget = dict(haiku.ledger.budget, ceiling_usd=budget.HAIKU_CEILING_USD)
    combined = Budget(paths, run_id, root, **limits, deadline=min(deadline, actor.deadline, haiku.deadline),
                      guard=guard, clock=clock)
    actor.ledger = LedgerProxy(actor.ledger, 'muse', combined, root / 'muse')
    actor.opener = WriterRecorder(actor.opener, root / 'muse')
    actor.opener.ledger = actor.ledger
    haiku.ledger = LedgerProxy(haiku.ledger, 'haiku', combined, root / 'haiku')
    haiku.opener = RecordedOpener(haiku.opener, root / 'haiku')
    verifier_cap.adopt(haiku, root / 'CAP_TRUNCATIONS.jsonl')
    ladder.adopt(haiku)
    ladder.closed(haiku)
    ladder.original_output(haiku)
    haiku_resend.adopt(haiku, root / 'HAIKU_ERROR_RESENDS.jsonl')
    return actor, haiku, combined


class Actor(NativeBackend):
    line = 'opus'

    def role_kind(self, model, system):
        from core.actor import SUMMARIZER_SYSTEM
        role = model.removeprefix('rsi/')
        if not model.startswith('rsi/') or role not in protocol.ROLE_KIND or model == 'rsi/verifier':
            raise InfrastructureFailure('Unexpected Muse actor role')
        return role, None if system == SUMMARIZER_SYSTEM else protocol.ROLE_KIND[role]

    def wire_text(self, system, user, kind):
        system, user = framework_patch.tool_system(system, kind), framework_patch.tool_user(user, kind)
        hook = CURRENT.get()
        if hook is not None and kind in ('actor', 'actor_ask'):
            user = hook.inject(user)
        event(self.output / 'PUBLIC_PROMPTS.jsonl', 'wire_prompt', kind_name=kind, system=system, user=user)
        return system, user

    durable_user = shared.hybrid.HaikuVerifier.durable_user

    def chat(self, model, system, user, **kwargs):
        phase, position, _ = _scope.get()
        route = dict(lane=self.lane, framework_role=model[4:], position=position, phase=phase)
        token = ROUTE.set(route)
        try:
            return self.native_turn(model, system, user, **kwargs)
        finally:
            ROUTE.reset(token)

    def compact(self, model, system, *, history):
        self.guard()
        event(self.client.log_root / 'COMPACTIONS_SKIPPED.jsonl', 'history_kept',
              turns=len(history), **(ROUTE.get() or {}))

    def estimate_messages(self, messages):
        return estimate(messages)

    def native_turn(self, model, system, user, max_tokens=None, temperature=None, reasoning_effort=None,
                    history=None, image=None, top_p=None, _durable_user=None, json_object=False, **kwargs):
        self.guard()
        if self.fatal.is_set() or self.halted.is_set():
            raise InfrastructureFailure('Native transport stopped; no new request')
        if image or json_object or not isinstance(system, str) or not isinstance(user, str):
            raise InfrastructureFailure('This route requires plain framework text and native function actions')
        public = copy.deepcopy(history or [])
        if any(m.get('role') not in ('user', 'assistant') or not isinstance(m.get('content'), str)
               or m.get('_rsiagent_images') for m in public):
            raise InfrastructureFailure('Unsupported framework history')
        role, kind = self.role_kind(model, system)
        wire_system, wire_user = self.wire_text(system, user, kind)
        durable = self.durable_user(user, _durable_user)
        with self._turn(role, system):
            with self.lock:
                state = self._state(role, system, public)
            messages = copy.deepcopy(state['messages'])
            pending = state['call']
            if pending:
                if pending['terminal']:
                    messages.append(dict(role='user', content=[dict(type='tool_result',
                        tool_use_id=pending['id'], content=pending['ack'])]))
                    messages.append(dict(role='user', content=wire_user))
                else:
                    messages.append(dict(role='user', content=[dict(type='tool_result',
                        tool_use_id=pending['id'], content=wire_user)]))
            else:
                messages.append(dict(role='user', content=wire_user))
            state['pending'] = True
            self._save(state)
            with self.lock:
                self.chains[state['key']] = copy.deepcopy(state)
            try:
                tools = native_tools(definitions(kind)) if kind else None
                if estimate(self.client._body(messages, wire_system, tools)) > COMPACT_AT:
                    self.compact(model, system, history=public)
                result = self.client.generate(system=wire_system, messages=messages, tools=tools,
                                              max_output_tokens=self.output_cap)
                self.last_request_id.set(result.request_id)
                self.last_wire_user.set(wire_user)
                root = self.output / 'requests' / result.request_id
                claim(root / 'OUTCOME.json', dict(result.receipt, framework_role=role, native_tool_kind=kind,
                    phase=_scope.get()[0], position=_scope.get()[1],
                    framework_history_sha256=digest(public), native_request_sha256=digest([wire_system, messages])))
                if not result.receipt.get('cost'):
                    raise InfrastructureFailure('Known native response without complete accounting; not executed')
                stop = result.message['stop_reason']
                if (result.message.get('stop_details') or {}).get('type') == 'refusal':
                    raise MuseEnding('refusal', result.request_id)
                function = None
                if kind and stop == 'end_turn':
                    if any(item['type'] not in ('text', 'thinking', 'redacted_thinking')
                           for item in result.message['content']):
                        raise InfrastructureFailure('Unexpected block in Muse end_turn')
                    returned, call = for_framework(result.text), None
                    event(self.client.log_root / 'MUSE_WITHOUT_TOOL_CALL.jsonl', 'reply_without_tool_call',
                          request_id=result.request_id, **ROUTE.get())
                elif kind:
                    decoded = decode(result.function_output(), kind)
                    returned, function = decoded.action_json, decoded.name
                    call = dict(id=decoded.call_id, terminal=decoded.terminal,
                                ack=terminal_ack(decoded)['output'] if decoded.terminal else None)
                else:
                    if result.message['stop_reason'] != 'end_turn':
                        raise InfrastructureFailure('Incomplete native text response')
                    returned, call = result.text, None
                state.update(pending=False, messages=messages + [result.assistant_message()], call=call,
                             history=public + [dict(role='user', content=durable),
                                               dict(role='assistant', content=returned)])
                self._save(state)
                with self.lock:
                    self.chains[state['key']] = state
                event(self.output / 'EVENTS.jsonl', 'framework_action', request_id=result.request_id,
                      role=role, tool_kind=kind, function=function)
                return returned
            except BaseException:
                state.update(pending=False, failed=True)
                self._save(state)
                with self.lock:
                    self.chains[state['key']] = state
                self.fatal.set()
                raise


class Hybrid(routing.Routed):
    def __init__(self, root, actor, haiku, **params):
        from rsi_ladder_v1_20261109.protocol import VERIFIER_OUTPUT_CAP
        self.actor = Actor(root / 'muse', client=actor, output_cap=OUTPUT_CAP, **params)
        self.verifier = routing.Haiku(root / 'haiku', client=haiku, output_cap=VERIFIER_OUTPUT_CAP, **params)
        self.fatal, self.halted = threading.Event(), threading.Event()


class Runtime(shared.Runtime):
    def __init__(self, *args, clients, **kwargs):
        if clients is None:
            raise ValueError('H-line runtime requires explicitly supplied clients')
        super().__init__(*args, clients=clients, **kwargs)

    @property
    def muse(self):
        # The frozen owner assigns the first client to this legacy slot after zero-model preflight.
        return self.luna

    def backend(self, position):
        if self.muse is None or self.haiku is None:
            raise RuntimeError('Zero-model preflight has no model clients')
        with self.mutex:
            if position in self.position_backends:
                raise ValueError('Duplicate position lane')
            backend = Hybrid(self.root / 'positions' / position / 'transport', self.muse, self.haiku,
                             run_id=self.run_id, **self.limits, max_seconds=max(.001, self.deadline-time.time()),
                             guard=self.guard, lane=position)
            self.position_backends[position] = backend
            self.backends.append(backend)
        lane = lanes.Lane(position, backend.chat)
        lane.backend, lane.fatal = backend, backend.fatal
        return lane


def technical_gate(runtime):
    tool = dict(name='ready', description='Confirm the transport is ready.',
                input_schema=dict(type='object', properties={}, required=[], additionalProperties=False))
    token = ROUTE.set(dict(lane='technical-actor', position='technical-actor', phase='technical',
                           framework_role='target'))
    try:
        result = runtime.muse.generate(system='Call ready once.', messages=[dict(role='user', content='Proceed.')],
                                       tools=[tool], max_output_tokens=1024)
    finally:
        ROUTE.reset(token)
    if (len(result.tool_calls) != 1 or result.tool_calls[0]['name'] != 'ready'
            or result.tool_calls[0]['input'] != {} or result.receipt['effort'] != runtime.muse.effort):
        raise InfrastructureFailure('Muse actor tool gate failed')
    claim(runtime.root / 'technical' / 'EFFORT_GATE.json', dict(utc=utc(), passed=True,
          model=result.message['model'], requested_effort=result.receipt['effort'], request_id=result.request_id))

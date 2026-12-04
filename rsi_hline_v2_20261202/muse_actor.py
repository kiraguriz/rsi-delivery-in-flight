"""Muse Messages transport for H-line actors and writers, sharing admission with the original Haiku verifier."""
from contextlib import contextmanager
from contextvars import ContextVar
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
from haiku_cache_v1_20261110 import Cached, cached
from luna_auto_reply_v1_20261113 import for_framework
from model_providers_v2.native_tools import ToolProtocolError, definitions, terminal_ack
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

from . import budget, plan, screen_clock

OUTPUT_CAP = 128_000
COMPACT_AT = 244_800  # The actor profile's client_summary threshold, in estimated input units.
SCHEMA_MISMATCH = ('function argument fields do not match the schema',  # Exact native_tools._validate messages.
                   'function argument array does not match the schema',
                   'function argument string does not match the schema')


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


COUNT_CONTEXT = ContextVar('hline_count_context', default=None)
KNOWN_BLOCKS = {'text', 'thinking', 'redacted_thinking', 'tool_use', 'tool_result'}


def known_content(content):
    if isinstance(content, str):
        return True
    if not isinstance(content, list):
        return False
    return all(isinstance(block, dict) and block.get('type') in KNOWN_BLOCKS and
               (block['type'] != 'tool_result' or known_content(block.get('content', ''))) for block in content)


def count_decision(body, cfg, cap):
    # Cached._request applies these markers only to the generation. Preserve wire key order.
    final = cached(dict(body, max_tokens=cap, stream=True, service_tier=cfg['service_tier']))
    size = len(json.dumps(final, ensure_ascii=False, allow_nan=False).encode('utf-8'))
    limit = min(cfg['input_hard_cap'], cfg['context_window'] - cap)
    known = known_content(final['system']) and all(known_content(m['content']) for m in final['messages'])
    return size, known and size <= limit // 2


class Client(muse_error_resend.Resending, Cached, platform.MuseClient):
    def _body(self, *args):
        body = super()._body(*args)
        role = (ROUTE.get() or {}).get('framework_role')
        body['output_config']['effort'] = ours.WRITER_EFFORT if role == 'writer' else self.effort
        return body

    def _request(self, path, body, *, stream=False):
        context = COUNT_CONTEXT.get()
        if path == '/messages/count_tokens' and context is not None:
            size, skip = count_decision(body, self.cfg, context['cap'])
            event(self.log_root / 'COUNT_SKIPPED.jsonl', 'skipped' if skip else 'counted',
                  request_bytes=size, **(ROUTE.get() or {}))
            if skip:
                context['bound'] = size
                return size
        if path != '/messages' or not context or 'bound' not in context:
            return super()._request(path, body, stream=stream)
        token = ROUTE.set(dict(ROUTE.get() or {}, input_bound=context['bound']))
        try:
            result = super()._request(path, body, stream=stream)
            result.receipt['input_bound'] = context['bound']
            return result
        finally:
            ROUTE.reset(token)

    def generate(self, **kwargs):
        cap = kwargs.get('max_output_tokens')
        token = COUNT_CONTEXT.set(dict(cap=self.cfg['max_output_tokens'] if cap is None else cap))
        try:
            result = super().generate(**kwargs)
        except ClaudeError as exc:
            outcome = 'unknown' if exc.outcome == 'invalid_token_count' else exc.outcome
            raise MuseEnding(outcome, exc.request_id, exc.status) from exc
        finally:
            COUNT_CONTEXT.reset(token)
        if result.message.get('model') != 'muse-ember-1.0':
            raise MuseEnding('unexpected_model', result.request_id)
        if not result.receipt.get('cost'):
            raise InfrastructureFailure('Incomplete Muse usage; reservation retained')
        if result.message.get('stop_reason') == 'max_tokens':
            event(self.log_root / 'MUSE_OUTPUT_FULL.jsonl', 'max_tokens', request_id=result.request_id, **(ROUTE.get() or {}))
        if result.message.get('stop_reason') not in ('end_turn', 'tool_use'):
            raise MuseEnding('incomplete_reply', result.request_id)
        return result


class DispatchRecorder:
    def __init__(self, inner, log):
        self.inner, self.log = inner, log

    def open(self, request, timeout):
        if request.full_url.endswith('/messages'):
            route = ROUTE.get() or {}
            rid, epoch = ACTIVE_REQUEST.get()[1], time.time()
            hook = CURRENT.get()
            note_hash = None
            if route.get('delivery_ordinal') is not None:
                if hook.requests != route['delivery_ordinal'] or hook.row['id'] != route['position']:
                    raise RuntimeError('Delivery hook does not match dispatched turn')
                hook.dispatched(rid, epoch)
                note_hash = next(iter(hook.visible), None)
            event(self.log, 'generate', request_id=rid, epoch=epoch, delivery_ordinal=route.get('delivery_ordinal'),
                  position=route.get('position'), lane=route.get('lane'), note_sha256=note_hash)
        return self.inner.open(request, timeout=timeout)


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


def lane_counts(db, run_id):
    """Count occupied slots and the subset held by this leg's unknown requests."""
    return db.execute("SELECT COUNT(*), COUNT(CASE WHEN run_id=? AND state='unknown' THEN 1 END) "
                      "FROM calls WHERE state IN ('pending','unknown')", (run_id,)).fetchone()


def observe_ledger(ledger, cash_level, deadline_level):
    # Ask the same SQLite transaction that rejected the reservation. Its lock
    # still protects the totals against other processes settling requests.
    reserve = type(ledger).reserve
    def observed(run, operation, usd, tokens):
        replica = copy.copy(ledger)
        @contextmanager
        def transaction():
            with ledger._transaction() as db:
                try:
                    yield db
                except BudgetError as exc:
                    reason = str(exc)
                    if reason.startswith('Cash budget cannot'):
                        total, = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) FROM calls').fetchone()
                        level = 'ledger_hard_cap' if total + usd > ledger.budget['ceiling_usd'] + 1e-9 else cash_level
                        exc.refusal = (level, 'usd')
                    elif reason.startswith('Request/token budget'):
                        count, cap = db.execute('SELECT COUNT(*), (SELECT request_limit FROM runs WHERE id=?) '
                                                'FROM calls WHERE run_id=?', (run, run)).fetchone()
                        exc.refusal = ('process', 'requests' if count >= cap else 'tokens')
                    elif reason.startswith('Shared request lanes'):
                        occupied, own_unknown = lane_counts(db, run)
                        exc.refusal = ('group' if own_unknown == occupied else 'shared_lanes', 'lanes')
                    elif reason == 'Run is absent or its time budget ended':
                        exc.refusal = (deadline_level, 'clock')
                    raise
        replica._transaction = transaction
        return reserve(replica, run, operation, usd, tokens)
    ledger.reserve = observed


class Budget(CombinedBudget):
    """The shared reserve/snapshot algorithm with both real provider names in its durable binding."""
    def __init__(self, paths, run_id, output, *, budget_usd, max_requests, max_tokens,
                 deadline, deadline_level=None, api_cap=6, guard=lambda: None, clock=time.time):
        if (set(paths) != {'haiku', 'muse'} or len({Path(x).resolve() for x in paths.values()}) != 2
                or not run_id or api_cap != 6 or not math.isfinite(budget_usd) or budget_usd <= 0
                or type(max_requests) is not int or max_requests < 1
                or type(max_tokens) is not int or max_tokens < 1 or not math.isfinite(deadline)):
            raise ValueError('Two distinct provider ledgers and finite combined limits are required')
        self.paths = {k: Path(v) for k, v in paths.items()}
        self.run_id, self.output, self.clock, self.guard = run_id, Path(output), clock, guard
        self.cash, self.requests, self.tokens = budget_usd, max_requests, max_tokens
        self.deadline, self.api_cap = deadline, api_cap
        self.cash_level = 'process'
        self.screening = run_id.startswith(plan.PREFIX + 'hs-')
        self.deadline_level = deadline_level or ('group' if self.screening else 'process')
        self.group = 'b01-sh' if self.screening else None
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
                if prior['deadline'] <= deadline:
                    self.deadline = prior['deadline']
                    self.deadline_level = prior.get('deadline_level', 'deadline')
            else:
                private_claim(path, dict(binding, deadline=deadline, deadline_level=self.deadline_level))
            if self.screening:
                self.group_start = self.snapshot()

    def begin_group(self, group=None):
        with self.locked():
            self.group = group
            if not self.screening:
                self.group_start = self.snapshot()

    def deny(self, level, provider, item, reason):
        budget.refusal(self.output, level, provider, item, reason, self.group)
        raise BudgetError(reason)

    def has_pending(self):
        for path in self.paths.values():
            with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                if db.execute("SELECT 1 FROM calls WHERE run_id=? AND state='pending' LIMIT 1",
                              (self.run_id,)).fetchone():
                    return True
        return False

    def full_lane_level(self):
        occupied = own_unknown = 0
        for path in self.paths.values():
            with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                slots, unknown = lane_counts(db, self.run_id)
            occupied += slots
            own_unknown += unknown
        if occupied < self.api_cap:
            return None  # A slot was released after the budget snapshot.
        return 'group' if occupied == own_unknown else 'shared_lanes'

    def reserve(self, provider, ledger, run_id, operation, usd, tokens):
        if (run_id != self.run_id or Path(ledger.path).resolve() != self.paths[provider].resolve()
                or not math.isfinite(usd) or usd < 0 or type(tokens) is not int or tokens < 0):
            raise BudgetError('Invalid combined reservation')
        while True:
            if self.clock() < self.deadline:
                self.guard()
            with self.locked():
                if self.clock() >= self.deadline:
                    self.deny(self.deadline_level, 'combined', 'clock', 'Original combined deadline reached')
                # A request may settle while we inspect the separate databases. Take the
                # pending observation first so that a transient shortage gets retried.
                pending = self.has_pending()
                s = self.snapshot()
                start = getattr(self, 'group_start', None)
                cash, tok = 'estimated_plus_risk_usd', 'actual_plus_risk_tokens'
                refusal = None
                if start:
                    for item, current, cap in (
                            ('requests', s['requests'] - start['requests'] + 1, budget.GROUP_REQUESTS),
                            ('tokens', s[tok] - start[tok] + tokens, budget.GROUP_TOKENS),
                            ('usd', s['providers'][provider][cash] - start['providers'][provider][cash] + usd,
                             budget.GROUP_USD[provider] + 1e-9)):
                        if current > cap:
                            refusal = ('group', provider, item, 'Group request/token/cost guard reached')
                            break
                if refusal is None:
                    for item, current, cap in (('requests', s['requests'] + 1, self.requests),
                                               ('tokens', s[tok] + tokens, self.tokens),
                                               ('usd', s[cash] + usd, self.cash + 1e-9)):
                        if current > cap:
                            refusal = (self.cash_level if item == 'usd' else 'process', 'combined', item,
                                       'Combined request/token/cost budget exhausted, including reservations')
                            break
                if refusal is None and s['occupied_slots'] >= self.api_cap:
                    level = self.full_lane_level()
                    if level is None:
                        continue
                    refusal = (level, 'combined', 'lanes',
                               'Shared request lanes are occupied; retry admission after a request settles')
                if refusal is None:
                    try:
                        rid = ledger.reserve(run_id, operation, usd, tokens)
                    except BudgetError as exc:
                        if not hasattr(exc, 'refusal'):
                            raise
                        level, item = exc.refusal
                        refusal = level, provider, item, str(exc)
                    else:
                        ACTIVE_REQUEST.set((provider, rid))
                        return rid
                if not pending:
                    self.deny(*refusal)
            time.sleep(.05)


def clients(output, *, effort, limit_seconds, run_id, limits, deadline, caps, cash_levels=None, combined_cash_level='process', guard=lambda: None,
            ledger_paths=None, muse_opener=None, haiku_opener=None, clock=time.time, sleep=time.sleep):
    from rsi_ladder_v2_20261110 import runner as ladder
    from opus_git_stagger_v1_20261103 import verifier_cap
    import haiku_error_resend_v1_20261113 as haiku_resend

    paths = budget.LEDGERS if ledger_paths is None else ledger_paths
    if set(paths) != {'muse', 'haiku'} or effort not in ('low', 'medium', 'high', 'xhigh', 'max'):
        raise ValueError('Expected Muse and Haiku ledgers and a supported Muse effort')
    root = Path(output)
    deadline, deadline_level = screen_clock.work_deadline(run_id, deadline)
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
                      deadline_level=deadline_level, guard=guard, clock=clock)
    combined.cash_level = combined_cash_level
    for provider, client in (('muse', actor), ('haiku', haiku)):
        observe_ledger(client.ledger, (cash_levels or {}).get(provider, 'process'), combined.deadline_level)
    actor.ledger = LedgerProxy(actor.ledger, 'muse', combined, root / 'muse')
    actor.opener = WriterRecorder(DispatchRecorder(actor.opener, root/'MUSE_DISPATCH.jsonl'), root / 'muse')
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
            if hasattr(hook, 'dispatched'):
                ROUTE.set(dict(ROUTE.get(), delivery_ordinal=hook.requests))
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
                    try:
                        decoded = decode(result.function_output(), kind)
                    except ToolProtocolError as exc:
                        # Muse does not enforce the offered schema (gitweb-1, 12/03: an array sent as a JSON
                        # string). Like a refusal: a known reply, never executed or resent; only its attempt ends.
                        if str(exc) not in SCHEMA_MISMATCH:
                            raise
                        event(self.client.log_root / 'MUSE_TOOL_PROTOCOL.jsonl', 'schema_mismatch',
                              request_id=result.request_id, detail=str(exc),
                              function=next((c['name'] for c in result.tool_calls), None), **ROUTE.get())
                        raise MuseEnding('tool_protocol', result.request_id) from exc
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
    def __init__(self, root, run_id, *, clients, deadline, **kwargs):
        if clients is None:
            raise ValueError('H-line runtime requires explicitly supplied clients')
        deadline, self.deadline_level = screen_clock.work_deadline(run_id, deadline)
        super().__init__(root, run_id, deadline=deadline, clients=clients, **kwargs)

    @property
    def muse(self):
        # The frozen owner assigns the first client to this legacy slot after zero-model preflight.
        return self.luna

    def guard(self):
        if self.run_id.startswith(plan.PREFIX) and time.time() >= self.deadline:
            budget.refusal(self.root/'transport', self.deadline_level, 'combined', 'clock', 'Run deadline reached')
        super().guard()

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

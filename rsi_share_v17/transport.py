"""The v7 transport: every RSIAgent role through the provider profile, sent directly (SPEC.zh-CN.md C, D, E).

It replaces Codex's Backend in this process only (rsiagent_return_v3/transport.py is not changed) and keeps its
interface: chat(model, system, user, history, ...) for llm.client.install_transport, request_scope's (phase,
position, seed), Codex's InfrastructureFailure, a Capacity shared by every lane, and a fatal switch per lane.

The conversation chain (Responses dialect). The framework's text history is the only source of content. For each
request the transport only
  1. swaps every earlier reply in that history back to the full output items it came with (encrypted reasoning and
     the reply), and
  2. once a compaction item exists, drops what came before it.
The input is: the task (the history's first user message) pinned verbatim once compacted, then the latest
compaction item and the output items after it (server compaction, the default), or the window that POST
/responses/compact returned, as it is (endpoint mode, and the safety compaction), then each later turn (the
framework's own user text; the reply as its stored items), then this request's user text, which alone carries the
share layer's blocks (sharing.Injector changes only the user text; they are rebuilt fresh into every request and
never written into the framework history). With server compaction, the snapshot of blocks current when the server
compacts is compressed with the rest of that turn: part of the live arm's treatment, as notes an Actor reads with
cat enter its history and get folded. Whatever the mode, when one turn would pass the input hard cap the earlier
turns are compacted first through /responses/compact (safety_compaction), never this turn. The request right after a
compaction gets the framework's own fold notice (_memory_revisit(cfg, "fold"), passed in by fold_notices()).
A conversation is (lane, phase, position, role) plus a history that continues its previous turn exactly (the same
prefix, the user text that was sent, the reply that was returned); anything else starts a new conversation and is
recorded. A memory request may continue its own branch Actor's conversation (protocol.SAME_AGENT). Every request
is replayable from its records (rebuild()).

Accounting, per request under requests/<id>/: REQUEST.json (the body, with items taken from earlier receipts as
references, so encrypted items live only in RECEIPT.json), ATTEMPTS.jsonl (every HTTP attempt: create, 429 waits,
resume, poll, cancel), RECEIPT.json and OUTCOME.json (raw usage, common usage, cash). The rules:
  * an unknown result (no response id, the id not found or expired, no terminal state, a 5xx or 408 on the create
    or compact, no usable receipt) is never resent or guessed; it is booked at its reservation (input estimate +
    output cap) and its lane stops;
  * a recovered result (resume or poll, busy GETs waited out) is known and marked recovered; the generation deadline
    starts at the response id; a deadline cancel keeps the terminal state;
  * 429s are waited out within their own window and every attempt is recorded apart as infrastructure; any other
    non-200 stops the lane;
  * a known result is never lost to its usage report: an inconsistent one is kept and flagged without cash, a
    reply without a usable report stops the attempt like an invalid receipt in v6 ('known_no_usage': kept in the
    receipt, never executed or chained, booked at its reservation and listed apart, never in the primary metric);
  * a cut at the output cap returns Codex's notice (no truncated program runs); other incomplete reasons stop;
  * the reply's model must start with the profile's prefix; text only, as before.
A stop (round 3: "when a stop is requested, and also on adapter exit or exception, cancel every in-flight background
response by its id ... a cancel is not a resend"): request_drain() (the stop control's on_stop) and drain() (the
adapter's exit) refuse new requests, cancel every request in flight that has a response id by that id, once, and
wake its stream; one still in a rate-limit wait or waiting for a request lane is abandoned as not_sent; one without
an id yet cancels itself when the id arrives. Each request then writes its own OUTCOME, marked stopped: a cancelled
response with usage is booked as reported, one without usage (or with all-zero usage) at its reservation
('known_no_usage'), no terminal state is unknown; all apart from the primary metric (a stopped attempt is never the
completed one). The drain waits at most STOP_DRAIN_SECONDS (well inside the coordinator's 2,700 s grace) and
writes DRAINS.jsonl; a request still in flight then has no OUTCOME, and analyze.py books it at its reservation.
Encrypted reasoning items are never read into another role's request, a report or memory; they leave the receipts
only as the same conversation's own earlier output.

v16 (CPA, protocol.py): a profile without background (the CPA proxy) sends through cpa_exchange: one foreground stream,
read to its terminal event, the generation deadline or a stop, with no no-progress rule (a long silent reasoning phase
is not a drop) and no lookup, resume or cancel by id, which CPA does not offer; a stream that ends without a terminal
event is unknown, never resent. A stop interrupts the streams in flight (drain) instead of cancelling them by id; each
such request is unknown and booked at its reservation. Every request is also held in the shared CPA ledger
(claude_platform_v1.accounting.Ledger, both lines' CPA runs) from just before it is sent until its OUTCOME, and settled
from that OUTCOME: a known cash estimate as spent, no usable usage or an unknown result at its full reservation, a
request never sent or refused as zero. Everything else, the chain above included, is v15's.
"""
import contextlib
import contextvars
import copy
import dataclasses
import hashlib
import itertools
import json
import threading
import time
import uuid
from pathlib import Path

from model_providers_v2 import chat as chat_dialect, native_tools, responses
from model_providers_v2 import usage as usage_rules
from model_providers_v2.http import Broken, Client, NotSent
from model_providers_v2.native_tools import ToolProtocolError
from model_providers_v2.profile import redact
from rsiagent_return_v3.records import claim, encoded, event, utc
from rsiagent_return_v3.transport import InfrastructureFailure, _scope, estimator  # noqa: F401 (estimator re-used)
from . import framework_patch, protocol

# Codex's notice for a reply cut at the cap (rsiagent_return_v3/transport.py), so v7 handles a cut as v6 did.
TRUNCATED = ('The previous completion was cut by the per-response service envelope. '
             'No program or final action from it was executed. Send a shorter, '
             'complete action; your task and environment remain active.')
EMPTY = '(empty reply)'           # what the framework records for an empty reply
OPAQUE_CHARS_PER_TOKEN = 4        # an estimate for encrypted items, which no local tokenizer can count
RESERVED = ('unknown', 'invalid_receipt', 'known_no_usage')     # booked at their reservation
STOP_DRAIN_SECONDS = 120.0        # a whole drain; each request's own stop steps take at most 96 s (responses.py)
# v8 native tools: the shared module's neutral result for a done call that no framework observation answers (a
# memory request continuing its Actor after done); it is no check result, acceptance or verdict
ACK = native_tools.terminal_ack(native_tools.Decoded('', 'call', 'done', {}, True, []))['output']



def cpa_exchange(client, profile, request_body, *, record, sleep=time.sleep, clock=time.monotonic, flight=None):
    """v16: one foreground request through CPA (responses.exchange without its background recovery): the create, its
    429 waits as v15 (a 429 is a known refusal, not a received request), then the stream read to its terminal event,
    the generation deadline or a stop. No no-progress rule: in a foreground stream a long silent reasoning phase is
    not a drop. No lookup, resume or cancel by id; a stream that ends without a terminal event is unknown."""
    run = responses._Run(client, profile, record, sleep, clock, flight)
    events = responses.Events()
    try:
        reply, started = run.accepted('create', 'POST', responses.CREATE, request_body, stream=True)
    except responses.Stopped as exc:
        return run.done('not_sent', reason=str(exc), stopped=True)
    except NotSent as exc:
        return run.done('not_sent', reason=str(exc))
    except Broken as exc:
        return run.done('unknown', reason=f'no answer to the create: {exc}')
    if reply.status != 200:
        return run.refused('create', reply)
    if not hasattr(reply, 'events'):
        body = reply.body if isinstance(reply.body, dict) else {}
        if body.get('status') in responses.TERMINAL:
            run.record('create', outcome='terminal', status=200, response_status=body.get('status'),
                       elapsed=round(run.clock() - started, 3))
            return run.done('known', response=body, response_id=body.get('id'))
        run.record('create', outcome='invalid_body', **responses._http_record(reply))
        return run.done('unknown', reason='a 200 answer that is neither a stream nor a terminal response')
    outcome, error = 'ended', None
    if run.flight is not None:
        run.flight.stream = reply               # a stop elsewhere wakes a silent read (Flight.interrupt)
    run.begin()                                 # the generation deadline: from the accepted create
    try:
        for item in reply.events():
            events.feed(item)
            if events.response_id and run.flight is not None:
                run.flight.response_id = events.response_id
            if events.terminal is not None:
                outcome = 'terminal'
                break
            if run.stopped():
                outcome = 'stopped'
                break
            if run.remaining() <= 0:
                outcome = 'deadline'
                break
    except Broken as exc:
        outcome, error = 'broken', str(exc)
    finally:
        if run.flight is not None:
            run.flight.stream = None
        reply.close()
    stopped = run.stopped()
    run.record('create', outcome=outcome, status=200, headers=reply.headers, error=error,
               elapsed=round(run.clock() - started, 3), **events.record())
    if events.terminal is not None:
        return run.done('known', response=events.final(), response_id=events.response_id,
                        last_sequence=events.last_sequence, stream=events.record(), stopped=stopped)
    return run.done('unknown', response_id=events.response_id, last_sequence=events.last_sequence,
                    stream=events.record(), stopped=stopped,
                    reason=f'a foreground stream ended without a terminal event ({outcome}); nothing to recover')


_fold_notices = contextvars.ContextVar('rsi_share_v17_fold_notices', default=None)
_framework_text = contextvars.ContextVar('rsi_share_v17_framework_text', default=None)


@contextlib.contextmanager
def framework_text(text):
    """The framework's own user text of the request made inside, before the share layer appended its blocks
    (sharing.Injector sets it), so compaction timing never depends on the blocks."""
    token = _framework_text.set(text)
    try:
        yield
    finally:
        _framework_text.reset(token)


def framework_part(user, kind=None):
    """This request's framework text: the share layer's, when it is a prefix of what is sent; else the whole text.
    v8: both are compared as sent, rewritten by framework_patch (with native tools of `kind`: tool_user)."""
    raw = _framework_text.get()
    text = framework_patch.rewrite(raw) if kind is None else framework_patch.tool_user(raw, kind)
    return text if isinstance(text, str) and user.startswith(text) else user


def framework_texts(system, history, user, kind=None):
    """v8: the framework's texts as this transport sends them (framework_patch: no look offer; with native tools of
    `kind`, the shared module's action contract too). Only the system prompt and user messages are rewritten; the
    model's own replies never are. With tools, the share layer's blocks after the framework text are kept apart, so
    only the framework's own contract paragraph is replaced."""
    if kind is None:
        return (framework_patch.rewrite(system),
                [dict(role=m['role'], content=framework_patch.rewrite(m['content']) if m['role'] == 'user'
                      else m['content']) for m in history or ()],
                framework_patch.rewrite(user))
    raw = _framework_text.get()
    head, extra = (raw, user[len(raw):]) if isinstance(raw, str) and user.startswith(raw) else (user, '')
    return (framework_patch.tool_system(system, kind),
            [dict(role=m['role'], content=framework_patch.tool_user(m['content'], kind) if m['role'] == 'user'
                  else m['content']) for m in history or ()],
            framework_patch.tool_user(head, kind) + framework_patch.rewrite(extra))


class Breaker:
    """v8: invalid_prompt answers in this run ("flagged as potentially violating our usage policy"), shared by every
    lane view; at protocol.INVALID_PROMPT_STOP the run stops like a coordinator stop (adapter.run's stopping)."""

    def __init__(self, limit):
        self.limit, self.lock, self.flagged, self.tripped = limit, threading.Lock(), [], threading.Event()

    def record(self, request_id):
        """Count one flagged request; True when this one trips the breaker."""
        with self.lock:
            self.flagged.append(request_id)
            if len(self.flagged) >= self.limit and not self.tripped.is_set():
                self.tripped.set()
                return True
        return False


def flagged(result):
    """Whether a reply is the provider's invalid_prompt failure."""
    error = result.error if isinstance(result.error, dict) else {}
    return result.status == 'failed' and error.get('code') == 'invalid_prompt'


@contextlib.contextmanager
def fold_notices(notices):
    """role -> the framework's own fold notice for the requests made inside (phase3.py: the exam Actor's)."""
    token = _fold_notices.set(dict(notices))
    try:
        yield
    finally:
        _fold_notices.reset(token)


def fold_notice(role):
    return (_fold_notices.get() or {}).get(role, '')


def digest(messages):
    return hashlib.sha256(encoded([[m['role'], m['content']] for m in messages])).hexdigest()


def text_sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def item_sha(item):
    return hashlib.sha256(encoded(item)).hexdigest()


class Capacity:
    """The route's request lanes (the profile's concurrency, per process), shared by every lane of the run, and the
    profile's in-flight token pool when it has one. Luna has none: NRP's pool (35% of its context) does not apply,
    and OpenAI's own RPM/TPM limits come back as 429s."""

    def __init__(self, limit, guard=lambda: None, pool=None):
        self.cv, self.count, self.limit, self.guard = threading.Condition(), 0, limit, guard
        self.pool, self.tokens = pool, 0

    @contextlib.contextmanager
    def reserve(self, tokens=0):
        if self.pool is not None and tokens > self.pool:
            raise InfrastructureFailure('A single request exceeds the in-flight token pool')
        with self.cv:
            while self.count >= self.limit or (self.pool is not None and self.tokens + tokens > self.pool):
                self.guard()
                self.cv.wait(.25)
            self.guard()
            self.count += 1
            self.tokens += tokens
        try:
            yield
        finally:
            with self.cv:
                self.count -= 1
                self.tokens -= tokens
                self.cv.notify_all()


@dataclasses.dataclass
class Turn:
    request: str
    history_len: int              # the framework history's length when this request was made
    sent: str                     # the user text sent (the framework's text, blocks and notices)
    reply: str                    # the text returned to the framework
    items: list                   # what this turn's reply is in the chain
    refs: list                    # each item's source: (request id, output index)
    compaction: object            # index in items of its last compaction item, or None
    usage: dict
    injected: int = 0             # local estimate of what was sent beyond the framework text (blocks, notices)
    role: str = ''                # the role that made this request
    opening: str = 'message'      # how the user text went: 'message', 'output' (the result of call `answers`) or
    answers: str = ''             #   'ack' (the neutral result of done call `answers`, then the text as a message)
    call: object = None           # native tools: this reply's call, dict(call_id, name, terminal), else None


@dataclasses.dataclass
class Conversation:
    id: str
    lane: str
    phase: str
    position: str
    role: str
    start_len: int                # the framework history's length at the conversation's first request
    turns: list
    history_sha: str = ''
    compacted: object = None      # (turn index, item index) of the latest server compaction item
    window: object = None         # endpoint: the returned window (items) and its refs
    window_refs: object = None
    window_turn: int = 0          # the window covers turns before this index
    window_request: str = ''
    notice_pending: bool = False
    continued_from: object = None

    def fork(self, lane, phase, position, role):
        twin = copy.copy(self)
        twin.turns = list(self.turns)
        twin.id, twin.lane, twin.phase, twin.position, twin.role = uuid.uuid4().hex, lane, phase, position, role
        twin.continued_from = self.id
        return twin

    @property
    def is_compacted(self):
        return self.window is not None or self.compacted is not None


# v14: a reply read back by polling has no encrypted reasoning; OpenAI refuses its function_call (or message) by
# server id without the reasoning item that preceded it ("Item 'fc_...' of type 'function_call' was provided without
# its required 'reasoning' item", opus-rsi5), and takes the same item without its id (probe A13c). Such a reply's items
# go back without their ids; their refs carry UNBOUND, so the records and a rebuilt chain say so.
UNBOUND = 'unbound'
UNBOUND_TYPES = ('function_call', 'message')


def unbound(item):
    """A reply item without the server's id, for a reply whose reasoning cannot go back."""
    return {k: v for k, v in item.items() if k != 'id'} if item.get('type') in UNBOUND_TYPES else item


class Backend:
    def __init__(self, profile, estimator, output, *, key, guard=lambda: None, opener=None, sleep=time.sleep,
                 clock=time.monotonic, lane='run', tools=None, ledger=None, ledger_run=None):
        self.profile, self.estimator, self.output, self.guard = profile, estimator, Path(output), guard
        # v16: the shared CPA ledger (claude_platform_v1.accounting.Ledger) and this run's id in it; None: no ledger
        self.ledger, self.ledger_run, self.held = ledger, ledger_run, {}
        self.key, self.sleep, self.clock, self.lane = key, sleep, clock, lane
        self.tools = protocol.NATIVE_TOOLS if tools is None else bool(tools)    # v8: native function calls
        self.tool_tokens = {}
        self.client = Client(profile.base_url, key, opener=opener)
        self.capacity = Capacity(profile.concurrency, guard, profile.token_pool)
        # room kept for what the share layer may add to a request, from its caps (notes, memory block, reminder)
        self.block_allowance = (protocol.NOTES_CAP + protocol.MEMORY_BLOCK_CAP + protocol.BLOCK_MARGIN
                                + estimator.count([{'role': 'user', 'content': protocol.SHARE_REMINDER}]))
        self.fatal = threading.Event()
        self.lock = threading.RLock()
        self.halted = threading.Event()               # a stop or the adapter's exit: no new request (drain())
        self.breaker = Breaker(protocol.INVALID_PROMPT_STOP)   # v8: shared by every view (copy.copy keeps it)
        self.flights, self.landed = {}, threading.Condition()   # request id -> responses.Flight, until its OUTCOME
        self.drain_state = dict(thread=None)
        self.conversations = {}       # (lane, phase, position, role) -> [Conversation]
        self.seq = itertools.count(len(list((self.output / 'requests').glob('*/REQUEST.json'))) + 1)
        self.rebuild()

    def view(self, lane):
        """The same transport for one lane: its own name and fatal switch; everything else shared (the stop and the
        requests in flight too)."""
        twin = copy.copy(self)
        twin.lane, twin.fatal = lane, threading.Event()
        return twin

    def install(self):
        from rsiagent_return_v3.bootstrap import activate
        activate()
        from llm.client import install_transport
        install_transport(self.chat)

    # -- records ----------------------------------------------------------------------------------------------
    def _claim(self, path, value):
        claim(path, redact(value, self.key))
        if Path(path).name == 'OUTCOME.json':
            self._settle_held(Path(path).parent.name, value)

    # -- v16: the shared CPA ledger -----------------------------------------------------------------------------
    def _hold(self, root, request_id):
        """Reserve this request in the shared CPA ledger just before it is sent; a request waits for a lane there at
        most CPA_ADMISSION_WAIT_SECONDS (both lines' requests in flight and unknown ones hold lanes). A refusal for
        cash, tokens or time: never sent, and this lane stops (the run's limits are reached)."""
        if self.ledger is None:
            return
        from claude_platform_v1.accounting import BudgetError
        usd, tokens = protocol.cpa_reservation(self.profile)
        started = time.monotonic()
        while True:
            try:
                self.guard()
                if self.halted.is_set():
                    raise InfrastructureFailure('The transport is draining; not sent')
            except Exception as exc:             # a stop while waiting for a ledger lane: never sent
                self._fail(root, request_id, 'not_sent', fatal=False, stopped=True,
                           reason=f'never sent, no CPA ledger lane: {type(exc).__name__}: {exc}')
                raise
            try:
                ledger_id = self.ledger.reserve(self.ledger_run, 'generation', usd, tokens)
                break
            except BudgetError as exc:
                if 'lanes are occupied' not in str(exc) or \
                        time.monotonic() - started >= protocol.CPA_ADMISSION_WAIT_SECONDS:
                    self._fail(root, request_id, 'not_sent', fatal=False, reason=f'CPA ledger: {exc}',
                               cpa_ledger_refused=True)
                    raise InfrastructureFailure(f'The shared CPA ledger refused this request: {exc}') from exc
                self.sleep(1.0)
        with self.lock:
            self.held[request_id] = ledger_id
        event(root / 'ATTEMPTS.jsonl', 'cpa_ledger_reserved', ledger_id=ledger_id, usd=usd, tokens=tokens)

    def _settle_held(self, request_id, outcome):
        """Settle this request's ledger reservation from its OUTCOME: a known cash estimate as spent; a known reply
        without one (no usable or inconsistent usage) and an unknown result keep their whole reservation; a request
        never sent, or refused with a known HTTP error, costs nothing."""
        with self.lock:
            ledger_id = self.held.pop(request_id, None)
        if ledger_id is None:
            return
        state = outcome.get('state')
        cash = (outcome.get('cash') or {}).get('amount') if isinstance(outcome.get('cash'), dict) else None
        usage = outcome.get('usage') or {}
        receipt = dict(request_id=request_id, run_id=self.ledger_run, line=protocol.CPA_LINE, state=state,
                       response_id=outcome.get('response_id'), usage=usage or None, cash=outcome.get('cash'),
                       cash_status='official list-price estimate; subscription charge unknown', retry_allowed=False)
        if state == 'known' and cash is not None:
            self.ledger.finish(ledger_id, 'known', receipt, usd=cash,
                               tokens=int(usage.get('input', 0)) + int(usage.get('output', 0)))
        elif state in ('not_sent', 'known_http_error'):
            self.ledger.finish(ledger_id, 'rejected', receipt, usd=0.0, tokens=0)
        elif state == 'unknown':
            self.ledger.finish(ledger_id, 'unknown', receipt)
        else:                                    # known_no_usage, invalid_receipt, an inconsistent usage report
            self.ledger.finish(ledger_id, 'known_missing_usage', receipt)

    def _recorder(self, root):
        counter = itertools.count(1)

        def record(kind, **fields):
            event(root / 'ATTEMPTS.jsonl', kind, **redact(dict(n=next(counter), **fields), self.key))
        return record

    # -- conversations ----------------------------------------------------------------------------------------
    @staticmethod
    def _continues(conversation, history):
        last = conversation.turns[-1] if conversation.turns else None
        if last is None or len(history) != last.history_len + 2:
            return False
        if digest(history[:last.history_len]) != conversation.history_sha:
            return False
        user, reply = history[last.history_len], history[last.history_len + 1]
        return (user['role'] == 'user' and reply['role'] == 'assistant' and last.sent.startswith(user['content'])
                and reply['content'] in {last.reply, last.reply or EMPTY})

    def _locate(self, lane, phase, position, role, history):
        """(conversation, how, note): how is continue, fork or new; the conversation is a working copy for new."""
        roles = [role] if role is not None else None
        with self.lock:
            same = [c for (l, ph, po, r), cs in self.conversations.items()
                    if (l, ph, po) == (lane, phase, position) and (roles is None or r in roles) for c in cs]
            for conversation in reversed(same):
                if history and self._continues(conversation, history):
                    return conversation, 'continue', ''
            source = protocol.SAME_AGENT.get(role)
            if source and history:
                for (l, _ph, po, r), cs in self.conversations.items():
                    if (l, po, r) == (lane, position, source):
                        for conversation in reversed(cs):
                            if self._continues(conversation, history):
                                return conversation, 'fork', ''
        note = ('restart: the history does not continue the previous turn' if same and history
                else 'new conversation with an earlier history' if history else '')
        return None, 'new', note

    def _working(self, found, how, lane, phase, position, role, history):
        if how == 'continue':
            return found
        if how == 'fork':
            return found.fork(lane, phase, position, role)
        return Conversation(id=uuid.uuid4().hex, lane=lane, phase=phase, position=position, role=role,
                            start_len=len(history), turns=[], history_sha=digest(history))

    @staticmethod
    def _holds(window, text):
        """Whether a compact window already keeps this user text verbatim (live_probe A6: /responses/compact returned
        [the user message, compaction])."""
        for item in window or ():
            if item.get('type') == 'message' and item.get('role') == 'user':
                content = item.get('content')
                if not isinstance(content, str):
                    content = ''.join(p.get('text', '') for p in content or () if isinstance(p, dict))
                if content == text:
                    return True
        return False

    # -- native tools (v8) ------------------------------------------------------------------------------------
    def _kind(self, role, system):
        """The role's native tool kind (protocol.ROLE_KIND), or None: tools off, a chat provider, or the framework's
        work-log summarizer (a text answer; v7 keeps framework folding off, so it is never asked)."""
        if not self.tools or self.profile.dialect != 'responses':
            return None
        from core.actor import SUMMARIZER_SYSTEM
        if system == SUMMARIZER_SYSTEM:
            return None
        if role not in protocol.ROLE_KIND:
            raise InfrastructureFailure(f'No native tool kind for the role {role}')
        return protocol.ROLE_KIND[role]

    def _tools_estimate(self, kind):
        """Local estimate of the function definitions sent with a request of this kind."""
        if kind is None:
            return 0
        if kind not in self.tool_tokens:
            self.tool_tokens[kind] = self.estimator.count(
                [{'role': 'system', 'content': json.dumps(native_tools.definitions(kind))}])
        return self.tool_tokens[kind]

    @staticmethod
    def _opening(how, call_id, text):
        """The items a user text goes in: a message, the result of the pending call, or the neutral result of a done
        call and then the message."""
        if how == 'output':
            return [{'type': 'function_call_output', 'call_id': call_id, 'output': text}]
        if how == 'ack':
            return [{'type': 'function_call_output', 'call_id': call_id, 'output': ACK},
                    responses.message('user', text)]
        return [responses.message('user', text)]

    @staticmethod
    def _how(conversation, items, role):
        """(opening, call id) for the next user text: 'output' when the chain ends with a visible call (the last
        turn's), 'ack' when that call is a done and another role continues the conversation (a memory request after
        its Actor's done), else 'message' (no visible call: none, a cut reply, or one inside a compaction item)."""
        try:
            pending = native_tools.validate_history(items)
        except ToolProtocolError as exc:
            raise InfrastructureFailure(f'The chain breaks the call/result pairing: {exc}') from exc
        if not pending:
            return 'message', ''
        last = conversation.turns[-1] if conversation.turns else None
        if last is not None and last.call and last.call['terminal'] and last.role and last.role != role:
            return 'ack', pending[0]
        return 'output', pending[0]

    @staticmethod
    def _tail(items):
        """Where the last reply's own items begin (its reasoning, commentary and call), so a compaction can keep
        them next to the result of the call."""
        n = len(items)
        while n > 0 and (items[n - 1].get('type') in ('reasoning', 'function_call')
                         or (items[n - 1].get('type') == 'message' and items[n - 1].get('role') == 'assistant')):
            n -= 1
        return n

    def _context(self, conversation, history):
        """The chain before this request's user text: (items, refs); refs[i] is None for the framework's text. After
        a server compaction: the pinned task, the turn's latest compaction item and what follows it (Luna puts one
        after the reply too, live_probe A5: [compaction, message, compaction]; the reply then lives in that item).
        After a /responses/compact window: the window as it is, with the task pinned only if the window lacks it."""
        pin = self.profile.compaction_pin_task and conversation.is_compacted and history and \
            history[0]['role'] == 'user'
        if pin and conversation.window is not None and self._holds(conversation.window, history[0]['content']):
            pin = False
        items, refs = ([responses.message('user', history[0]['content'])], [None]) if pin else ([], [])
        if conversation.window is not None:
            items += list(conversation.window)
            refs += list(conversation.window_refs)
            first = conversation.window_turn
        elif conversation.compacted is not None:
            index, at = conversation.compacted
            turn = conversation.turns[index]
            items += turn.items[at:]
            refs += turn.refs[at:]
            first = index + 1
        else:
            items += [responses.message(m['role'], m['content']) for m in history[:conversation.start_len]]
            refs += [None] * conversation.start_len
            first = 0
        for turn in conversation.turns[first:]:
            opened = self._opening(turn.opening, turn.answers, history[turn.history_len]['content'])
            items += opened
            refs += [None] * len(opened)
            items += turn.items
            refs += turn.refs
        return items, refs

    @staticmethod
    def _opaque(items):
        """Encrypted or structured items: a character estimate (no local tokenizer can count them)."""
        total = 0
        for item in items:
            text = item.get('encrypted_content') or json.dumps(item, ensure_ascii=False)
            total += len(text) // OPAQUE_CHARS_PER_TOKEN + 1
        return total

    def _context_estimate(self, conversation, system, history, kind=None):
        """The chain before this request's user text (SPEC C): the previous turn's reported input plus output, less
        the local estimate of what that turn sent beyond the framework text (its blocks, which the chain does not
        carry); just after a compaction, or for a conversation's first request, a local estimate (MiniMax tokenizer
        for text, characters for encrypted items, plus the function definitions with native tools). An
        approximation only."""
        turns = conversation.turns
        if turns and turns[-1].usage and not (turns[-1].compaction is not None
                                              and self.profile.compaction_mode == 'server') \
                and not (conversation.window is not None and conversation.window_turn == len(turns)):
            last = turns[-1].usage
            return max(0, last['input'] + last['output'] - turns[-1].injected)
        items, _ = self._context(conversation, history)
        texts, others = [], []
        for item in items:                       # message text, plain or in parts, goes to the tokenizer
            text = self._message_text(item)
            (texts if text is not None else others).append(item if text is None else
                                                          {'role': item.get('role', 'user'), 'content': text})
        return (self.estimator.count([{'role': 'system', 'content': system}] + texts) + self._opaque(others)
                + self._tools_estimate(kind))

    @staticmethod
    def _message_text(item):
        """A message item's text (a string, or its input_text / output_text parts), else None (opaque items)."""
        if item.get('type') != 'message':
            return None
        content = item.get('content')
        if isinstance(content, str):
            return content
        if isinstance(content, list) and all(isinstance(p, dict) and isinstance(p.get('text'), str) for p in content):
            return ''.join(p['text'] for p in content)
        return None

    def _estimate(self, conversation, system, history, sent, kind=None):
        """Input estimate: the chain plus this request's user text."""
        return self._context_estimate(conversation, system, history, kind) + \
            self.estimator.count([{'role': 'user', 'content': sent}])

    def _due(self, conversation, system, history, framework, kind=None):
        """Whether to call /responses/compact on the earlier turns before this request: None, 'threshold' or
        'safety'.
          safety (both modes): the earlier chain, with the last turn's blocks taken out by local estimate, plus this
            request's framework text plus a fixed allowance for blocks (the share layer's caps and a margin) would
            exceed the input hard cap, so one large observation compacts first instead of being refused;
          threshold (endpoint mode only): that chain alone exceeds compaction_threshold.
        In server mode the server otherwise decides when to compact (context_management), on what it receives.
        Neither rule here uses the blocks actually sent: for the same framework history and the same reports less
        the blocks, sync and live call it at the same request (up to the difference between the provider's count
        and the local estimate of the blocks). The call covers only earlier turns, never this request."""
        if self.profile.compaction_mode not in ('endpoint', 'server') or not (conversation.turns
                                                                              or conversation.start_len):
            return None
        chain = self._context_estimate(conversation, system, history, kind)
        own = self.estimator.count([{'role': 'user', 'content': framework}])
        if chain + own + self.block_allowance > self.profile.input_hard_cap:
            return 'safety'
        if self.profile.compaction_mode == 'endpoint' and chain > self.profile.compaction_threshold:
            return 'threshold'
        return None

    def estimate_messages(self, messages):
        """For the share layer's note allowance (lanes.ChainEstimator): the estimate of what this transport would
        send for [system, *history, user] in the current scope, not of the whole text history."""
        system, history, user = messages[0]['content'], [dict(role=m['role'], content=m['content'])
                                                         for m in messages[1:-1]], messages[-1]['content']
        if self.profile.dialect != 'responses' or not all(isinstance(m['content'], str) for m in messages):
            return self.estimator.count(messages)
        phase, position, _seed = _scope.get()
        kind = self._kind('actor', system)        # the share layer serves the Actor kind (Actors, memory, targets)
        system, history, user = framework_texts(system, history, user, kind)  # v8: as chat() sends them
        found, how, _ = self._locate(self.lane, phase, position, None, history)
        conversation = self._working(found, how, self.lane, phase, position, '', history)
        if self._due(conversation, system, history, framework_part(user, kind), kind):
            # chat() will compact before it sends: then the request is the pinned task, the window (its size is
            # known only after the call; the conversation's last window stands in for it) and the user text.
            window = self._opaque(conversation.window) if conversation.window is not None else 0
            pinned = [{'role': 'user', 'content': history[0]['content']}] if history else []
            return (self.estimator.count([{'role': 'system', 'content': system}] + pinned
                                         + [{'role': 'user', 'content': user + fold_notice(conversation.role)}])
                    + window + self._tools_estimate(kind))
        notice = fold_notice(conversation.role) if conversation.notice_pending else ''
        return self._estimate(conversation, system, history, user + notice, kind)

    # -- requests ---------------------------------------------------------------------------------------------
    def _new_request(self, record):
        request_id = uuid.uuid4().hex
        root = self.output / 'requests' / request_id
        record = dict(record, seq=next(self.seq), lane=self.lane, profile=self.profile.name,
                      profile_sha256=self.profile.sha256)
        self._claim(root / 'REQUEST.json', record)
        return request_id, root

    def _stored_body(self, body, refs):
        """The body as recorded: items from earlier receipts as references (encrypted items stay in receipts)."""
        if 'input' not in body:
            return body
        stored = []
        for item, ref in zip(body['input'], refs):
            stored.append(item if ref is None else dict({'$receipt': ref[0], 'output_index': ref[1],
                                                          'type': item.get('type'), 'sha256': item_sha(item)},
                                                         **({'unbound': True} if ref[2:] == (UNBOUND,) else {})))
        return dict(body, input=stored)

    def _fail(self, root, request_id, state, fatal=True, **fields):
        self._claim(root / 'OUTCOME.json', dict(state=state, **fields))
        event(self.output / 'REQUESTS.jsonl', 'outcome', request_id=request_id, state=state)
        if fatal:
            self.fatal.set()

    def _send(self, kind, root, request_id, body, reservation, exchange):
        """One exchange under the shared capacity, in flight (self.flights) until the caller's _land(); the
        Exchange, with every attempt recorded. A stop while it waits for a request lane: never sent."""
        flight = responses.Flight(self.halted.is_set)
        lane = self.capacity.reserve(reservation['input'] + reservation['output'])
        try:
            lane.__enter__()
        except Exception as exc:                 # the stop guard while waiting for a lane (or a token pool refusal)
            self._fail(root, request_id, 'not_sent', fatal=False, reservation=reservation,
                       stopped=type(exc).__name__ == 'StopRequested' or self.halted.is_set(),
                       reason=f'never sent, no request lane: {type(exc).__name__}: {exc}')
            raise
        try:
            self._hold(root, request_id)             # v16: the shared CPA ledger (no ledger: nothing)
        except BaseException:
            lane.__exit__(None, None, None)
            raise
        if exchange is responses.exchange and not self.profile.background:
            exchange = cpa_exchange                  # v16: a foreground stream through CPA
        with self.landed:
            self.flights[request_id] = flight
        try:
            event(self.output / 'REQUESTS.jsonl', 'send', request_id=request_id, request_kind=kind,
                  body_sha256=hashlib.sha256(encoded(body)).hexdigest())
            started = self.clock()
            done = exchange(self.client, self.profile, body, record=self._recorder(root), sleep=self.sleep,
                            clock=self.clock, flight=flight)
        finally:
            lane.__exit__(None, None, None)
        done.elapsed = self.clock() - started
        return done

    def _land(self, request_id):
        """The request has its OUTCOME (or never will from this thread): no longer in flight."""
        with self.landed:
            self.flights.pop(request_id, None)
            self.landed.notify_all()

    def _invalid_prompt(self, request_id, how):
        """v8: one invalid_prompt answer; the second in this run (protocol.INVALID_PROMPT_STOP) writes BREAKER.json
        and stops the run as a coordinator stop would: no new request, every one in flight cancelled by id
        (request_drain), and adapter.run's stopping() turns true, so the stopped attempts and exams are not counted."""
        tripped = self.breaker.record(request_id)
        event(self.output / 'BREAKER.jsonl', 'invalid_prompt', request_id=request_id, how=how,
              count=len(self.breaker.flagged), limit=self.breaker.limit)
        if tripped:
            self._claim(self.output / 'BREAKER.json', dict(
                utc=utc(), reason='invalid_prompt', limit=self.breaker.limit, requests=list(self.breaker.flagged),
                rule='rsi_share_v17/PREREGISTRATION_ADDENDUM_3.zh-CN.md 2'))
            self.request_drain(f'circuit breaker: {self.breaker.limit} invalid_prompt answers in this run')

    def request_drain(self, request=None):
        """StopControl's on_stop: refuse new requests at once and drain in a thread of its own (the stop watcher
        must not block). Never raises."""
        try:
            reason = (request or {}).get('reason') if isinstance(request, dict) else request
            self.halted.set()
            with self.landed:
                if self.drain_state['thread'] is not None:
                    return
                thread = threading.Thread(target=self.drain, args=('stop: ' + str(reason or 'requested'),),
                                          name='rsi-share-v15-drain', daemon=True)
                self.drain_state['thread'] = thread
            thread.start()
        except Exception:                        # noqa: BLE001 - a stop must still latch in the control
            self.halted.set()

    def drain(self, reason='adapter exit', budget=STOP_DRAIN_SECONDS):
        """Stop every request in flight and wait until each has its OUTCOME, at most `budget` seconds: new requests
        are refused; each one with a response id is cancelled by id once (in parallel) and its stream woken; the
        rest end themselves (module docstring). One DRAINS.jsonl line; returns it."""
        self.halted.set()
        started = time.monotonic()
        cancelling = {}
        while True:
            with self.landed:
                flying = dict(self.flights)
            left = budget - (time.monotonic() - started)
            if not flying or left <= 0:
                break
            for request_id, flight in flying.items():
                if not self.profile.background:     # v16: a foreground stream, nothing to cancel by id: wake its
                    flight.interrupt()               # read (again each round: its stream may open after a round)
                    cancelling[request_id] = None
                    continue
                if flight.response_id and request_id not in cancelling:
                    def stop(flight=flight, left=left):
                        flight.cancel(timeout=max(1.0, min(responses.STOP_CANCEL_SECONDS, left)))
                        flight.interrupt()
                    cancelling[request_id] = threading.Thread(target=stop, daemon=True,
                                                              name=f'rsi-share-v15-cancel-{request_id[:8]}')
                    cancelling[request_id].start()
            with self.landed:
                self.landed.wait(min(0.2, max(0.0, left)))
        with self.landed:
            flying = dict(self.flights)
        record = dict(reason=reason, seconds=round(time.monotonic() - started, 3), budget=budget,
                      cancelled_by_id=sorted(r for r, t in cancelling.items() if t is not None),
                      interrupted=sorted(r for r, t in cancelling.items() if t is None),
                      settled_after_cancel=sorted(set(cancelling) - set(flying)),
                      unsettled=[dict(request_id=request_id, response_id=f.response_id, cancel_sent=f.cancel_sent,
                                      cancel_status=(f.cancelled or {}).get('status'))
                                 for request_id, f in sorted(flying.items())])
        event(self.output / 'DRAINS.jsonl', 'drain', **record)
        return record

    def _settle(self, root, request_id, done, reservation, reader, scope):
        """RECEIPT and OUTCOME of an exchange; (result, common usage or None, base, ledger fields) for a known
        answer, else raises. A known answer is never lost to its usage report: without a usable report it is booked
        at its reservation ('known_no_usage'); an inconsistent report is kept as reported, flagged, without cash."""
        base = dict(scope, response_id=done.response_id, last_sequence=done.last_sequence, recovered=done.recovered,
                    attempts=done.attempts, rate_limited_attempts=done.rate_limited,
                    rate_limit_wait=getattr(done, 'rate_limit_wait', 0.0), elapsed=round(done.elapsed, 3),
                    reservation=reservation, stopped=bool(getattr(done, 'stopped', False)))
        unknown_cash = usage_rules.reserved_cash(reservation['input'], reservation['output'], self.profile.prices)
        if done.state == 'not_sent':
            self._fail(root, request_id, 'not_sent', fatal=not base['stopped'], reason=done.reason, **base)
            if base['stopped']:
                raise InfrastructureFailure('Stopped before the request was sent; abandoned, never sent')
            raise InfrastructureFailure('The request was never received; nothing to reconcile, but this lane stops')
        if done.state == 'unknown':
            if done.reply is not None:              # a 5xx or 408: the work may exist and be billed
                self._claim(root / 'RECEIPT.json', dict(http=done.reply.record()))
            self._fail(root, request_id, 'unknown', reason=done.reason, cash=None, cash_reserved=unknown_cash,
                       stream=done.stream, status=done.reply.status if done.reply is not None else None, **base)
            raise InfrastructureFailure('No usable result; do not resend')
        if done.state == 'known_http_error':
            self._claim(root / 'RECEIPT.json', dict(http=done.reply.record()))
            self._fail(root, request_id, 'known_http_error', status=done.reply.status, reason=done.reason, **base)
            body = done.reply.body if isinstance(done.reply.body, dict) else {}
            if isinstance(body.get('error'), dict) and body['error'].get('code') == 'invalid_prompt':
                self._invalid_prompt(request_id, 'rejected')     # v8: flagged when submitted
            raise InfrastructureFailure('Known HTTP error; preserved without replay')
        self._claim(root / 'RECEIPT.json', dict(response=done.response, stream=done.stream))
        try:
            result = reader(self.profile, done.response)
            if not result.model.startswith(self.profile.model_prefix):
                raise ValueError('model identity')
        except (KeyError, TypeError, ValueError) as exc:
            self._fail(root, request_id, 'invalid_receipt', reason=str(exc), cash=None, cash_reserved=unknown_cash,
                       **base)
            raise InfrastructureFailure('Invalid model/receipt; retained for review') from exc
        try:
            common = usage_rules.normalize(result.usage, self.profile.usage, strict=False,
                                           cache_write_in_input=self.profile.cache_write_in_input)
        except usage_rules.UsageError as exc:
            return result, None, base, dict(state='known_no_usage', usage_error=str(exc), cash=None,
                                            cash_reserved=unknown_cash)
        if (result.output or base['stopped']) and common['input'] == 0 and common['output'] == 0:
            # a reply with output but all-zero usage (a reported Responses API fault) counts as missing usage; so
            # does a cancelled response's all-zero report after a stop (booked at its reservation, not as 0)
            return result, None, base, dict(state='known_no_usage', usage_error='all-zero usage with non-empty '
                                            'output' if result.output else 'all-zero usage after a stop cancel',
                                            usage_reported=common, cash=None, cash_reserved=unknown_cash)
        flagged = usage_rules.problems(common)
        if flagged:
            return result, common, base, dict(state='known', usage_inconsistent=flagged, cash=None)
        return result, common, base, dict(state='known', cash=usage_rules.cash(common, self.profile.prices))

    def chat(self, model, system, user, max_tokens=None, temperature=None, reasoning_effort=None, history=None,
             image=None, top_p=None, json_object=False, **kwargs):
        if self.fatal.is_set():
            raise InfrastructureFailure('A prior request requires reconciliation')
        self.guard()
        if self.halted.is_set():
            raise InfrastructureFailure('The transport is draining (a stop or the run\'s exit); no new request')
        if not isinstance(model, str) or not model.startswith(protocol.ROLE_ALIAS) or image:
            raise InfrastructureFailure('Unknown role alias or unsupported visual input')
        if json_object:
            raise InfrastructureFailure('A JSON response format is outside this deployment')
        if any(not isinstance(m.get('content'), str) or m.get('role') not in ('user', 'assistant')
               or m.get('_rsiagent_images') for m in history or ()) or not isinstance(user, str):
            raise InfrastructureFailure('Multimodal content is outside this text-only deployment')
        history = [dict(role=m['role'], content=m['content']) for m in history or ()]
        role = model[len(protocol.ROLE_ALIAS):]
        kind = self._kind(role, system)                                     # v8: native tools (None: text)
        system, history, user = framework_texts(system, history, user, kind)  # v8: no look offer; tool contract
        phase, position, seed = _scope.get()
        framework = dict(max_tokens=max_tokens, temperature=temperature, top_p=top_p,
                         reasoning_effort=reasoning_effort)
        if self.profile.dialect == 'chat':
            return self._chat_dialect(role, phase, position, seed, system, user, history, framework)
        found, how, note = self._locate(self.lane, phase, position, role, history)
        conversation = self._working(found, how, self.lane, phase, position, role, history)
        if note:
            event(self.output / 'CHAINS.jsonl', 'conversation_restart' if note.startswith('restart') else
                  'conversation_with_history', lane=self.lane, phase=phase, position=position, role=role, note=note,
                  history_len=len(history))
        scope = dict(phase=phase, position=position, role=role)
        compacted_now = None
        framework_user = framework_part(user, kind)
        reason = self._due(conversation, system, history, framework_user, kind)
        if reason:
            compacted_now = self._compact(conversation, history, scope, seed,
                                          self._context_estimate(conversation, system, history, kind), reason)
        pending = conversation.notice_pending       # after a compaction: the framework's fold notice, once
        notice = fold_notice(role) if pending else ''
        estimate = self._estimate(conversation, system, history, user + notice, kind)
        sent = user + notice
        injected = max(0, self.estimator.count([{'role': 'user', 'content': sent}])
                       - self.estimator.count([{'role': 'user', 'content': framework_user}]))
        items, refs = self._context(conversation, history)
        opening, answers = self._how(conversation, items, role) if kind is not None else ('message', '')
        opened = self._opening(opening, answers, sent)
        items, refs = items + opened, refs + [None] * len(opened)
        if kind is not None:
            try:
                native_tools.validate_history(items, allow_pending=False)
            except ToolProtocolError as exc:
                raise InfrastructureFailure(f'The chain breaks the call/result pairing: {exc}') from exc
        body = responses.body(self.profile, system, items, seed=seed, temperature=temperature, top_p=top_p)
        if kind is not None:
            body.update(native_tools.request_options(kind))
        if protocol.SEND_SAFETY_IDENTIFIER:                             # v16: not through CPA (protocol.py)
            body['safety_identifier'] = protocol.SAFETY_IDENTIFIER      # not on /responses/compact (protocol.py)
        reservation = dict(input=estimate, output=self.profile.output_cap)
        chain = dict(conversation=conversation.id, how=how, continued_from=conversation.continued_from,
                     note=note, turn=len(conversation.turns), start_len=conversation.start_len,
                     history_len=len(history), history_sha256=digest(history),
                     first_user_sha256=text_sha(history[0]['content'] if history else user),
                     pinned=bool(refs and refs[0] is None and conversation.is_compacted),
                     compacted=conversation.compacted, window_request=conversation.window_request or None,
                     window_turn=conversation.window_turn, fold_notice=bool(notice), notice_consumed=pending,
                     endpoint_compaction_now=compacted_now is not None, safety_compaction=reason == 'safety',
                     sent_sha256=text_sha(sent),
                     injected_estimate=injected, opening=opening, answers=answers or None)
        request_id, root = self._new_request(dict(
            kind='turn', **scope, seed=seed, model_alias=model, framework=framework, chain=chain, tool_kind=kind,
            body=self._stored_body(body, refs), body_sha256=hashlib.sha256(encoded(body)).hexdigest(),
            input_reservation=estimate, output_reservation=self.profile.output_cap,
            input_estimate='previous input + output + new message' if conversation.turns else 'local estimate'))
        if estimate > self.profile.input_hard_cap:
            self._fail(root, request_id, 'not_sent', fatal=False, reason='input estimate over the hard cap',
                       estimate=estimate, hard_cap=self.profile.input_hard_cap, **scope)
            raise InfrastructureFailure('Input estimate exceeds the configured hard cap; not sent (infrastructure)')
        try:
            done = self._send('turn', root, request_id, body, reservation, responses.exchange)
            result, common, base, ledger = self._settle(root, request_id, done, reservation, responses.read, scope)
            return self._finish(root, request_id, result, common, base, ledger, conversation, how, history, sent,
                                consumed_notice=pending, injected=injected, include_dropped=done.include_dropped,
                                kind=kind, role=role, opening=opening, answers=answers)
        finally:
            self._land(request_id)

    @staticmethod
    def _decode(result, kind, truncated):
        """(returned text, the call as dict(call_id, name, terminal) or None, error): with native tools the call as
        the framework's own JSON action (model_providers_v2/native_tools.decode); a cut reply returns the notice."""
        if truncated:
            return TRUNCATED, None, None
        if kind is None:
            return result.text, None, None
        try:
            decoded = native_tools.decode(result.output, kind)
        except ToolProtocolError as exc:
            return None, None, str(exc)
        return decoded.action_json, dict(call_id=decoded.call_id, name=decoded.name, terminal=decoded.terminal), None

    def _finish(self, root, request_id, result, common, base, ledger, conversation, how, history, sent,
                consumed_notice, injected=0, include_dropped=False, kind=None, role='', opening='message', answers=''):
        """OUTCOME first, from what is known; then the turn enters the chain. A reply without a usable usage
        report stops the attempt (v6's invalid receipt): kept in the receipt, never executed or chained, booked at
        its reservation and listed apart. An unsupported end stops too. v8, native tools: a completed reply without
        exactly one valid call (native_tools.decode) is known, never executed or chained, and stops the attempt."""
        truncated = result.status == 'incomplete' and result.incomplete_reason in self.profile.truncation_reasons
        usable = (result.status == 'completed' or truncated) and ledger['state'] == 'known'
        returned, call, tool_error = self._decode(result, kind, truncated) if usable else (None, None, None)
        usable = usable and tool_error is None
        turn = self._turn(request_id, len(history), sent, returned, result, truncated, common, injected,
                          role=role, opening=opening, answers=answers, call=call) if usable else None
        polled_bare = base.get('recovered') == 'poll' and 'encrypted' not in (self.profile.poll_query or '')
        missing = include_dropped or polled_bare or any(i.get('type') == 'reasoning' and not i.get('encrypted_content')
                                                        for i in result.output)
        outcome = dict(base, **ledger, status=result.status, incomplete_reason=result.incomplete_reason,
                       model=result.model, usage_raw=result.usage, usage=common, refusal=result.refusal,
                       compaction_item=result.compaction_index is not None,
                       cache_write_in_input=self.profile.cache_write_in_input,
                       encrypted_reasoning_missing=missing, tool_kind=kind)
        if kind is not None:                 # counts and names only, never the model's text or arguments
            outcome.update(tool_call=(call or {}).get('name'), call_id=(call or {}).get('call_id'),
                           commentary_chars=len(result.text or ''), native_tool_error=tool_error)
        if usable:
            outcome.update(returned_sha256=text_sha(returned), chain_items=len(turn.items),
                           chain_dropped=len(result.output) - len([i for i in result.output
                                                                   if responses.carriable(i)]))
        self._claim(root / 'OUTCOME.json', outcome)
        event(self.output / 'REQUESTS.jsonl', 'outcome', request_id=request_id, state=ledger['state'],
              status=result.status)
        if flagged(result):
            self._invalid_prompt(request_id, 'cut while generating')   # v8: the breaker (Breaker)
        if ledger['state'] == 'known_no_usage':
            self.fatal.set()
            raise InfrastructureFailure('A reply without a usable usage report: kept in its receipt, not executed, '
                                        'booked at its reservation' + (' (cancelled by id on a stop)'
                                                                       if base.get('stopped') else ''))
        if not usable and base.get('stopped'):
            raise InfrastructureFailure(f'Stopped: the response was cancelled by id ({result.status}), booked as '
                                        'reported; nothing from it is executed')
        if tool_error is not None:
            raise InfrastructureFailure(f'A known reply without one valid native call ({tool_error}): kept in its '
                                        'receipt, never executed or chained')
        if not usable:
            raise InfrastructureFailure(f'Unsupported end of a response: {result.status} '
                                        f'({result.incomplete_reason or result.error})')
        self._commit(conversation, how, turn, history, consumed_notice)
        return returned

    def _turn(self, request_id, history_len, sent, returned, result, truncated, common, injected=0, role='',
              opening='message', answers='', call=None):
        """What this reply is in the chain: its carriable output items (with native tools: its reasoning,
        commentary and call); for a cut reply only its compaction items and the notice the framework recorded (the
        cut program or call is never carried or run). v14: when a reasoning item of the reply cannot go back (no
        encrypted content: a reply read back by polling), its call and messages go back without their ids
        (unbound), as OpenAI refuses them by id without that reasoning item."""
        if truncated:
            pairs = [(i, item) for i, item in enumerate(result.output) if responses.is_compaction(self.profile, item)]
            items = [item for _, item in pairs] + [responses.message('assistant', returned)]
            refs = [(request_id, i) for i, _ in pairs] + [None]
        else:
            pairs = [(i, item) for i, item in enumerate(result.output) if responses.carriable(item)]
            items, refs = [item for _, item in pairs], [(request_id, i) for i, _ in pairs]
            if len(pairs) < len(result.output):
                items = [unbound(item) for item in items]
                refs = [ref + (UNBOUND,) if item.get('type') in UNBOUND_TYPES else ref for ref, item in zip(refs, items)]
        compaction = max((k for k, item in enumerate(items) if responses.is_compaction(self.profile, item)),
                         default=None)
        return Turn(request=request_id, history_len=history_len, sent=sent, reply=returned, items=items, refs=refs,
                    compaction=compaction, usage=common, injected=injected, role=role, opening=opening,
                    answers=answers, call=call)

    def _commit(self, conversation, how, turn, history, consumed_notice):
        with self.lock:
            conversation.turns.append(turn)
            conversation.history_sha = digest(history)
            if consumed_notice:
                conversation.notice_pending = False
            if turn.compaction is not None and self.profile.compaction_mode == 'server':
                conversation.compacted = (len(conversation.turns) - 1, turn.compaction)
                conversation.window = conversation.window_refs = None     # the newest compaction wins
                conversation.notice_pending = True
            if how != 'continue':
                key = (conversation.lane, conversation.phase, conversation.position, conversation.role)
                self.conversations.setdefault(key, []).append(conversation)
        event(self.output / 'CHAINS.jsonl', 'turn', conversation=conversation.id, how=how, request=turn.request,
              turn=len(conversation.turns) - 1, compaction=turn.compaction is not None,
              continued_from=conversation.continued_from)

    def _compact(self, conversation, history, scope, seed, estimate, reason='threshold'):
        """/responses/compact before this request on the chain so far (without the pinned copy of the task and
        without this request); its window is used as is from now on. reason: 'threshold' (endpoint mode) or
        'safety' (any mode: the request would otherwise pass the input hard cap). Returns the same conversation.
        v8, native tools: when the chain ends with a call (the result is this request's user text), the last reply's
        own items stay out of the compaction and follow the returned window, so the result has its call (as Codex's
        skill route does); nothing else to compact: no call, None."""
        items, refs = self._context(conversation, history)
        if conversation.is_compacted and self.profile.compaction_pin_task and refs and refs[0] is None:
            items, refs = items[1:], refs[1:]
        tail_items, tail_refs = [], []
        if self.tools:
            try:
                calls = native_tools.validate_history(items)
            except ToolProtocolError as exc:
                raise InfrastructureFailure(f'The chain breaks the call/result pairing: {exc}') from exc
            if calls:
                cut = self._tail(items)
                items, refs, tail_items, tail_refs = items[:cut], refs[:cut], items[cut:], refs[cut:]
        if not items:
            event(self.output / 'CHAINS.jsonl', 'compaction_skipped', conversation=conversation.id, reason=reason,
                  note='nothing before the last reply to compact')
            return None
        body = responses.compact_body(self.profile, items)
        reservation = dict(input=estimate, output=self.profile.output_cap)
        request_id, root = self._new_request(dict(
            kind='compact', compact_reason=reason, **scope, seed=seed,
            chain=dict(conversation=conversation.id, turn=len(conversation.turns), history_len=len(history),
                       history_sha256=digest(history), tail=[list(r) for r in tail_refs]),
            body=self._stored_body(body, refs), body_sha256=hashlib.sha256(encoded(body)).hexdigest(),
            input_reservation=estimate, output_reservation=self.profile.output_cap, input_estimate='local estimate'))

        def reader(profile, response):           # a compact answer has an output window and usage, no status
            return responses.read(profile, dict(response, status='completed',
                                                model=response.get('model') or profile.model))
        try:
            done = self._send('compact', root, request_id, body, reservation, responses.compact)
            result, common, base, ledger = self._settle(root, request_id, done, reservation, reader, scope)
            window = [(i, item) for i, item in enumerate(result.output) if responses.carriable(item)]
            self._claim(root / 'OUTCOME.json', dict(base, **ledger, status='completed', usage_raw=result.usage,
                                                    usage=common, window_items=len(window), compact_reason=reason,
                                                    window_chars=sum(len(json.dumps(i)) for _, i in window)))
            event(self.output / 'REQUESTS.jsonl', 'outcome', request_id=request_id, state=ledger['state'],
                  status='compacted')
        finally:
            self._land(request_id)
        if ledger['state'] == 'known_no_usage':
            self.fatal.set()
            raise InfrastructureFailure('A compact answer without a usable usage report: kept in its receipt, its '
                                        'window unused, booked at its reservation')
        with self.lock:
            conversation.window = [item for _, item in window] + tail_items
            conversation.window_refs = [(request_id, i) for i, _ in window] + tail_refs
            conversation.window_turn, conversation.window_request = len(conversation.turns), request_id
            conversation.compacted = None
            conversation.notice_pending = True
        event(self.output / 'CHAINS.jsonl', 'safety_compaction' if reason == 'safety' else 'endpoint_compaction',
              conversation=conversation.id, request=request_id, window_items=len(window),
              covers_turns=len(conversation.turns))
        return conversation

    def _chat_dialect(self, role, phase, position, seed, system, user, history, framework):
        """A chat provider: the framework's text history as messages (the framework folds; no chain)."""
        scope = dict(phase=phase, position=position, role=role)
        messages = chat_dialect.messages(system, history, user)
        estimate = self.estimator.count(messages)
        body = chat_dialect.body(self.profile, messages, seed=seed, temperature=framework['temperature'],
                                 top_p=framework['top_p'])
        reservation = dict(input=estimate, output=self.profile.output_cap)
        request_id, root = self._new_request(dict(
            kind='turn', **scope, seed=seed, model_alias=protocol.ROLE_ALIAS + role, framework=framework,
            chain=None, body=body, body_sha256=hashlib.sha256(encoded(body)).hexdigest(),
            input_reservation=estimate, output_reservation=self.profile.output_cap, input_estimate='local estimate'))
        if estimate > self.profile.input_hard_cap:
            self._fail(root, request_id, 'not_sent', fatal=False, reason='input estimate over the hard cap', **scope)
            raise InfrastructureFailure('Input estimate exceeds the configured hard cap; not sent (infrastructure)')
        try:
            done = self._send('turn', root, request_id, body, reservation, chat_dialect.exchange)
            result, common, base, ledger = self._settle(root, request_id, done, reservation, chat_dialect.read,
                                                        scope)
            truncated = result.status == 'incomplete'
            outcome = dict(base, **ledger, status=result.status, incomplete_reason=result.incomplete_reason,
                           model=result.model, usage_raw=result.usage, usage=common)
            self._claim(root / 'OUTCOME.json', outcome)
            event(self.output / 'REQUESTS.jsonl', 'outcome', request_id=request_id, state=ledger['state'],
                  status=result.status)
        finally:
            self._land(request_id)
        if ledger['state'] == 'known_no_usage':
            self.fatal.set()
            raise InfrastructureFailure('A reply without a usable usage report: kept, not used, booked at its '
                                        'reservation')
        if result.status == 'failed':
            raise InfrastructureFailure('Unsupported finish reason: ' + str(result.error))
        return TRUNCATED if truncated else result.text

    # -- continuation from the records ------------------------------------------------------------------------
    def rebuild(self):
        """The conversations of this output's earlier requests, replayed from REQUEST/RECEIPT/OUTCOME in order, so
        a continued conversation gets exactly the chain it had (SPEC C: "续跑时要能从存档重建对话链")."""
        rows = []
        for path in (self.output / 'requests').glob('*/REQUEST.json'):
            request = json.loads(path.read_text())
            outcome_path = path.with_name('OUTCOME.json')
            if request.get('chain') is None or not outcome_path.is_file():
                continue
            outcome = json.loads(outcome_path.read_text())
            if outcome.get('state') != 'known':
                continue
            rows.append((request['seq'], path.parent.name, request, outcome))
        by_id, windows, outputs = {}, {}, {}
        for _seq, request_id, request, outcome in sorted(rows):
            receipt = json.loads((self.output / 'requests' / request_id / 'RECEIPT.json').read_text())['response']
            outputs[request_id] = receipt.get('output') or []
            chain = request['chain']
            if request['kind'] == 'compact':
                pairs = [((request_id, i), item) for i, item in enumerate(outputs[request_id])
                         if responses.carriable(item)]
                tail = [(tuple(ref), unbound(outputs[ref[0]][ref[1]]) if ref[2:] == [UNBOUND] else
                         outputs[ref[0]][ref[1]]) for ref in chain.get('tail') or ()]
                windows[request_id] = pairs + tail
                continue
            conversation = by_id.get(chain['conversation'])
            if conversation is None:
                if chain['how'] == 'fork' and chain['continued_from'] in by_id:
                    conversation = by_id[chain['continued_from']].fork(request['lane'], request['phase'],
                                                                      request['position'], request['role'])
                    conversation.id = chain['conversation']
                else:
                    conversation = Conversation(id=chain['conversation'], lane=request['lane'], phase=request['phase'],
                                                position=request['position'], role=request['role'],
                                                start_len=chain['start_len'], turns=[],
                                                history_sha=chain['history_sha256'])
                key = (conversation.lane, conversation.phase, conversation.position, conversation.role)
                self.conversations.setdefault(key, []).append(conversation)
                by_id[conversation.id] = conversation
            if chain.get('endpoint_compaction_now'):
                window = windows[chain['window_request']]
                conversation.window = [item for _, item in window]
                conversation.window_refs = [ref for ref, _ in window]
                conversation.window_turn, conversation.window_request = chain['window_turn'], chain['window_request']
                conversation.compacted = None
            result = responses.read(self.profile, receipt)
            truncated = result.status == 'incomplete' and result.incomplete_reason in self.profile.truncation_reasons
            if result.status != 'completed' and not truncated:
                continue
            last = request['body']['input'][-1]
            sent = last['output'] if last.get('type') == 'function_call_output' else last['content']
            returned, call, tool_error = self._decode(result, request.get('tool_kind'), truncated)
            if tool_error is not None:            # never chained when it was made
                continue
            turn = self._turn(request_id, chain['history_len'], sent, returned, result, truncated,
                              outcome.get('usage'), chain.get('injected_estimate', 0), role=request['role'],
                              opening=chain.get('opening', 'message'), answers=chain.get('answers') or '',
                              call=call)
            conversation.turns.append(turn)
            conversation.history_sha = chain['history_sha256']
            if chain.get('notice_consumed', chain.get('fold_notice') or chain.get('endpoint_compaction_now')):
                conversation.notice_pending = False
            if turn.compaction is not None and self.profile.compaction_mode == 'server':
                conversation.compacted = (len(conversation.turns) - 1, turn.compaction)
                conversation.window = conversation.window_refs = None
                conversation.notice_pending = True

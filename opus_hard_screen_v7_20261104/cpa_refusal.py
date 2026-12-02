"""opus_transfer_hybrid's clients (Haiku capped by verifier_cap, as before) with a Luna client that waits out CPA's own refusals.

A reply with every part of CPA's own refusal (protocol.CPA_REFUSAL_*: 503, Retry-After, an "auth_unavailable" message,
answered within seconds) was never forwarded upstream (opus-hard-screen2, CPA_PROXY_EVIDENCE_20261104.txt). It is booked
rejected at $0 and, when its Retry-After is short enough, the same request is sent again as a new attempt with its own
ledger row; each refusal is recorded in CPA_REFUSALS.jsonl. Every other ambiguous Luna reply stays unknown and is never
resent; lost() finds such a request behind a position's failure so the campaign can end only that position, and
incomplete() a known-incomplete reply (usage booked, never resent) the same way.

A stall ends after protocol.CPA_STALL_SECONDS (opus-hard-screen3: one stream hung 21 minutes): every wait for bytes,
before or after the reply headers, is bounded by that socket timeout, and a stream with nothing but keepalives for as
long is broken. Either ends the request unknown, as any other cut stream. LUNA_STREAMS.jsonl records, per request, when
the headers came and the longest silence, so the bound can be checked against normal requests.

Two layers on Actor turns (luna_incomplete_review_20261104): a reply that ends incomplete without any tool call is
discarded and the same turn sent once more per position with protocol.RECOVERY_NOTE appended (LUNA_RECOVERIES.jsonl);
and a `stop` tool is offered beside program and done. A stop call is never executed: it is recorded
(ACTOR_STOPS.jsonl) and raised as ActorStop, which the position ends normally and grades as is.

A request whose estimated input exceeds the client's hard bound (opus-hard-screen5: a 1.36 MB program output) has its
oversized observations trimmed, newest first, to their first and last protocol.OBSERVATION_KEEP_CHARS characters around
protocol.OBSERVATION_NOTE until it fits (OBSERVATION_TRIMS.jsonl). Only that request changes; one still too large is
never sent, and too_large() lets the campaign end only its position.
"""
import copy
import json
from pathlib import Path
import threading
import time

from model_providers_v2 import responses
from model_providers_v2.http import Client as HTTPClient, NotSent, Broken
from model_providers_v2.profile import load_key
from rsiagent_return_v3.records import event
from rsi_share_v33.client import Client as LunaClient, CPAError, KnownIncompleteAssessment, ROUTE, estimate
from opus_transfer_hybrid_20261102 import transport as hybrid
from opus_transfer_hybrid_20261102.budget import CombinedBudget, LedgerProxy
from opus_transfer_hybrid_20261102.recording import RecordedOpener
from opus_git_stagger_v1_20261103 import verifier_cap
from . import protocol as p


class CPARefused(NotSent):
    """CPA answered by itself (no usable account) and forwarded nothing upstream."""
    def __init__(self, retry_after, message, elapsed):
        super().__init__(f'CPA refused locally; Retry-After {retry_after} s')
        self.retry_after, self.message, self.elapsed = retry_after, message, elapsed


def refusal(reply):
    """CPARefused when a non-stream reply has every part of CPA's own refusal, else None."""
    if getattr(reply, 'status', None) != p.CPA_REFUSAL_STATUS or hasattr(reply, 'events'):
        return None
    body = reply.body if isinstance(reply.body, dict) else {}
    error = body.get('error') if isinstance(body.get('error'), dict) else {}
    message = error.get('message')
    after = str((reply.headers or {}).get('retry-after', '')).strip()
    if (not isinstance(message, str) or not message.startswith(p.CPA_REFUSAL_PREFIX)
            or not after.isdigit() or int(after) <= 0 or not 0 <= reply.elapsed <= p.CPA_REFUSAL_MAX_ELAPSED):
        return None
    return CPARefused(int(after), message[:400], reply.elapsed)


class RefusalAwareHTTP:
    """The parent's per-request HTTP client; a refusal is raised as NotSent before it can be booked unknown."""
    def __init__(self, profile, inner=None, *, streams=None, clock=time.monotonic):
        self.profile, self.inner, self.local = profile, inner, threading.local()
        self.streams, self.clock = streams, clock

    def call(self, *args, **kwargs):
        inner = self.inner or HTTPClient(self.profile.base_url, load_key(self.profile))
        # The socket timeout bounds every wait for bytes: the reply headers and each later read of the stream.
        kwargs['timeout'] = min(kwargs.get('timeout', p.CPA_STALL_SECONDS), p.CPA_STALL_SECONDS)
        started = self.clock()
        try:
            reply = inner.call(*args, **kwargs)
        except BaseException as exc:
            self.note(outcome='no_reply', error=type(exc).__name__, header_seconds=self.clock()-started)
            raise
        refused = refusal(reply)
        if refused is not None:
            self.local.refused = refused
            raise refused
        if hasattr(reply, 'events'):
            return TimedStream(reply, self, self.clock()-started)
        return reply

    def note(self, **fields):
        if self.streams is not None:
            route = dict(ROUTE.get() or {})
            event(Path(self.streams), 'luna_stream', **{k: round(v, 3) if isinstance(v, float) else v
                                                         for k, v in fields.items()},
                  **{k: route[k] for k in ('position', 'phase') if k in route})

    def take(self):
        refused, self.local.refused = getattr(self.local, 'refused', None), None
        return refused


class TimedStream:
    """The reply stream, recording when its headers came and its longest silence; nothing but keepalives for
    CPA_STALL_SECONDS breaks it (the parent books the request unknown, never resent)."""
    def __init__(self, inner, http, header_seconds):
        self.inner, self.http, self.header_seconds = inner, http, header_seconds

    def __getattr__(self, key):
        return getattr(self.inner, key)

    def events(self):
        clock = self.http.clock
        last = progress = clock()
        gap, count, kind, error = 0., 0, None, None
        try:
            for item in self.inner.events():
                now = clock()
                gap, last = max(gap, now-last), now
                if item.get('type') != 'keepalive':
                    progress, count, kind = now, count+1, item.get('type')
                elif now-progress > p.CPA_STALL_SECONDS:
                    raise Broken(f'no stream progress for {p.CPA_STALL_SECONDS} s')
                yield item
        except GeneratorExit:
            raise
        except BaseException as exc:
            error = type(exc).__name__
            raise
        finally:
            self.http.note(outcome=kind or 'none', error=error, header_seconds=self.header_seconds,
                           max_gap_seconds=max(gap, clock()-last), events=count)


STOP_TOOL = {'type': 'function', 'name': 'stop', 'description': p.STOP_DESCRIPTION, 'strict': True,
             'parameters': {'type': 'object', 'additionalProperties': False, 'required': ['reason'],
                            'properties': {'reason': {'type': 'string', 'description': p.STOP_REASON_DESCRIPTION}}}}


class ActorStop(RuntimeError):
    """The Actor called stop: it ends its own attempt without claiming success; the position is graded as is."""
    def __init__(self, request_id, position, reason):
        super().__init__(f'Actor stopped; receipt={request_id}')
        self.request_id, self.position, self.reason = request_id, position, reason


def stopped(exc):
    """The ActorStop behind an exception, through any wrapping, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, ActorStop):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def too_large(exc):
    """Whether a Luna request too large to send (never sent, zero cost) is behind an exception."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, CPAError) and exc.outcome == 'local_input_bound_exceeded':
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


def trim_observations(items, fits):
    """Oversized observations keep their first and last kept characters around the note, newest first, until fits()."""
    items, trims, keep = copy.deepcopy(list(items)), [], p.OBSERVATION_KEEP_CHARS
    for index in range(len(items)-1, -1, -1):
        if fits(items):
            break
        item = items[index]
        if not isinstance(item, dict):
            continue
        key = ('output' if item.get('type') == 'function_call_output' else
               'content' if item.get('type') == 'message' and item.get('role') == 'user' else None)
        text = item.get(key) if key else None
        if not isinstance(text, str) or len(text) <= 2*keep+len(p.OBSERVATION_NOTE)+100:
            continue
        omitted = len(text)-2*keep
        item[key] = text[:keep]+p.OBSERVATION_NOTE.format(omitted=omitted)+text[-keep:]
        trims.append(dict(index=index, kind=item.get('type'), original_chars=len(text), omitted_chars=omitted))
    return items, trims


def actor_turn(route, tools):
    """An Actor action request: the target's assessment turn offering program and done."""
    names = {t.get('name') for t in tools or [] if isinstance(t, dict)}
    return (route.get('framework_role') == 'target' and route.get('phase') == 'assessment'
            and bool(route.get('position')) and {'program', 'done'} <= names and 'stop' not in names)


class Luna(LunaClient):
    """The frozen CPA client; only a CPA refusal is waited out and sent again, as a new attempt."""
    def __init__(self, *, refusals=None, streams=None, recoveries=None, stops=None, trims=None, sleep=time.sleep,
                 **kwargs):
        super().__init__(**kwargs)
        self.http = RefusalAwareHTTP(self.profile, self.http, streams=streams)
        self.refusals, self.sleep = refusals, sleep
        self.recoveries, self.stops, self.trims = recoveries, stops, trims
        self.recovered, self.mutex = {}, threading.Lock()

    def generate(self, **kwargs):
        route = dict(ROUTE.get() or {})
        actor = actor_turn(route, kwargs.get('tools'))
        if actor:
            kwargs['tools'] = list(kwargs['tools'])+[copy.deepcopy(STOP_TOOL)]
        self.fit(kwargs, route)
        while True:
            try:
                result = self.refusing(**kwargs)
            except KnownIncompleteAssessment as exc:
                if not actor or not self.recover(exc, route):
                    raise
                kwargs['items'] = list(kwargs['items'])+[responses.message('user', p.RECOVERY_NOTE)]
                continue
            call = next((o for o in result.output if o.get('type') == 'function_call' and o.get('name') == 'stop'),
                        None) if actor else None
            if call is None:
                return result
            try:
                reason = str(json.loads(call.get('arguments') or '{}').get('reason', ''))
            except (ValueError, AttributeError):
                reason = ''
            if self.stops is not None:
                event(Path(self.stops), 'actor_stop', request_id=result.request_id, position=route['position'],
                      lane=route.get('lane'), reason=reason[:2000], executed=False)
            raise ActorStop(result.request_id, route['position'], reason)

    def fit(self, kwargs, route):
        """Trim this request's oversized observations only when it would exceed the client's hard input bound."""
        def size(items):
            return estimate(self.body(kwargs['system'], items, kwargs.get('tools'), cache_key=kwargs.get('cache_key')))
        before = size(kwargs['items'])
        if before <= self.profile.input_hard_cap:
            return
        items, trims = trim_observations(kwargs['items'], lambda x: size(x) <= self.profile.input_hard_cap)
        if not trims:
            return
        kwargs['items'] = items
        if self.trims is not None:
            event(Path(self.trims), 'observation_trim', position=route.get('position'), lane=route.get('lane'),
                  phase=route.get('phase'), role=route.get('framework_role'), trims=trims, bound_before=before,
                  bound_after=size(items), cap=self.profile.input_hard_cap)

    def recover(self, exc, route):
        """Whether this incomplete reply earns the position's one corrective turn: it called no tool at all."""
        try:
            output = json.loads((self.output/'requests'/exc.request_id/'RECEIPT.json').read_text()).get('output')
        except (OSError, ValueError, TypeError, AttributeError):
            return False
        if not isinstance(output, list) or any(o.get('type') == 'function_call' for o in output if isinstance(o, dict)):
            return False
        position = route['position']
        with self.mutex:
            if self.recovered.get(position, 0) >= p.RECOVERIES_PER_POSITION:
                return False
            self.recovered[position] = self.recovered.get(position, 0)+1
        if self.recoveries is not None:
            kinds = {}
            for o in output:
                kinds[o.get('type')] = kinds.get(o.get('type'), 0)+1
            event(Path(self.recoveries), 'luna_recovery', request_id=exc.request_id, position=position,
                  lane=route.get('lane'), items=kinds, note=p.RECOVERY_NOTE)
        return True

    def refusing(self, **kwargs):
        for attempt in range(1, p.CPA_REFUSALS_PER_REQUEST+2):
            self.http.take()
            try:
                return super().generate(**kwargs)
            except CPAError as exc:
                refused = self.http.take()
                if exc.outcome != 'not_sent' or refused is None:
                    raise
                wait = refused.retry_after+1
                # A long Retry-After (no usable account for minutes) is still a known refusal, but not waited out.
                final = (attempt > p.CPA_REFUSALS_PER_REQUEST or refused.retry_after > p.CPA_RETRY_AFTER_MAX
                         or self.clock()+wait >= self.deadline)
                if self.refusals is not None:
                    route = dict(ROUTE.get() or {})
                    event(Path(self.refusals), 'cpa_refusal', request_id=exc.request_id, attempt=attempt,
                          retry_after=refused.retry_after, elapsed_seconds=round(refused.elapsed, 3),
                          message=refused.message, wait_seconds=0 if final else wait, final=final,
                          **{k: route[k] for k in ('lane', 'phase', 'position', 'framework_role') if k in route})
                if final:
                    raise
                self.pause(wait)

    def pause(self, seconds):
        # Waiting before a new attempt is admission; the refused attempt was never forwarded upstream.
        end = self.clock()+seconds
        while True:
            self.guard()
            left = end-self.clock()
            if left <= 0:
                return
            self.sleep(min(1., left))


def lost(exc):
    """The request id of an unknown Luna request behind an exception, through any wrapping, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, CPAError) and exc.outcome == 'unknown' and exc.request_id:
            return exc.request_id
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def incomplete(exc):
    """The request id of a known-incomplete Luna reply behind an exception (usage booked, never resent), or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, KnownIncompleteAssessment):
            return exc.request_id
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def create_clients(output, *, run_id, limits, deadline, guard=lambda: None,
                   ledger_paths=None, luna_http=None, haiku_opener=None, clock=None, sleep=time.sleep):
    """Only an authorized runtime calls this; construction registers both provider budgets, no generation."""
    clock = clock or time.time
    root = Path(output)
    seconds = deadline-clock()
    if seconds <= 0:
        raise ValueError('Expired original run clock')
    params = dict(run_id=run_id, line='opus', **limits, max_seconds=seconds, clock=clock)
    ledger_paths = ledger_paths or {}
    luna = Luna(profile=hybrid.HERE/'luna-cpa.toml', output=root/'luna', guard=guard,
                ledger_path=ledger_paths.get('luna'), http=luna_http, refusals=root/'CPA_REFUSALS.jsonl',
                streams=root/'LUNA_STREAMS.jsonl', recoveries=root/'LUNA_RECOVERIES.jsonl',
                stops=root/'ACTOR_STOPS.jsonl', trims=root/'OBSERVATION_TRIMS.jsonl', sleep=sleep, **params)
    haiku = hybrid.ClaudeClient(config=hybrid.HERE/'haiku-5-5.toml', ledger_path=ledger_paths.get('haiku'),
                                opener=haiku_opener, **params)
    combined = CombinedBudget(dict(luna=luna.ledger.path, haiku=haiku.ledger.path), run_id, root,
                              **limits, deadline=min(deadline, luna.deadline, haiku.deadline), guard=guard, clock=clock)
    luna.ledger = LedgerProxy(luna.ledger, 'luna', combined)
    haiku.ledger = LedgerProxy(haiku.ledger, 'haiku', combined, root/'haiku')
    haiku.opener = RecordedOpener(haiku.opener, root/'haiku')
    verifier_cap.adopt(haiku, root/'CAP_TRUNCATIONS.jsonl')
    return luna, haiku, combined

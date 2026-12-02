"""The OpenAI Responses dialect, complete (rsi_share_v7/SPEC.zh-CN.md C, D; user, 2026-10-29: "我们就是要用 response
api", "既然不进共享记忆和经验，那就用OpenAI的compact吧").

body(): instructions, input items, the output cap and every configured parameter; server compaction as
context_management when the profile says so; temperature, top_p and seed only when the profile sends them.
exchange(): one request in background + stream mode. It keeps the response id and the last sequence_number; when
the stream breaks it resumes with GET /responses/{id}?stream=true&starting_after=N, then polls GET /responses/{id}
until the status is neither queued nor in_progress. A recovered answer is a known result, marked as recovered; it is
not a resend. The generation deadline (request_deadline_seconds) starts when the response id is known; at the
deadline it calls POST /responses/{id}/cancel and keeps the terminal state that comes back. Unknown: no response id,
the id not found (or expired), or no terminal state; also a 5xx or 408 on the create itself, since in background mode
the response may exist and be billed (the frozen NRP broker treated every 5xx and 408 as unknown too). While
resuming or polling, a 5xx, 408 or 429 on the GET is waited out with backoff until the deadline (a GET by id is not
a resend). 429 on a create waits (retry-after, else 30 s doubling, each wait at most 10 minutes unless the server
asks for longer) and retries within retry_attempts and its own total wait (retry_wait_total_seconds), apart from the
generation deadline; every attempt goes to record(). Any other non-200 is returned as a known HTTP error.
compact(): POST /responses/compact, each accepted attempt with the full deadline; its output window is used as is;
the same 429 waits and the same 5xx/408 rule.
A stop (Flight; rsi_share_v7 round 3: "cancel every in-flight background response by its id ... a cancel is not a
resend"): a request still in a rate-limit wait gives up unsent (not_sent, stopped); one with a response id is
cancelled by id once (POST /responses/{id}/cancel, whichever side asks first), then looked up at most STOP_POLLS
times; the terminal state is kept as a known result (a cancelled response, with or without usage), else unknown.
Each stop step is bounded: 30 + 3 x (2 + 20) = 96 s at most. The create is never sent again.
Field names the official pages leave open (event names, the compaction item type, usage fields, incomplete
reasons) are read tolerantly here and checked by rsi_share_v7/live_probe.py.
"""
import copy
import dataclasses
import email.utils
import threading
import time
from collections import Counter

from .http import Broken, NotSent

TERMINAL = ('completed', 'incomplete', 'failed', 'cancelled')
ACTIVE = ('queued', 'in_progress')
TERMINAL_EVENTS = ('response.completed', 'response.incomplete', 'response.failed', 'response.cancelled')
CREATE, COMPACT = '/responses', '/responses/compact'
STOP_CANCEL_SECONDS = 30.0                                     # a stop's one cancel by id
STOP_POLLS, STOP_POLL_SECONDS, STOP_POLL_GAP = 3, 20.0, 2.0    # then at most three lookups
STOP_SLICE = 0.5                                               # a rate-limit wait looks for a stop this often
# v2: a stream whose response id is known and that delivers only keepalives (no numbered event) for this long is
# no longer read; the response is looked up by id instead (opus-rsi3: a resumed stream sent keepalives for about 38
# minutes after the reply had ended, so neither the idle timeout nor the deadline check fired in time).
NO_PROGRESS_SECONDS = 120.0


def message(role, text):
    """A plain text message item (the framework's own text for a turn)."""
    return {'type': 'message', 'role': role, 'content': text}


def body(profile, instructions, items, *, seed=None, temperature=None, top_p=None):
    out = dict(model=profile.model, instructions=instructions, input=list(items))
    out[profile.output_field] = profile.output_cap
    out.update(copy.deepcopy(profile.reasoning))
    out.update(copy.deepcopy(profile.params))
    if profile.send_temperature and temperature is not None:
        out['temperature'] = temperature
    if profile.send_top_p and top_p is not None and top_p >= 0:
        out['top_p'] = top_p
    if profile.send_seed and seed is not None:
        out['seed'] = seed
    if profile.compaction_mode == 'server':
        out['context_management'] = [{'type': 'compaction', 'compact_threshold': profile.compaction_threshold}]
    return out


def compact_body(profile, items):
    return dict(model=profile.model, input=list(items))


def is_compaction(profile, item):
    return isinstance(item, dict) and item.get('type') in profile.compaction_item_types


def carriable(item):
    """An output item that can go back as input with store=false: a reasoning item needs its encrypted content."""
    return isinstance(item, dict) and not (item.get('type') == 'reasoning' and not item.get('encrypted_content'))


@dataclasses.dataclass
class Result:
    id: str
    status: str
    model: str
    text: str
    output: list
    incomplete_reason: object
    error: object
    usage: object
    compaction_index: object      # index in output of the last compaction item, or None
    refusal: bool


def read(profile, response):
    """The parts of a Response object the transport uses; ValueError when it is not one."""
    if not isinstance(response, dict) or not isinstance(response.get('status'), str):
        raise ValueError('not a response object')
    output = response.get('output') or []
    if not isinstance(output, list):
        raise ValueError('output is not a list')
    texts, refusal, compaction = [], False, None
    for index, item in enumerate(output):
        if not isinstance(item, dict):
            raise ValueError('output item is not an object')
        if is_compaction(profile, item):
            compaction = index
        if item.get('type') == 'message' and item.get('role', 'assistant') == 'assistant':
            content = item.get('content') or []
            for part in content if isinstance(content, list) else []:
                if isinstance(part, dict) and part.get('type') == 'output_text' and isinstance(part.get('text'), str):
                    texts.append(part['text'])
                elif isinstance(part, dict) and part.get('type') == 'refusal':
                    refusal = True
    details = response.get('incomplete_details')
    return Result(id=response.get('id'), status=response['status'], model=response.get('model') or '',
                  text=''.join(texts), output=output,
                  incomplete_reason=details.get('reason') if isinstance(details, dict) else None,
                  error=response.get('error'), usage=response.get('usage'), compaction_index=compaction,
                  refusal=refusal)


class Events:
    """What a (resumed) stream has delivered: the response id, the cursor, finished items, the terminal response."""

    def __init__(self):
        self.response_id, self.last_sequence, self.terminal = None, None, None
        self.items, self.kinds, self.errors, self.count = {}, Counter(), [], 0

    def feed(self, event):
        if not isinstance(event, dict):
            return
        kind = event.get('type')
        self.kinds[kind] += 1
        sequence = event.get('sequence_number')
        if kind == 'keepalive' or sequence is None:
            pass                                    # keepalives use connection counters, not stored positions
        elif self.last_sequence is not None and sequence <= self.last_sequence:
            return                                  # already seen (a resumed stream starting too early)
        else:
            self.last_sequence = sequence
        self.count += 1
        response = event.get('response')
        if isinstance(response, dict) and response.get('id') and not self.response_id:
            self.response_id = response['id']
        if kind == 'response.output_item.done' and isinstance(event.get('item'), dict):
            self.items[event.get('output_index', len(self.items))] = event['item']
        if kind == 'error':
            self.errors.append({k: event.get(k) for k in ('code', 'message', 'param')})
        if kind in TERMINAL_EVENTS and isinstance(response, dict):
            self.terminal = response

    def final(self):
        """The terminal response; its output filled from finished items if it came without one."""
        response = dict(self.terminal)
        if not response.get('output') and self.items:
            response['output'] = [self.items[k] for k in sorted(self.items)]
            response['_output_assembled_from_events'] = True
        return response

    def record(self):
        return dict(response_id=self.response_id, last_sequence=self.last_sequence, events=self.count,
                    kinds=dict(self.kinds), errors=self.errors, terminal=self.terminal is not None)


@dataclasses.dataclass
class Exchange:
    state: str                       # known | known_http_error | unknown | not_sent
    response: object = None          # the final Response object (known)
    reply: object = None             # the HTTP reply (known_http_error, or an unknown 5xx/408)
    response_id: object = None
    last_sequence: object = None
    recovered: object = None         # None | 'resume' | 'poll' | 'cancel'
    reason: str = ''
    attempts: int = 0
    rate_limited: int = 0
    stream: dict = dataclasses.field(default_factory=dict)
    rate_limit_wait: float = 0.0     # seconds spent waiting out 429s before the request was accepted
    include_dropped: bool = False    # the poll had to drop include[] (a 400): no encrypted reasoning came back
    stopped: bool = False            # a stop ended it (Flight): abandoned unsent, or cancelled by id


def unknown_status(status):
    """A status after which the provider may have started (and may bill) the work: 5xx and 408."""
    return status == 408 or 500 <= status <= 599


def transient_lookup(status):
    """A GET by id worth repeating: the provider or its edge is busy, the response may still be there."""
    return status in (408, 429) or 500 <= status <= 599


def retry_after(headers):
    """Seconds from retry-after-ms or retry-after (seconds or an HTTP date); None when absent."""
    value = headers.get('retry-after-ms')
    if value is not None:
        try:
            return max(0.0, float(value) / 1000)
        except ValueError:
            pass
    value = headers.get('retry-after')
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            return max(0.0, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def retry_delay(profile, headers, attempt):
    """Cap our backoff, but never shorten the server's minimum Retry-After."""
    backoff = min(profile.retry_max, profile.retry_initial * profile.retry_factor ** (attempt - 1))
    after = retry_after(headers) if profile.retry_honor_after else None
    return max(backoff, after or 0.0)


def retryable(profile, reply):
    if reply.status not in profile.retry_statuses:
        return False
    error = reply.body.get('error') if isinstance(reply.body, dict) else None
    code = error.get('code') if isinstance(error, dict) else None
    return code not in profile.retry_never_codes


def _http_record(reply):
    return dict(status=reply.status, headers=reply.headers,
                **({'body': reply.body, 'text': reply.text} if reply.status != 200 else {}))


class Stopped(Exception):
    """A stop before the request was accepted (before the first attempt or in a rate-limit wait): never sent."""


class Flight:
    """One exchange as a stop sees it from another thread. stopping() says whether a stop was asked. The exchange
    reports here its response id and the stream it is reading. cancel() sends POST /responses/{id}/cancel once,
    whichever side asks first (the other waits for that answer), within STOP_CANCEL_SECONDS, and keeps a terminal
    answer; interrupt() shuts the open stream's socket so a silent read wakes. A cancel is not a resend."""

    def __init__(self, stopping=lambda: False):
        self.stopping, self.lock = stopping, threading.Lock()
        self.run = self.response_id = self.stream = self.cancelled = None
        self.cancel_sent, self.cancel_done = False, threading.Event()

    def stopped(self):
        return bool(self.stopping())

    def cancel(self, timeout=STOP_CANCEL_SECONDS):
        """The terminal Response the cancel answered with, or None (no id yet, no answer, or not terminal)."""
        with self.lock:
            run, response_id, first = self.run, self.response_id, not self.cancel_sent
            if run is None or not response_id:
                return None
            self.cancel_sent = True
        if not first:
            self.cancel_done.wait(timeout + 5)
            return self.cancelled
        try:
            reply, started = run.call('cancel_on_stop', 'POST', f'/responses/{response_id}/cancel', timeout=timeout)
            status = reply.body.get('status') if isinstance(reply.body, dict) else None
            run.record('cancel_on_stop', outcome='terminal' if status in TERMINAL else 'not_terminal',
                       response_status=status, elapsed=round(run.clock() - started, 3), **_http_record(reply))
            if reply.status == 200 and status in TERMINAL:
                self.cancelled = reply.body
        except (NotSent, Broken):
            pass                                        # recorded by run.call; the lookups follow
        finally:
            self.cancel_done.set()
        return self.cancelled

    def interrupt(self):
        stream = self.stream
        if stream is not None and hasattr(stream, 'interrupt'):
            stream.interrupt()


class _Run:
    """The state of one exchange: two clocks, the attempt count and the record callback. Rate-limit waiting has its
    own window (retry_wait_total_seconds from the first attempt); the generation deadline starts at begin(), when the
    response id is known (a compact attempt: when it is accepted), so 429 waits never eat generation time."""

    def __init__(self, client, profile, record, sleep, clock, flight=None):
        self.client, self.profile, self.record, self.sleep, self.clock = client, profile, record, sleep, clock
        self.flight = flight
        if flight is not None:
            flight.run = self
        self.wait_until = clock() + profile.retry_wait_total_seconds
        self.deadline = None
        self.attempts = self.rate_limited = 0
        self.waited = 0.0
        self.include_dropped = False
        self.recorded_rejection = None
        self.recorded_rejection_attempt = None
        self.read_outcome = None                    # v2: how the last stream read ended (_read)

    def begin(self):
        if self.deadline is None:
            self.deadline = self.clock() + self.profile.request_deadline_seconds

    def remaining(self):
        if self.deadline is None:
            return self.profile.request_deadline_seconds
        return self.deadline - self.clock()

    def timeout(self):
        return max(0.001, min(self.profile.idle_seconds, self.remaining()))

    def stopped(self):
        return self.flight is not None and self.flight.stopped()

    def identify(self, response_id):
        """The response id, once known: the generation deadline starts; a stop can now cancel it by id."""
        self.begin()
        if self.flight is not None and response_id:
            self.flight.response_id = response_id

    def pause(self, seconds):
        """sleep(seconds), in slices when a stop can end the wait; False when a stop ended it."""
        if self.flight is None:
            self.sleep(seconds)
            return True
        left = seconds
        while left > 0:
            if self.stopped():
                return False
            step = min(STOP_SLICE, left)
            self.sleep(step)
            left -= step
        return not self.stopped()

    def call(self, kind, method, path, body=None, *, stream=False, timeout=None):
        """One HTTP attempt with its record; NotSent / Broken recorded and re-raised."""
        self.attempts += 1
        started = self.clock()
        try:
            reply = self.client.call(method, path, body, timeout=timeout or self.timeout(), stream=stream)
        except (NotSent, Broken) as exc:
            self.record(kind, outcome='not_sent' if isinstance(exc, NotSent) else 'broken',
                        error=str(exc), elapsed=round(self.clock() - started, 3))
            raise
        return reply, started

    def accepted(self, kind, method, path, body=None, *, stream=False, timeout=None):
        """An attempt repeated while it is rate limited: the reply that is not a retryable 429. Retries stay within
        retry_attempts and the wait window; the last 429 is then a known rejection, never an unknown result."""
        retries = 0
        while True:
            if self.stopped():
                raise Stopped('stopped before the request was accepted' + (' (in a rate-limit wait)' if retries
                                                                            else ''))
            # A sleep can overshoot; check the wait window again before any new HTTP attempt.
            if retries and self.clock() >= self.wait_until:
                return reply, started
            reply, started = self.call(kind, method, path, body, stream=stream, timeout=timeout)
            if reply.status == 200 or not retryable(self.profile, reply):
                return reply, started
            self.rate_limited += 1
            retries += 1
            if retries >= self.profile.retry_attempts:
                return reply, started            # the caller records this last 429 as the request's HTTP error
            delay = retry_delay(self.profile, reply.headers, retries)
            if self.clock() + delay >= self.wait_until:
                return reply, started            # no legal retry fits; retain the last known HTTP 429
            # Persist the known HTTP rejection before waiting. If sleep later
            # overshoots the deadline, the caller must not count it twice.
            self.record(kind, outcome='rate_limited', retry_in=round(delay, 3),
                        elapsed=round(self.clock() - started, 3), **_http_record(reply))
            self.recorded_rejection = reply
            self.recorded_rejection_attempt = self.attempts
            before = self.clock()
            self.pause(delay)                    # a stop here is seen at the top of the loop: never sent again
            self.waited += self.clock() - before

    def http_error(self, kind, reply):
        if reply is not self.recorded_rejection or self.recorded_rejection_attempt != self.attempts:
            self.record(kind, outcome='http_error', **_http_record(reply))

    def done(self, state, **fields):
        return Exchange(state=state, attempts=self.attempts, rate_limited=self.rate_limited,
                        rate_limit_wait=round(self.waited, 3), include_dropped=self.include_dropped, **fields)

    def refused(self, kind, reply):
        """A non-200 final reply: a 5xx or 408 is unknown (the work may exist); anything else a known HTTP error."""
        self.http_error(kind, reply)
        if unknown_status(reply.status):
            return self.done('unknown', reply=reply,
                             reason=f'HTTP {reply.status}: the provider may have started and billed the work')
        return self.done('known_http_error', reply=reply, reason=f'HTTP {reply.status}')

    def backoff(self, kind, reply, retries):
        """Wait before repeating a GET by id after a busy answer; never past the deadline."""
        if reply.status == 429:
            self.rate_limited += 1
        delay = retry_delay(self.profile, reply.headers, retries)
        self.record(kind, outcome='busy', retry_in=round(delay, 3), **_http_record(reply))
        self.pause(min(delay, max(0.0, self.remaining())))


def _read(run, kind, stream, events, started):
    """Read a stream into events until its terminal event, the deadline, a stop (once the id is known), a break or,
    v2, NO_PROGRESS_SECONDS of keepalives alone once the id is known ('no_progress'; the caller then polls by id).
    True when terminal; the outcome is kept in run.read_outcome."""
    outcome, error = 'ended', None
    progress = run.clock()
    if run.flight is not None:
        run.flight.stream = stream              # a stop elsewhere can wake a silent read (Flight.interrupt)
    try:
        for event in stream.events():
            before = events.last_sequence
            events.feed(event)
            if events.last_sequence != before:
                progress = run.clock()          # a numbered event the reader had not seen: progress
            if events.response_id:
                run.identify(events.response_id)    # the generation deadline starts with the response id
            if events.terminal is not None:
                outcome = 'terminal'
                break
            if events.response_id and run.stopped():
                outcome = 'stopped'
                break
            if run.remaining() <= 0:
                outcome = 'deadline'
                break
            if events.response_id and run.clock() - progress >= NO_PROGRESS_SECONDS:
                outcome = 'no_progress'
                break
    except Broken as exc:
        outcome, error = 'broken', str(exc)
    finally:
        if run.flight is not None:
            run.flight.stream = None
        stream.close()
    run.read_outcome = outcome
    run.record(kind, outcome=outcome, status=200, headers=stream.headers, error=error,
               elapsed=round(run.clock() - started, 3), **events.record())
    return events.terminal is not None


def _poll(run, response_id, events):
    """GET the response until it leaves queued/in_progress; (state, response or None, reason). A 400 to a GET with
    the profile's poll query (include[]=...) is answered by the same GET once without it: still a lookup by id; the
    answer then has no encrypted reasoning (Exchange.include_dropped). 401 and 403 end the lookup as unknown."""
    profile, retries = run.profile, 0
    query = ('?' + profile.poll_query) if profile.poll_query else ''
    while run.remaining() > 0:
        if run.stopped():
            return 'stopped', None, 'stopped'
        try:
            reply, started = run.call('poll', 'GET', f'/responses/{response_id}{query}')
        except (NotSent, Broken):
            run.pause(min(profile.poll_seconds, max(0.0, run.remaining())))
            continue
        status = reply.body.get('status') if isinstance(reply.body, dict) else None
        if reply.status == 200 and status in TERMINAL:
            run.record('poll', outcome='terminal', elapsed=round(run.clock() - started, 3), status=200,
                       response_status=status)
            return 'known', reply.body, ''
        if transient_lookup(reply.status) and (reply.status != 429 or retryable(profile, reply)):
            retries += 1
            run.backoff('poll', reply, retries)
            continue
        missing = reply.status in (404, 410) or (reply.status == 400 and 'expire' in str(reply.body).lower())
        if reply.status == 400 and query and not missing:
            run.record('poll', outcome='query_refused_retry_without', **_http_record(reply))
            query, run.include_dropped = '', True
            continue
        if reply.status != 200:
            run.record('poll', outcome='lookup_failed', **_http_record(reply))
            return 'unknown', None, (f'lookup failed with HTTP {reply.status} (not found or expired)' if missing
                                     else f'lookup refused with HTTP {reply.status}')
        run.record('poll', outcome='active', status=200, response_status=status)
        run.pause(min(profile.poll_seconds, max(0.0, run.remaining())))
    return 'deadline', None, 'request deadline reached'


def _stopped(run, response_id, events):
    """A stop with a known response id: cancel it by id (Flight.cancel: once, never a resend), then at most
    STOP_POLLS bounded lookups. A terminal state is a known result (a cancelled response, with or without usage),
    else unknown."""
    response = run.flight.cancel()
    query = ('?' + run.profile.poll_query) if run.profile.poll_query else ''
    for _ in range(STOP_POLLS if response is None else 0):
        run.sleep(STOP_POLL_GAP)
        try:
            reply, _ = run.call('poll_on_stop', 'GET', f'/responses/{response_id}{query}', timeout=STOP_POLL_SECONDS)
        except (NotSent, Broken):
            continue
        status = reply.body.get('status') if isinstance(reply.body, dict) else None
        run.record('poll_on_stop', outcome='terminal' if status in TERMINAL else 'after_cancel',
                   response_status=status, **_http_record(reply))
        if reply.status == 400 and query:
            query, run.include_dropped = '', True          # the same lookup once more, without include[]
        if reply.status == 200 and status in TERMINAL:
            response = reply.body
            break
    fields = dict(response_id=response_id, last_sequence=events.last_sequence, stream=events.record(), stopped=True)
    if response is not None:
        return run.done('known', response=response, recovered='stop_cancel', reason='stopped; cancelled by id',
                        **fields)
    return run.done('unknown', reason='stopped; no terminal state after the cancel', **fields)


def _cancel(run, response_id):
    """POST cancel at the deadline; the terminal state that comes back, else a few polls, else unknown."""
    profile = run.profile
    try:
        reply, _ = run.call('cancel', 'POST', f'/responses/{response_id}/cancel',
                            timeout=max(1.0, min(profile.idle_seconds, 60.0)))
    except (NotSent, Broken):
        return run.done('unknown', response_id=response_id, reason='deadline reached; cancel got no answer')
    status = reply.body.get('status') if isinstance(reply.body, dict) else None
    run.record('cancel', outcome='terminal' if status in TERMINAL else 'not_terminal', **_http_record(reply),
               response_status=status)
    if reply.status == 200 and status in TERMINAL:
        return run.done('known', response=reply.body, response_id=response_id, recovered='cancel',
                        reason='deadline reached; cancelled')
    query = ('?' + profile.poll_query) if profile.poll_query else ''
    for _ in range(3):
        run.sleep(profile.poll_seconds)
        try:
            reply, _ = run.call('poll', 'GET', f'/responses/{response_id}{query}', timeout=60.0)
        except (NotSent, Broken):
            continue
        status = reply.body.get('status') if isinstance(reply.body, dict) else None
        run.record('poll', outcome='terminal' if status in TERMINAL else 'after_cancel', **_http_record(reply),
                   response_status=status)
        if reply.status == 400 and query:
            query, run.include_dropped = '', True          # the same lookup once more, without include[]
        if reply.status == 200 and status in TERMINAL:
            return run.done('known', response=reply.body, response_id=response_id, recovered='cancel',
                            reason='deadline reached; cancelled')
    return run.done('unknown', response_id=response_id, reason='deadline reached; no terminal state after cancel')


def exchange(client, profile, request_body, *, record, sleep=time.sleep, clock=time.monotonic, flight=None):
    """One request, background + stream when the profile says so; an Exchange, never an exception from HTTP.
    flight: a Flight through which a stop from another thread ends it (module docstring)."""
    run = _Run(client, profile, record, sleep, clock, flight)
    stream_mode = bool(request_body.get('stream'))
    events = Events()
    try:
        reply, started = run.accepted('create', 'POST', CREATE, request_body, stream=stream_mode)
    except Stopped as exc:
        return run.done('not_sent', reason=str(exc), stopped=True)
    except NotSent as exc:
        return run.done('not_sent', reason=str(exc))
    except Broken as exc:
        return run.done('unknown', reason=f'no response id: {exc}')
    if reply.status != 200:
        return run.refused('create', reply)
    if stream_mode and hasattr(reply, 'events'):
        if _read(run, 'create', reply, events, started):
            return run.done('known', response=events.final(), response_id=events.response_id,
                            last_sequence=events.last_sequence, stream=events.record(), stopped=run.stopped())
    elif isinstance(reply.body, dict):
        events.response_id = reply.body.get('id')
        if events.response_id:
            run.identify(events.response_id)
        status = reply.body.get('status')
        run.record('create', outcome='terminal' if status in TERMINAL else 'accepted', status=200,
                   response_status=status, elapsed=round(run.clock() - started, 3))
        if status in TERMINAL:
            return run.done('known', response=reply.body, response_id=events.response_id)
    else:
        run.record('create', outcome='invalid_body', **_http_record(reply))
        return run.done('unknown', reason='a 200 answer that is neither a stream nor a response object')
    response_id = events.response_id
    if not response_id:
        return run.done('unknown', reason='the stream ended before a response id', stream=events.record())
    if not request_body.get('background'):
        return run.done('unknown', response_id=response_id, reason='a foreground stream broke; nothing to recover',
                        stream=events.record())
    run.identify(response_id)
    if run.stopped():
        return _stopped(run, response_id, events)
    # v2: a stream that went on with keepalives alone is not resumed (a resumed stream did the same in opus-rsi3);
    # the response is looked up by id at once
    if stream_mode and run.read_outcome != 'no_progress':
        busy = 0
        for _ in range(profile.resume_attempts):
            if run.remaining() <= 0 or run.stopped():
                break
            query = f'?stream=true&starting_after={events.last_sequence if events.last_sequence is not None else -1}'
            if profile.resume_query:
                query += '&' + profile.resume_query
            try:
                resumed, started = run.call('resume', 'GET', f'/responses/{response_id}{query}', stream=True)
            except (NotSent, Broken):
                continue
            if transient_lookup(resumed.status) and (resumed.status != 429 or retryable(profile, resumed)):
                busy += 1
                run.backoff('resume', resumed, busy)
                continue
            if resumed.status != 200 or not hasattr(resumed, 'events'):
                run.record('resume', outcome='refused', **_http_record(resumed))
                break
            if _read(run, 'resume', resumed, events, started):
                return run.done('known', response=events.final(), response_id=response_id, recovered='resume',
                                last_sequence=events.last_sequence, stream=events.record(), stopped=run.stopped())
            if run.read_outcome == 'no_progress':
                break                                   # v2: look it up by id instead of resuming again
    state, response, reason = _poll(run, response_id, events)
    if state == 'stopped':
        return _stopped(run, response_id, events)
    if state == 'known':
        return run.done('known', response=response, response_id=response_id, recovered='poll',
                        last_sequence=events.last_sequence, stream=events.record())
    if state == 'unknown':
        return run.done('unknown', response_id=response_id, reason=reason, last_sequence=events.last_sequence,
                        stream=events.record())
    done = _cancel(run, response_id)
    done.stream, done.last_sequence = events.record(), events.last_sequence
    return done


def compact(client, profile, request_body, *, record, sleep=time.sleep, clock=time.monotonic, flight=None):
    """POST /responses/compact (synchronous); its output window comes back in Exchange.response. It has no id to
    cancel: a stop ends only its rate-limit wait (not_sent); once accepted, it is waited for."""
    run = _Run(client, profile, record, sleep, clock, flight)
    try:
        reply, started = run.accepted('compact', 'POST', COMPACT, request_body,
                                      timeout=profile.request_deadline_seconds)
    except Stopped as exc:
        return run.done('not_sent', reason=str(exc), stopped=True)
    except NotSent as exc:
        return run.done('not_sent', reason=str(exc))
    except Broken as exc:
        return run.done('unknown', reason=f'compact got no answer: {exc}')
    if reply.status != 200:
        return run.refused('compact', reply)
    run.record('compact', outcome='answered', status=200, elapsed=round(run.clock() - started, 3))
    if not isinstance(reply.body, dict) or not isinstance(reply.body.get('output'), list):
        return run.done('unknown', reason='compact answered without an output window')
    return run.done('known', response=reply.body, response_id=reply.body.get('id'))

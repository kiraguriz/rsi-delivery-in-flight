"""A local fake of the OpenAI Responses and Chat Completions endpoints for offline tests and dry runs only.

It listens on 127.0.0.1 and never forwards anything. A brain decides each create: a Plan says what the HTTP
answer is (status, headers, error body, final response) and how the background stream behaves (all events, a drop
after some events, what a resume and the polls then find, or a response that never finishes until cancelled).
Every call is logged (method, path, body, whether the Authorization header matched), so tests can check the
request format and that nothing was resent.
"""
import dataclasses
import itertools
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclasses.dataclass
class Plan:
    status: int = 200
    error: dict = None                 # body of a non-200 answer
    headers: dict = dataclasses.field(default_factory=dict)
    response: dict = None              # the final Response object (or chat.completion)
    drop_after: int = None             # close the stream after this many events
    resume: str = 'ok'                 # ok | refuse (500) | missing (404) | busy_once (one 502, then ok)
                                       # | quota429 (a 429 with a never-retry code)
    # statuses seen before the final one; 'missing' = 404, 'expired400' = 400 "expired", 'forbidden403' = 403,
    # 'busy503' / 'busy429' = a busy answer to that GET
    polls: list = dataclasses.field(default_factory=list)
    hold: bool = False                 # never finishes; only cancel ends it
    cancel_event: bool = True          # a held stream that is cancelled ends with response.cancelled (else silent)
    include_refused: bool = False      # a GET by id with include[] gets 400; without it, no encrypted reasoning
    keepalive: bool = True
    chunks: list = None                # chat: stream these chunk dicts instead of a JSON body
    # v2 (opus-rsi3): the create stream (stall) or a resumed stream (resume_stall) sends every event but the
    # terminal one, then keepalives only (as SSE comment lines with comment_keepalive) until the client leaves;
    # a GET by id meanwhile finds the response finished
    stall: bool = False
    resume_stall: bool = False
    comment_keepalive: bool = False


def response(id_, *, model='fake-model', status='completed', output=(), usage=None, incomplete_reason=None,
             error=None):
    return {'id': id_, 'object': 'response', 'model': model, 'status': status, 'output': list(output),
            'usage': usage, 'error': error,
            'incomplete_details': {'reason': incomplete_reason} if incomplete_reason else None}


def message_item(text, n):
    return {'type': 'message', 'id': f'msg_{n}', 'role': 'assistant', 'status': 'completed',
            'content': [{'type': 'output_text', 'text': text, 'annotations': []}]}


def reasoning_item(n, encrypted=True):
    item = {'type': 'reasoning', 'id': f'rs_{n}', 'summary': []}
    if encrypted:
        item['encrypted_content'] = f'ENC-{n}'
    return item


def events_for(final, keepalive=True):
    """The SSE events of one background response, numbered from 0; keepalives carry no sequence number."""
    seq = itertools.count()
    head = dict(final, status='in_progress', output=[], usage=None)
    out = [{'type': 'response.created', 'sequence_number': next(seq), 'response': head}]
    if keepalive:
        out.append({'type': 'keepalive'})
    out.append({'type': 'response.in_progress', 'sequence_number': next(seq), 'response': head})
    for index, item in enumerate(final.get('output') or []):
        out.append({'type': 'response.output_item.added', 'sequence_number': next(seq), 'output_index': index,
                    'item': dict(item, status='in_progress')})
        if item.get('type') == 'message':
            for part in item.get('content') or []:
                if part.get('type') == 'output_text':
                    out.append({'type': 'response.output_text.delta', 'sequence_number': next(seq),
                                'output_index': index, 'delta': part['text']})
        out.append({'type': 'response.output_item.done', 'sequence_number': next(seq), 'output_index': index,
                    'item': item})
    kind = {'completed': 'response.completed', 'incomplete': 'response.incomplete', 'failed': 'response.failed',
            'cancelled': 'response.cancelled'}[final['status']]
    out.append({'type': kind, 'sequence_number': next(seq), 'response': final})
    return out


class FakeOpenAI:
    def __init__(self, brain=None, *, compact=None, chat=None, key='fake-key-for-tests', echo_auth=False):
        self.brain, self.compact_brain, self.chat_brain = brain, compact, chat
        self.key, self.echo_auth = key, echo_auth
        self.lock, self.log, self.stored = threading.Lock(), [], {}
        self.counter = itertools.count(1)
        self.closing = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_POST(self):
                fake.handle(self, 'POST')

            def do_GET(self):
                fake.handle(self, 'GET')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_address[1]}/v1'

    def close(self):
        self.closing.set()
        self.server.shutdown()
        self.server.server_close()

    def next_id(self, prefix='resp'):
        return f'{prefix}_{next(self.counter):05d}'

    # -- plumbing -------------------------------------------------------------------------------------------
    def handle(self, h, method):
        url = urllib.parse.urlsplit(h.path)
        length = int(h.headers.get('Content-Length') or 0)
        raw = h.rfile.read(length) if length else b''
        body = json.loads(raw) if raw else None
        auth = h.headers.get('Authorization', '')
        entry = dict(method=method, path=url.path, query=url.query, body=body,
                     auth_ok=auth == 'Bearer ' + self.key, headers={k.lower(): v for k, v in h.headers.items()
                                                                   if k.lower().startswith('x-fake-')})
        with self.lock:
            self.log.append(entry)
        if not entry['auth_ok']:
            return self.json(h, 401, {'error': {'message': 'bad key', 'code': 'invalid_api_key'}})
        path, query = url.path, urllib.parse.parse_qs(url.query)
        try:
            if method == 'POST' and path == '/v1/responses':
                return self.create(h, body, entry)
            if method == 'POST' and path == '/v1/responses/compact':
                return self.compact(h, body, entry)
            if method == 'POST' and path == '/v1/chat/completions':
                return self.chat(h, body, entry)
            if path.startswith('/v1/responses/'):
                rest = path[len('/v1/responses/'):]
                if method == 'POST' and rest.endswith('/cancel'):
                    return self.cancel(h, rest[:-len('/cancel')])
                if method == 'GET' and query.get('stream') == ['true']:
                    return self.resume(h, rest, int(query.get('starting_after', ['-1'])[0]))
                if method == 'GET':
                    return self.retrieve(h, rest, url.query)
        except (BrokenPipeError, ConnectionResetError):
            return None
        return self.json(h, 404, {'error': {'message': 'no such route'}})

    def json(self, h, status, value, headers=None):
        extra = dict(headers or {})
        if self.echo_auth:
            extra['x-echo-auth'] = h.headers.get('Authorization', '')
            if isinstance(value, dict) and 'error' in value:
                value = dict(value, echoed=h.headers.get('Authorization', ''))
        data = json.dumps(value).encode()
        h.send_response(status)
        h.send_header('Content-Type', 'application/json')
        h.send_header('Content-Length', str(len(data)))
        for k, v in extra.items():
            h.send_header(k, str(v))
        h.end_headers()
        h.wfile.write(data)

    def start_stream(self, h):
        h.send_response(200)
        h.send_header('Content-Type', 'text/event-stream')
        h.send_header('Cache-Control', 'no-cache')
        h.send_header('Connection', 'close')
        h.end_headers()
        h.close_connection = True

    def send_events(self, h, events, *, drop_after=None, hold=False, record=None):
        sent = 0
        for event in events:
            if drop_after is not None and sent >= drop_after:
                h.wfile.flush()
                return False
            name = event.get('type', 'message')
            h.wfile.write(f'event: {name}\ndata: {json.dumps(event)}\n\n'.encode())
            h.wfile.flush()
            sent += 1
        if hold:                                    # silent until the client gives up, or cancelled
            end = time.monotonic() + 30
            while time.monotonic() < end and not self.closing.is_set():
                if record is not None and record['final'].get('status') == 'cancelled':
                    if record['plan'].cancel_event:
                        seq = max(e.get('sequence_number') or 0 for e in record['events']) + 1
                        event = {'type': 'response.cancelled', 'sequence_number': seq, 'response': record['final']}
                        h.wfile.write(f'event: response.cancelled\ndata: {json.dumps(event)}\n\n'.encode())
                        h.wfile.flush()
                    break
                time.sleep(0.02)
        return True

    def stall_keepalives(self, h, comment):
        """v2: keepalives only, every 50 ms, until the client closes the stream (or 30 s, or the server closes)."""
        end = time.monotonic() + 30
        while time.monotonic() < end and not self.closing.is_set():
            h.wfile.write(b': keepalive\n\n' if comment else b'event: keepalive\ndata: {"type": "keepalive"}\n\n')
            h.wfile.flush()
            time.sleep(0.05)

    # -- endpoints ------------------------------------------------------------------------------------------
    def create(self, h, body, entry):
        plan = self.brain(body, entry, self)
        if plan.status != 200:
            return self.json(h, plan.status, plan.error or {'error': {'message': 'error'}}, plan.headers)
        final = dict(plan.response)
        final['id'] = final.get('id') or self.next_id()
        events = events_for(final, plan.keepalive)
        record = dict(final=final, events=events, plan=plan, polls=list(plan.polls), body=body)
        with self.lock:
            self.stored[final['id']] = record
        entry['response_id'] = final['id']
        if not body.get('stream'):
            if body.get('background'):
                return self.json(h, 200, dict(final, status='queued', output=[], usage=None))
            return self.json(h, 200, final)
        self.start_stream(h)
        if plan.hold:
            self.send_events(h, events[:1], hold=True, record=record)
            return None
        if plan.stall:
            self.send_events(h, events[:-1])
            self.stall_keepalives(h, plan.comment_keepalive)
            return None
        self.send_events(h, events, drop_after=plan.drop_after)
        return None

    def resume(self, h, id_, after):
        record = self.stored.get(id_)
        if record is None or record['plan'].resume == 'missing':
            return self.json(h, 404, {'error': {'message': 'not found', 'code': 'not_found'}})
        if record['plan'].resume == 'refuse':
            return self.json(h, 500, {'error': {'message': 'resume unavailable'}})
        if record['plan'].resume == 'quota429':
            return self.json(h, 429, {'error': {'message': 'quota', 'code': 'insufficient_quota'}})
        if record['plan'].resume == 'busy_once':
            record['plan'] = dataclasses.replace(record['plan'], resume='ok')
            return self.json(h, 502, {'error': {'message': 'bad gateway'}})
        self.start_stream(h)
        if record['plan'].hold:
            self.send_events(h, [], hold=True, record=record)
            return None
        later = [e for e in record['events'] if e.get('sequence_number') is not None and e['sequence_number'] > after]
        if record['plan'].resume_stall:
            self.send_events(h, later[:-1])
            self.stall_keepalives(h, record['plan'].comment_keepalive)
            return None
        self.send_events(h, later)
        return None

    def retrieve(self, h, id_, query=''):
        record = self.stored.get(id_)
        if record is None:
            return self.json(h, 404, {'error': {'message': 'not found', 'code': 'not_found'}})
        if record['plan'].include_refused and 'include' in query:
            return self.json(h, 400, {'error': {'message': "Unknown parameter: 'include[]'", 'code': 'unknown_parameter'}})
        with self.lock:
            status = record['polls'].pop(0) if record['polls'] else None
        if status == 'missing':
            return self.json(h, 404, {'error': {'message': 'expired', 'code': 'not_found'}})
        busy = {'busy503': (503, 'service unavailable'), 'busy429': (429, 'slow down'),
                'expired400': (400, 'This response has expired'), 'forbidden403': (403, 'forbidden')}
        if status in busy:
            code, text = busy[status]
            return self.json(h, code, {'error': {'message': text}}, {'retry-after': '0'} if code == 429 else None)
        if status is not None or record['plan'].hold:
            return self.json(h, 200, dict(record['final'], status=status or 'in_progress', output=[], usage=None))
        final = record['final']
        if 'include' not in query:                    # encrypted reasoning comes back only when asked for
            final = dict(final, output=[{k: v for k, v in item.items() if k != 'encrypted_content'}
                                        if item.get('type') == 'reasoning' else item
                                        for item in final.get('output') or []])
        return self.json(h, 200, final)

    def cancel(self, h, id_):
        record = self.stored.get(id_)
        if record is None:
            return self.json(h, 404, {'error': {'message': 'not found'}})
        final = dict(record['final'])
        if record['plan'].hold:
            final = dict(final, status='cancelled', output=[])
            record['final'], record['plan'] = final, dataclasses.replace(record['plan'], hold=False)
        record['cancels'] = record.get('cancels', 0) + 1
        return self.json(h, 200, final)

    def compact(self, h, body, entry):
        status, value = self.compact_brain(body, entry, self)
        return self.json(h, status, value)

    def chat(self, h, body, entry):
        plan = self.chat_brain(body, entry, self)
        if plan.status != 200:
            return self.json(h, plan.status, plan.error or {'error': {'message': 'error'}}, plan.headers)
        if plan.chunks is None:
            return self.json(h, 200, plan.response)
        self.start_stream(h)
        for chunk in plan.chunks[:plan.drop_after]:
            h.wfile.write(f'data: {json.dumps(chunk)}\n\n'.encode())
        if plan.drop_after is None:
            h.wfile.write(b'data: [DONE]\n\n')
        h.wfile.flush()
        return None

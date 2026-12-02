"""One HTTP exchange or one server-sent-event stream, stdlib only.

The key travels only in the Authorization header, which is never recorded; every body, header, event and error text
that comes back is passed through profile.redact first (shared_nrp_v1_19/stream_worker.py's [REDACTED] rule).
NotSent: the connection failed before the request could be written, so the provider never received it.
Broken: the exchange failed once the request may have been received (timeout, reset, end of stream).
"""
import dataclasses
import http.client
import json
import socket
import time
import urllib.error
import urllib.request

from .profile import redact

MAX_BODY = 32 * 1024 * 1024
MAX_STREAM = 64 * 1024 * 1024


class NotSent(RuntimeError):
    """Provably not received: the provider cannot have started work."""


class Broken(RuntimeError):
    """No usable answer after the request may have been received."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclasses.dataclass
class Reply:
    status: int
    headers: dict
    body: object
    text: str
    elapsed: float

    def record(self):
        return dict(status=self.status, headers=self.headers, body=self.body, text=self.text,
                    elapsed=round(self.elapsed, 3))


def _headers(response, key):
    return {name.lower(): redact(value, key) for name, value in response.headers.items()
            if name.lower() != 'set-cookie'}


class Stream:
    """A 200 text/event-stream answer; events() yields each event's JSON (type taken from 'event:' if absent)."""

    def __init__(self, response, key, started, clock):
        self.response, self.key, self.started, self.clock = response, key, started, clock
        self.status, self.headers = 200, _headers(response, key)
        self.size = 0

    def events(self):
        name, data = None, []
        while True:
            try:
                raw = self.response.readline()
            except (socket.timeout, TimeoutError, OSError, http.client.HTTPException, ValueError) as exc:
                raise Broken(redact(f'stream read failed: {type(exc).__name__}: {exc}', self.key)) from None
            if not raw:
                return
            self.size += len(raw)
            if self.size > MAX_STREAM:
                raise Broken('stream too large')
            line = redact(raw.decode('utf-8', 'replace'), self.key).rstrip('\r\n')
            if line.startswith(':'):
                # a comment line (some servers send these as keepalives); v2: passed on as a keepalive event so
                # the reader's no-progress rule sees it (responses.NO_PROGRESS_SECONDS)
                yield {'type': 'keepalive'}
                continue
            if line.startswith('event:'):
                name = line[6:].strip()
                continue
            if line.startswith('data:'):
                data.append(line[5:].strip())
                continue
            if line == '' and data:
                text, event_name = '\n'.join(data), name
                name, data = None, []
                if text == '[DONE]':
                    yield {'type': '[DONE]'}
                    continue
                try:
                    event = json.loads(text)
                except ValueError:
                    raise Broken('stream carried an event that is not JSON') from None
                if isinstance(event, dict) and 'type' not in event and event_name:
                    event['type'] = event_name
                yield event

    def close(self):
        try:
            self.response.close()
        except Exception:                        # noqa: BLE001 - closing a dead socket
            pass

    def interrupt(self):
        """Wake a read blocked in another thread (a stop): shut the socket down. close() alone would wait for
        that read, which may stay silent until the idle timeout."""
        raw = getattr(getattr(self.response, 'fp', None), 'raw', None)
        sock = getattr(raw, '_sock', None)
        try:
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Client:
    def __init__(self, base_url, key, *, opener=None, clock=time.monotonic):
        self.base_url, self.key, self.clock = base_url.rstrip('/'), key, clock
        self.opener = opener or urllib.request.build_opener(NoRedirect)

    def call(self, method, path, body=None, *, timeout, stream=False):
        """A Reply, or a Stream for a 200 event stream; NotSent or Broken when no answer arrived."""
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        headers = {'Authorization': 'Bearer ' + self.key,
                   'Accept': 'text/event-stream' if stream else 'application/json'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        started = self.clock()
        try:
            response = self.opener.open(request, timeout=max(0.001, timeout))
        except urllib.error.HTTPError as exc:
            response = exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
                raise NotSent(redact(f'{type(reason).__name__}: {reason}', self.key)) from None
            raise Broken(redact(f'{type(reason).__name__}: {reason}', self.key)) from None
        except (socket.timeout, TimeoutError, OSError, http.client.HTTPException) as exc:
            raise Broken(redact(f'{type(exc).__name__}: {exc}', self.key)) from None
        status = response.status if hasattr(response, 'status') else response.code
        kind = response.headers.get('Content-Type', '') if response.headers else ''
        if stream and status == 200 and kind.startswith('text/event-stream'):
            return Stream(response, self.key, started, self.clock)
        try:
            with response:
                raw = response.read(MAX_BODY + 1)
        except (socket.timeout, TimeoutError, OSError, http.client.HTTPException) as exc:
            raise Broken(redact(f'body read failed: {type(exc).__name__}: {exc}', self.key)) from None
        text = redact(raw.decode('utf-8', 'replace'), self.key)
        try:
            parsed = json.loads(text) if text.strip() else None
        except ValueError:
            parsed = None
        return Reply(status=status, headers=_headers(response, self.key), body=parsed,
                     text=None if parsed is not None else text[:4096], elapsed=self.clock() - started)

"""v1.11/v1.12: the streaming request itself, stdlib only (it runs in a child process; see stream_sender.py).

v1.12 (user, 2026-10-26: "保留 32,768，把 NRP 在 20 分钟时掐断的请求改记为截断（已知结果）"): opus-r6 lost two
streamed requests at 1,202 s and 1,201 s while NRP answered others; NRP ends any request at about 20
minutes. A stream that has delivered text and then ends without [DONE] (closed, reset or an error event)
at CUT_MIN_SECONDS or later is returned as a cut: the text received so far, finish_reason "length", no
usage (the parent estimates it). Anything else that fails - no data for IDLE_SECONDS, or an end before
CUT_MIN_SECONDS - stays a failure, as in v1.11. Every outcome carries a small diagnostic record.

v1.13 (Claude, 2026-10-26): opus-r7 lost a streamed request that sent data for about 355 s and then
nothing; v1.12 gave up after 300 s without data and recorded an unknown. A silent stream now waits up to
IDLE_SECONDS=1500, past NRP's own cut at about 1,201 s, so it either resumes or is cut by NRP and becomes
a truncated reply like any other cut.

v1.14 (user, 2026-10-26: "从 v1.14 起，NRP 中途断开且已经收到内容的流式请求，也像 20 分钟切断一样记为截断（已知结果）。"):
opus-r8 lost two streams that NRP closed together at 721 s and 610 s while another request finished. A
stream NRP ends without [DONE] (closed, reset or an error event) after it delivered text is a cut at any
time, so CUT_MIN_SECONDS is 0. Still failures, and unknown outcomes: a stream that ends before any text,
our own idle limit, and the parent's request deadline.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IDLE_SECONDS = 1500             # v1.13: past NRP's ~1,201 s cut (v1.11-v1.12: 300)
CUT_MIN_SECONDS = 0             # v1.14: any end after text (v1.12-v1.13: 1150, NRP's cut at 1,201-1,202 s)
MAX_STREAM_BYTES = 32 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]


class StreamError(RuntimeError):
    pass


class Assembler:
    """Joins OpenAI-style SSE lines into one non-streaming chat.completion body."""

    def __init__(self, max_bytes=MAX_STREAM_BYTES):
        self.head, self.message, self.finish, self.stop_reason, self.usage = {}, {}, None, None, None
        self.done, self.size, self.chunks, self.max_bytes = False, 0, 0, max_bytes
        self.last_data = None

    def feed(self, raw):
        self.size += len(raw)
        if self.size > self.max_bytes:
            raise StreamError("stream too large")
        line = raw.decode("utf-8").strip() if isinstance(raw, bytes) else raw.strip()
        if not line or line.startswith(":") or not line.startswith("data:"):
            return
        data = line[5:].strip()
        if data == "[DONE]":
            self.done = True
            return
        chunk = json.loads(data)
        self.chunks += 1
        self.last_data = time.monotonic()
        if "error" in chunk:
            raise StreamError("error event in stream: " + json.dumps(chunk["error"], ensure_ascii=False)[:300])
        for key in ("id", "object", "created", "model", "system_fingerprint"):
            if key in chunk and key not in self.head:
                self.head[key] = chunk[key]
        if chunk.get("usage"):
            self.usage = chunk["usage"]
        for choice in chunk.get("choices") or []:
            if choice.get("index", 0) != 0:
                raise StreamError("more than one choice")
            for key, value in (choice.get("delta") or {}).items():
                if key == "role" and value:
                    self.message["role"] = value
                elif isinstance(value, str):
                    self.message[key] = self.message.get(key, "") + value
                elif value is not None and key not in self.message:
                    self.message[key] = value
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]
            if choice.get("stop_reason") is not None:
                self.stop_reason = choice["stop_reason"]

    def has_text(self):
        return any(isinstance(v, str) and v for k, v in self.message.items() if k != "role")

    def body(self, *, finish=None, usage=None, cut=None):
        message = dict(self.message)
        message.setdefault("role", "assistant")
        message.setdefault("content", None)
        body = dict(self.head, object="chat.completion",
                    choices=[{"index": 0, "message": message, "finish_reason": finish or self.finish,
                              "stop_reason": self.stop_reason}],
                    usage=usage if usage is not None else self.usage, streamed=True)
        if cut is not None:
            body["nrp_cut"] = cut
        return body

    def complete_body(self):
        if not self.done or self.finish is None or not self.usage:
            raise StreamError("stream ended without [DONE], finish_reason or usage")
        return self.body()


def assemble(lines, *, max_bytes=MAX_STREAM_BYTES):
    """v1.11's helper: a complete stream to one body, or StreamError."""
    a = Assembler(max_bytes)
    for raw in lines:
        a.feed(raw)
        if a.done:
            break
    return a.complete_body()


def stream_request(spec, key, base_url, *, opener=None, cut_min=CUT_MIN_SECONDS, clock=time.monotonic):
    """One streaming request; HTTP errors come back as ordinary (status, headers, body) results."""
    raw = json.dumps(spec["body"], ensure_ascii=False).encode()
    request = urllib.request.Request(base_url + spec["path"], data=raw,
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                              "Accept": "text/event-stream"})
    started = clock()
    try:
        response = (opener or urllib.request.build_opener()).open(request, timeout=spec["idle"])
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        headers = {name: response.headers[name] for name in (
            "retry-after", "x-ratelimit-remaining", "x-ratelimit-reset", "x-request-id"
        ) if response.headers.get(name) is not None}
        if response.status != 200:
            # v1.18: an error reply keeps every response header (cookies aside), to tell which layer answered.
            headers = {name.lower(): value for name, value in response.headers.items() if name.lower() != "set-cookie"}
        if response.status == 200 and response.headers.get("Content-Type", "").startswith("application/json"):
            body = json.loads(response.read(8 * 1024 * 1024 + 1))   # the server answered without streaming
            text = json.dumps(body, ensure_ascii=False).replace(key, "[REDACTED]")
            return {"status": 200, "headers": headers, "body": json.loads(text),
                    "stream": {"outcome": "json", "elapsed_s": round(clock() - started, 3)}}
        if response.status != 200:
            data = response.read(8 * 1024 * 1024 + 1)
            try:
                parsed = json.loads(data.decode("utf-8").replace(key, "[REDACTED]"))
            except ValueError:
                parsed = None
            # v1.18: a body that is not JSON is kept as text (first 4 KiB) with its size, never dropped.
            text = None if parsed is not None else data[:4096].decode("utf-8", "replace").replace(key, "[REDACTED]")
            return {"status": response.status, "headers": headers, "body": parsed, "body_text": text,
                    "body_bytes": len(data), "stream": {"outcome": "http_error", "elapsed_s": round(clock() - started, 3)}}
        a = Assembler()
        try:
            for line in response:            # each read waits at most `idle` seconds
                a.feed(line)
                if a.done:
                    break
            body, outcome, error = a.complete_body(), "complete", None
        except TimeoutError:                 # socket.timeout: no data for `idle` seconds stays a failure
            raise
        except Exception as exc:             # closed, reset, malformed end or error event
            elapsed = clock() - started
            error = type(exc).__name__ + ": " + str(exc)[:300]
            if elapsed < cut_min or not a.has_text():
                raise StreamError("stream failed at %.0f s: %s" % (elapsed, error)) from None
            body, outcome = a.body(finish=a.finish or "length", usage={},
                                   cut={"elapsed_s": round(elapsed, 3), "error": error, "chunks": a.chunks,
                                        "bytes": a.size}), "cut"
    text = json.dumps(body, ensure_ascii=False).replace(key, "[REDACTED]")
    return {"status": 200, "headers": headers, "body": json.loads(text),
            "stream": {"outcome": outcome, "elapsed_s": round(clock() - started, 3), "chunks": a.chunks,
                       "bytes": a.size, "error": error}}


def worker():
    """Child process: its parent enforces the request's total deadline; reads here wait at most `idle`."""
    sys.path.insert(0, str(ROOT / "nrp_api_v1"))
    import nrp_client
    spec = json.load(sys.stdin)
    if spec["path"] != "/chat/completions":
        raise SystemExit(2)
    result = stream_request(spec, nrp_client.load_key(), nrp_client.BASE_URL,
                            opener=urllib.request.build_opener(nrp_client.NoRedirect))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["_stream-worker"]:
        try:
            worker()
        except TimeoutError as exc:
            print("stream idle timed out: " + type(exc).__name__, file=sys.stderr)
            raise SystemExit(3)
        except StreamError as exc:
            print("stream error: " + str(exc), file=sys.stderr)
            raise SystemExit(4)
        except Exception as exc:
            print("stream transport error: " + type(exc).__name__ + ": " + str(exc)[:300], file=sys.stderr)
            raise SystemExit(5)

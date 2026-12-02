"""v1.11/v1.12 (Claude, 2026-10-26): long requests go to NRP as streams; the caller still gets one completion.

v1.11: across 5,668 known replies none took longer than 365 s and every unknown was still unanswered
after 600 s; a non-streaming request sends no bytes while it generates and NRP's gateway stops answering
it. A request with max_tokens above STREAM_ABOVE_MAX_TOKENS is sent with stream=true and
stream_options.include_usage, and the deltas are joined back into the usual non-streaming body, so
callers, receipts and the ledger are unchanged. Requests at or below 8,192 tokens use v1's sender.

v1.12 (user, 2026-10-26: "保留 32,768，把 NRP 在 20 分钟时掐断的请求改记为截断（已知结果）"): streamed requests
still ended at 1,201-1,202 s; NRP ends any request at about 20 minutes. A stream that delivered text and
was cut at stream_worker.CUT_MIN_SECONDS or later becomes a truncated reply (finish_reason "length",
the text received). NRP sends no usage for it, so usage is estimated and marked "estimated": prompt
tokens are the broker's own count of the request (the same tokenizer and template the caller reserved
with), completion tokens are the received reasoning and content re-tokenized, at most max_tokens.
No data for IDLE_SECONDS, an earlier end, or a cut without an estimator stays an unknown outcome.
v1.14 (user, 2026-10-26): any end by NRP after text is a cut (stream_worker.CUT_MIN_SECONDS is 0); an end
before any text, the idle limit and the request deadline stay unknown outcomes.
Every streamed request is logged (outcome, time, size, error; no content) to events_path when set.
"""
import asyncio
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone

from continuous_memory_executor_v2_1_1.transport import NRPSender, SenderError
from shared_nrp_v1.broker import canonical
from . import stream_worker
from .stream_worker import IDLE_SECONDS

STREAM_ABOVE_MAX_TOKENS = 8192
TEXT_FIELDS = ("reasoning", "reasoning_content", "content")


def run_worker(spec, timeout):
    """(result, failure): result is the worker's JSON; failure is a short reason when it failed."""
    try:
        result = subprocess.run([sys.executable, "-B", stream_worker.__file__, "_stream-worker"], input=json.dumps(spec),
                                text=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "request deadline exceeded"
    if result.returncode:
        return None, "exit %d: %s" % (result.returncode, result.stderr.strip()[-300:])
    try:
        return json.loads(result.stdout), None
    except ValueError:
        return None, "invalid worker output"


def estimated_usage(estimator, body, message):
    """Usage for a cut reply: the broker's prompt count and the received text re-tokenized."""
    prompt = estimator.count(body["messages"], tools=body.get("tools"))
    tokens = {k: len(estimator.tokenizer.encode(message[k], add_special_tokens=False).ids)
              for k in TEXT_FIELDS if isinstance(message.get(k), str) and message[k]}
    reasoning = min(max(tokens.get("reasoning", 0), tokens.get("reasoning_content", 0)), body["max_tokens"])
    completion = min(reasoning + tokens.get("content", 0), body["max_tokens"])
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
            "completion_tokens_details": {"reasoning_tokens": reasoning}, "estimated": True}


class StreamingNRPSender(NRPSender):
    """v1's live sender (request gate, cache salt, redaction) with long requests streamed upstream."""
    estimator = None      # set by the manager: the broker's estimator
    events_path = None    # set by the manager: STREAM_EVENTS.jsonl in the coordinator's runtime

    def _log(self, body, record):
        if self.events_path is None:
            return
        record = dict({"utc": datetime.now(timezone.utc).isoformat(),
                       "body_sha256": hashlib.sha256(canonical(body)).hexdigest(),
                       "max_tokens": body.get("max_tokens")}, **record)
        with open(self.events_path, "a") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    async def send(self, body, timeout):
        if int(body.get("max_tokens") or 0) <= STREAM_ABOVE_MAX_TOKENS:
            return await super().send(body, timeout)
        salt = self._salt()
        wire = dict(body, cache_salt=salt, stream=True, stream_options={"include_usage": True})
        spec = {"path": "/chat/completions", "body": wire, "idle": min(IDLE_SECONDS, timeout)}
        response, failure = await asyncio.to_thread(run_worker, spec, timeout)
        if failure is not None:
            self._log(body, {"outcome": "unknown", "failure": failure, "timeout_s": timeout})
            raise SenderError("stream outcome unknown: " + failure, sent=True,
                              timed_out="deadline" in failure or "idle" in failure)
        if (not isinstance(response, dict) or type(response.get("status")) is not int
                or not isinstance(response.get("headers", {}), dict)):
            self._log(body, {"outcome": "unknown", "failure": "invalid worker response"})
            raise SenderError("invalid worker response", sent=True)
        data = json.loads(json.dumps(response.get("body"), ensure_ascii=False).replace(salt, "[PRIVATE_CACHE_SALT]"))
        diagnostics = response.get("stream") or {}
        if isinstance(data, dict) and data.get("nrp_cut") is not None:
            if self.estimator is None:
                self._log(body, dict(diagnostics, outcome="unknown", failure="cut without an estimator"))
                raise SenderError("stream cut and usage cannot be estimated", sent=True)
            data["usage"] = estimated_usage(self.estimator, body, data["choices"][0]["message"])
        self._log(body, dict(diagnostics, status=response["status"],
                             usage=data.get("usage") if isinstance(data, dict) else None))
        reply = {"status": response["status"], "headers": response.get("headers", {}), "body": data}
        if "body_bytes" in response:          # v1.18: an error reply's raw text and size reach the receipt
            text = response.get("body_text")
            reply.update(body_text=None if text is None else text.replace(salt, "[PRIVATE_CACHE_SALT]"),
                         body_bytes=response["body_bytes"])
        return reply

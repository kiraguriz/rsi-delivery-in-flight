"""v1.18 (Claude, 2026-10-27): NRP gateway 503s are retried by the coordinator, never by its callers.

User: "你开个subagent去搜一下NRP报503是什么原因，然后调整我们的文档和策略，后面避免再出现". Evidence in
nrp_503_20261027/REPORT.zh-CN.md: NRP's managed LLM API is Envoy AI Gateway in front of a single vLLM replica of
MiniMax. vLLM stamps every reply it produces with x-request-id. Our five HTTP 503 replies (2026-10-27
09:50-09:51Z and 20:57Z) carried the gateway's x-ratelimit-* headers, no x-request-id and no JSON body: the
gateway produced them, after its own two retries and a 30-s ejection of the replica. Nothing reached the
caller; whether the replica had begun work is not provable. NRP's fair-use page asks clients to keep retrying
with growing intervals.

So a 503 with no x-request-id and no JSON body, on the stream path that keeps every error header and the raw
body (stream_worker, v1.18), is a gateway failure: a known reply without model output, not an unknown outcome.
This sender, the broker's only one (it serves both routes):
  * pauses every physical send for FIRST_PAUSE_SECONDS after a gateway failure, doubling up to
    MAX_PAUSE_SECONDS with jitter while failures continue; any other 502/503 or an in-stream cut before
    NRP's 1,200-s route timeout also pauses the others;
  * after a pause lets one request through at a time (the probe); the first success ends the pause;
  * retries the failed request itself while its caller's deadline allows, recording every physical attempt
    (status, every header, raw body text and size, the estimated prompt tokens sent, zero output) in the
    reply's gateway_attempts and in GATEWAY_EVENTS.jsonl;
  * returns the last 503 marked gateway_failure when the deadline leaves no room: the broker settles it as a
    known rejection (gateway_503_retries_exhausted), never an unknown, so no slot stays held.
Any other reply passes through unchanged: an error with x-request-id comes from vLLM, a JSON error body is a
server reply, and a sender failure without a reply stays an unknown outcome and is never resent. A request
whose deadline comes while it waits for the pause, before it was ever sent, ends as proven not sent.

v1.20 (Claude, 2026-10-28; Codex in COORDINATION_LOG, 01:35Z): a physical attempt belongs to its logical request,
not to a body hash. Every GATEWAY_EVENTS row and every attempt carries the request_id and run_id the broker set
when it dispatched the request (DISPATCH). Zero output returned is not zero upstream cost, so each attempt says
upstream_cost "unknown". After earlier gateway 503s, a send that raised no longer drops the attempts: a send
proven not sent returns the last 503 marked gateway_failure (a known rejection, since the earlier attempts did
reach the gateway), and any other failure keeps them for the broker's ledger record of that request
(take_attempts), which stays unknown and is never resent.
"""
import asyncio
import contextvars
import hashlib
import json
import random
import time
from datetime import datetime, timezone

from continuous_memory_executor_v2_1_1.transport import SenderError
from shared_nrp_v1.broker import canonical

FIRST_PAUSE_SECONDS = 30       # longer than the gateway's 30-s ejection of a failing replica
MAX_PAUSE_SECONDS = 600
JITTER = 0.2
DEADLINE_MARGIN_SECONDS = 10   # a retry leaves the broker this long to settle before its caller's deadline
MIN_ATTEMPT_SECONDS = 60       # no wait is started that would leave a retry less than this
EARLY_CUT_SECONDS = 1150       # NRP's route timeout is 1,200 s; a cut before it is an outage signal

# v1.20: {'request_id', 'run_id'} of the request being sent; the v1 broker marks a request dispatched right
# before it awaits the sender in the same task, and broker._GatewayLedger sets this there.
DISPATCH = contextvars.ContextVar('shared_nrp_dispatch', default=None)


def utc():
    return datetime.now(timezone.utc).isoformat()


def gateway_failure(reply):
    """503 produced by NRP's gateway: no x-request-id from vLLM and no JSON body, with the full error capture."""
    if not isinstance(reply, dict) or reply.get('status') != 503 or 'body_bytes' not in reply:
        return False
    headers = {str(name).lower() for name in (reply.get('headers') or {})}
    return 'x-request-id' not in headers and reply.get('body') is None


def early_cut(reply):
    body = reply.get('body') if isinstance(reply, dict) else None
    cut = body.get('nrp_cut') if isinstance(body, dict) else None
    return isinstance(cut, dict) and float(cut.get('elapsed_s') or 0) < EARLY_CUT_SECONDS


class GatewayGuard:
    """Wraps the live sender for the broker; the manager keeps the inner sender for its own use."""

    def __init__(self, inner, *, estimator=None, events_path=None, clock=time.monotonic, sleep=asyncio.sleep,
                 rng=None):
        self.inner, self.estimator, self.events_path = inner, estimator, events_path
        self.clock, self.sleep, self.rng = clock, sleep, rng or random.Random()
        self.failures = 0          # consecutive outage signals, both routes
        self.resume_at = 0.0       # no physical send before this (clock)
        self.probing = False       # after a pause: one send at a time until one succeeds
        self.probe_busy = False
        self.unsettled = {}        # v1.20: request_id -> attempts of a request that ended without a reply

    def close(self):
        return self.inner.close()

    def take_attempts(self, request_id):
        return self.unsettled.pop(request_id, None)

    def _keep(self, attempts):
        ident = DISPATCH.get() or {}
        if attempts and ident.get('request_id'):
            self.unsettled[ident['request_id']] = attempts

    def _log(self, kind, **fields):
        if self.events_path is None:
            return
        ident = DISPATCH.get() or {}
        record = dict(utc=utc(), kind=kind, request_id=ident.get('request_id'), run_id=ident.get('run_id'))
        record.update(fields)
        with open(self.events_path, 'a') as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + '\n')

    def _pause(self, reason):
        self.failures += 1
        wait = min(MAX_PAUSE_SECONDS, FIRST_PAUSE_SECONDS * 2 ** (self.failures - 1))
        wait *= 1 + self.rng.uniform(-JITTER, JITTER)
        self.resume_at = max(self.resume_at, self.clock() + wait)
        self.probing = True
        self._log('gateway_pause', reason=reason, failures=self.failures, wait_s=round(wait, 1))

    async def _turn(self, final):
        """None if the caller's deadline comes first; True for the single probe after a pause; else False."""
        while True:
            now = self.clock()
            if now >= self.resume_at and not self.probing:
                return False
            if final - DEADLINE_MARGIN_SECONDS - max(now, self.resume_at) < MIN_ATTEMPT_SECONDS:
                return None
            if now >= self.resume_at and not self.probe_busy:
                self.probe_busy = True
                return True
            await self.sleep(min(1.0, max(0.05, self.resume_at - now)) if now < self.resume_at else 0.5)

    def _attempt(self, body, reply, number, started, elapsed):
        try:
            prompt = self.estimator.count(body['messages'], tools=body.get('tools')) if self.estimator else None
        except Exception:
            prompt = None
        ident = DISPATCH.get() or {}
        record = {'attempt': number, 'request_id': ident.get('request_id'), 'run_id': ident.get('run_id'),
                  'started_utc': started, 'elapsed_s': round(elapsed, 3),
                  'status': reply.get('status'), 'headers': reply.get('headers') or {},
                  'body_text': reply.get('body_text'), 'body_bytes': reply.get('body_bytes'),
                  'prompt_tokens_sent_estimate': prompt, 'completion_tokens': 0, 'upstream_cost': 'unknown',
                  'max_tokens': body.get('max_tokens')}
        self._log('gateway_failure', body_sha256=hashlib.sha256(canonical(body)).hexdigest(), **record)
        return record

    async def send(self, body, timeout):
        final = self.clock() + timeout
        attempts, last = [], None
        while True:
            probe = await self._turn(final)
            if probe is None:
                if attempts:
                    self._log('gateway_gave_up', attempts=len(attempts))
                    return dict(last, gateway_failure=True, gateway_attempts=attempts)
                self._log('gateway_not_sent', reason='pause outlasted the caller deadline')
                raise SenderError('NRP gateway pause outlasted this request; it was never sent', sent=False)
            left = final - self.clock()
            started, began = utc(), self.clock()
            try:
                reply = await self.inner.send(body, left if not attempts else left - DEADLINE_MARGIN_SECONDS)
            except SenderError as exc:
                if probe:
                    self.probe_busy = False     # an unknown outcome leaves the pause as it was
                if attempts and not exc.sent:
                    self._log('gateway_gave_up', attempts=len(attempts), last_attempt='proven_not_sent')
                    return dict(last, gateway_failure=True, gateway_attempts=attempts)
                self._keep(attempts)
                raise
            except BaseException:
                if probe:
                    self.probe_busy = False
                self._keep(attempts)
                raise
            if probe:
                self.probe_busy = False
            if gateway_failure(reply):
                attempts.append(self._attempt(body, reply, len(attempts) + 1, started, self.clock() - began))
                last = reply
                self._pause('gateway_503')
                continue
            status = reply.get('status') if isinstance(reply, dict) else None
            if status in (502, 503) or (status == 200 and early_cut(reply)):
                self._pause('upstream_%s%s' % (status, '_early_cut' if status == 200 else ''))
            elif status == 200 and (self.failures or self.probing):
                self._log('gateway_resumed', after_failures=self.failures)
                self.failures, self.probing = 0, False
            if attempts:
                reply = dict(reply, gateway_attempts=attempts)
            return reply

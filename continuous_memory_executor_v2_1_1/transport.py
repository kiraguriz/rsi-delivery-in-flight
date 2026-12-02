"""4-lane MiniMax transport (v2). Importing or constructing it never sends a request.

v1 queued every role behind one lane of the old two-slot NRP gate, with a fixed
3 s gap. v2 replaces that with:
  * AsyncAdmission/AdmissionCore (scheduler.py): at most `lanes` requests in flight,
    in-flight footprint (prompt + output cap) within NRP's 35% context budget,
    200k output tokens per minute, per-stream fair share, bounded maintenance burst;
  * AdaptiveLanes: a 429 or sustained slow generation lowers the lane limit;
  * response_policy.classify: HTTP 429 is resent with the same body after the
    reset time, at most `max_rate_limited` times; timeouts, lost connections,
    408 and 5xx stay "outcome unknown" and stop the campaign, as in v1;
  * the carry-over ledger: a closed unknown request is never resent.
Every logical request is claimed once in the durable budget before its first
attempt; resends after 429 reuse that claim and body. Live sending goes through
NRPSender (old client's HTTP worker, campaign-long exclusive old request gate);
tests use SyntheticSender. No live sender is created unless the caller passes one.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import fcntl
import hashlib
import importlib.util
import json
import os
import secrets
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .errors import TransportStopped
from .nrp_profile import MINIMAX_4_LANES, admission_config, check_not_forbidden, CarryoverError
from .response_policy import RetryBudget, classify
from .scheduler import AdaptiveLanes, AdmissionCore, AsyncAdmission, speed_sample

ROOT = Path(__file__).resolve().parents[1]
OLD_CLIENT_PATH = ROOT / "nrp_api_v1" / "nrp_client.py"
ROLES = frozenset(("actor", "evaluation", "reflection", "verification", "technical"))
MODELS = ("minimax-m2", "MiniMaxAI/MiniMax-M2.7")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


@dataclass(frozen=True)
class DeploymentProfile:
    model: str = "minimax-m2"
    max_input_tokens: int = 15360      # estimator count, template margin included
    output_caps: dict = field(default_factory=lambda: dict(MINIMAX_4_LANES["max_tokens"]))
    http_deadline_seconds: float = 600.0
    max_request_bytes: int = 2 * 1024 * 1024
    context_budget: int = MINIMAX_4_LANES["context_budget"]

    def __post_init__(self):
        if self.model != "minimax-m2":
            raise ValueError("Only the MiniMax profile is supported")
        if set(self.output_caps) != ROLES or any(type(v) is not int or not 1 <= v <= 8192
                                                for v in self.output_caps.values()):
            raise ValueError("Every role needs an output cap between 1 and 8192")
        if self.max_input_tokens + max(self.output_caps.values()) > self.context_budget:
            raise ValueError("One maximal request must fit the 35% context budget")
        if not 0 < self.http_deadline_seconds <= 600:
            raise ValueError("Request deadline must be bounded by 600 seconds")

    def output_cap(self, role):
        return self.output_caps[role]

    def as_dict(self):
        return {"model": self.model, "max_input_tokens": self.max_input_tokens,
                "output_caps": dict(self.output_caps), "http_deadline_seconds": self.http_deadline_seconds,
                "max_request_bytes": self.max_request_bytes, "context_budget": self.context_budget}


class MiniMaxTokenEstimator:
    """Local tokenizer and official chat template plus a margin (same as v1).

    The server template is not proven identical; the margin and the per-receipt
    usage check remain required.
    """
    def __init__(self, tokenizer_path, template_path, *, tokenizer_sha256=None,
                 template_sha256=None, margin=512):
        from tokenizers import Tokenizer
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        self.paths = (Path(tokenizer_path), Path(template_path))
        self.hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in self.paths]
        for got, expected in zip(self.hashes, (tokenizer_sha256, template_sha256)):
            if expected is not None and got != expected:
                raise ValueError("Tokenizer/template hash mismatch")
        if type(margin) is not int or margin <= 0:
            raise ValueError("A positive server-template margin is required")
        self.margin = margin
        self.tokenizer = Tokenizer.from_file(str(self.paths[0]))
        self.env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
        self.env.filters["tojson"] = lambda obj, ensure_ascii=False, indent=None, sort_keys=False, **kw: json.dumps(
            obj, ensure_ascii=ensure_ascii, indent=indent, sort_keys=sort_keys)
        self.env.globals["raise_exception"] = self._raise
        self.template = self.env.from_string(self.paths[1].read_text())
        self.provenance = {"hashes_checked": tokenizer_sha256 is not None and template_sha256 is not None,
                           "method": "local_minimax_template_tokenizer_plus_margin",
                           "tokenizer_sha256": self.hashes[0], "template_sha256": self.hashes[1],
                           "margin": margin}

    @staticmethod
    def _raise(message):
        raise ValueError(message)

    def render(self, messages, *, tools=None):
        normalized = copy.deepcopy(messages)
        for m in normalized:
            fields = [m[k] for k in ("reasoning", "reasoning_content") if m.get(k) is not None]
            if any(not isinstance(x, str) for x in fields) or len(set(fields)) > 1:
                raise ValueError("Conflicting reasoning fields")
            if fields:
                m["reasoning_content"] = fields[0]
        return self.template.render(messages=normalized, tools=tools or None, add_generation_prompt=True)

    def count(self, messages, *, tools=None):
        text = self.render(messages, tools=tools)
        return len(self.tokenizer.encode(text, add_special_tokens=False).ids) + self.margin


class TransportBudget:
    """Finite request/token claims, durable and never reused (v1 rules)."""
    def __init__(self, *, max_calls, max_input_tokens, max_output_tokens, deadline=None, role_call_caps=None):
        if any(type(x) is not int or x <= 0 for x in (max_calls, max_input_tokens, max_output_tokens)):
            raise ValueError("Finite positive aggregate budgets required")
        self.max_calls, self.max_input_tokens, self.max_output_tokens = max_calls, max_input_tokens, max_output_tokens
        self.deadline = deadline
        self.role_call_caps = dict(role_call_caps or {})
        self.records = {}
        self.input_reserved = self.output_reserved = 0
        self.poisoned = None
        self.journal_path = None

    def limits(self):
        return {"max_calls": self.max_calls, "max_input_tokens": self.max_input_tokens,
                "max_output_tokens": self.max_output_tokens, "role_call_caps": self.role_call_caps}

    def bind(self, path, profile):
        """Replay a campaign journal. A request claim can never be reused."""
        path = Path(path)
        if self.journal_path is not None and self.journal_path != path:
            raise TransportStopped("Budget already bound to another campaign")
        self.journal_path = path
        if not path.exists() or not path.stat().st_size:
            return False
        events = [json.loads(line) for line in path.read_text().splitlines()]
        first = events[0]
        if (first.get("kind") != "transport_created" or first.get("budget_limits") != self.limits()
                or first.get("profile") != profile.as_dict()):
            raise TransportStopped("Campaign journal/profile/budget mismatch")
        if first.get("deadline_utc") is not None:
            original = time.monotonic() + first["deadline_utc"] - time.time()
            self.deadline = original if self.deadline is None else min(original, self.deadline)
        self.records, self.input_reserved, self.output_reserved, self.poisoned = {}, 0, 0, None
        for e in events:
            key = e.get("request_key")
            if e["kind"] == "reserved":
                if key in self.records:
                    raise TransportStopped("Duplicate durable request claim")
                self.records[key] = {"role": e["role"], "stream": e.get("stream"), "input_upper": e["input_upper"],
                                     "output_cap": e["output_cap"], "phase": "reserved", "request_id": None,
                                     "actual_usage": None, "attempts": 0}
                self.input_reserved += e["input_upper"]
                self.output_reserved += e["output_cap"]
            elif key in self.records and e["kind"] == "dispatch_attempted":
                self.records[key].update(phase="submitted", request_id=e["request_id"])
                self.records[key]["attempts"] = max(self.records[key]["attempts"], e.get("attempt", 1))
            elif key in self.records and e["kind"] == "response_known":
                self.records[key].update(phase="known_length" if e["outcome"] == "known_length" else "known",
                                         request_id=e["request_id"], actual_usage=e["usage"])
            elif e["kind"] == "local_admission_stop":
                if key in self.records:
                    self.records[key]["phase"] = "not_sent"
            elif e["kind"] == "stopped":
                self.poisoned = e.get("stop_reason", "transport_or_receipt_error")
                if key in self.records:
                    self.records[key].update(phase=e.get("phase", "unknown"), actual_usage=e.get("actual_usage"))
            elif e["kind"] == "caller_cancelled_inflight":
                self.poisoned = "caller_cancelled_inflight"
        for key, rec in self.records.items():
            if rec["phase"] == "submitted":
                rp = path.parent / (hashlib.sha256(key.encode()).hexdigest() + ".receipt.json")
                if rp.exists():
                    receipt = json.loads(rp.read_text())
                    finish = validate_receipt(receipt, rec["input_upper"], rec["output_cap"])
                    rec.update(phase="known_length" if finish == "length" else "known",
                               actual_usage=receipt["response"]["usage"], request_id=receipt["request_id"])
                else:
                    rec["phase"] = "unreconciled"
                    self.poisoned = "unreconciled_request_after_restart"
            elif rec["phase"] == "reserved":
                rec["phase"] = "reserved_orphan"
        return True

    def reserve(self, key, role, input_upper, output_cap, stream=None):
        if self.poisoned:
            raise TransportStopped("Transport budget is stopped: " + self.poisoned)
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise TransportStopped("Aggregate wall deadline reached")
        if key in self.records:
            raise TransportStopped("Request key already reserved; do not replay")
        role_calls = sum(x["role"] == role for x in self.records.values())
        if (len(self.records) >= self.max_calls or self.input_reserved + input_upper > self.max_input_tokens
                or self.output_reserved + output_cap > self.max_output_tokens
                or role_calls >= self.role_call_caps.get(role, self.max_calls)):
            raise TransportStopped("Aggregate request/token/role budget exhausted")
        self.records[key] = {"role": role, "stream": stream, "input_upper": input_upper, "output_cap": output_cap,
                             "phase": "reserved", "request_id": None, "actual_usage": None, "attempts": 0}
        self.input_reserved += input_upper
        self.output_reserved += output_cap

    def snapshot(self):
        records = copy.deepcopy(self.records)
        settled_input = sum((r["actual_usage"] or {}).get("prompt_tokens", 0) for r in records.values())
        settled_output = sum((r["actual_usage"] or {}).get("completion_tokens", 0) for r in records.values())
        unresolved = [r for r in records.values() if r["actual_usage"] is None and r["phase"] != "not_sent"
                      and r["phase"] != "rejected_429" and r["phase"] != "known_error"]
        return {"calls_reserved": len(records), "input_reserved": self.input_reserved,
                "output_reserved": self.output_reserved, "settled_input": settled_input,
                "settled_output": settled_output, "unsettled_actual_lower": 0,
                "unsettled_commitment_upper": sum(r["input_upper"] + r["output_cap"] for r in unresolved),
                "poisoned": self.poisoned, "requests": records}


def validate_receipt(receipt, input_upper, output_cap):
    """v1 checks plus the campaign01 repair: finish=length with content null and a
    nonempty reasoning field is a known length result (validated on a copy)."""
    if not isinstance(receipt, dict):
        raise TransportStopped("Invalid receipt object", receipt=receipt)
    data = receipt.get("response")
    if not isinstance(data, dict) or data.get("model") not in MODELS:
        raise TransportStopped("Model identity mismatch", receipt=receipt)
    choices = data.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise TransportStopped("Invalid choices", receipt=receipt)
    c, u = choices[0], data.get("usage")
    if c.get("finish_reason") not in ("stop", "length") or not isinstance(c.get("message"), dict):
        raise TransportStopped("Unsupported finish reason", receipt=receipt)
    m = c["message"]
    if "content" not in m:
        raise TransportStopped("Missing assistant content field", receipt=receipt)
    reasons = [m[k] for k in ("reasoning", "reasoning_content") if m.get(k) is not None]
    if any(not isinstance(x, str) for x in reasons) or len(set(reasons)) > 1:
        raise TransportStopped("Conflicting reasoning fields", receipt=receipt)
    content = m.get("content")
    if content is None and not (c["finish_reason"] == "length" and reasons and reasons[0].strip()):
        raise TransportStopped("Null content without a truncated reasoning output", receipt=receipt)
    if content is not None and not isinstance(content, str):
        raise TransportStopped("Invalid assistant message", receipt=receipt)
    if m.get("role", "assistant") != "assistant":
        raise TransportStopped("Invalid assistant role", receipt=receipt)
    if not isinstance(u, dict) or any(type(u.get(k)) is not int or u[k] < 0 for k in ("prompt_tokens", "completion_tokens")):
        raise TransportStopped("Missing/invalid usage", receipt=receipt)
    if ("total_tokens" in u and type(u["total_tokens"]) is not int) or \
            u.get("total_tokens", u["prompt_tokens"] + u["completion_tokens"]) != u["prompt_tokens"] + u["completion_tokens"]:
        raise TransportStopped("Inconsistent total tokens", receipt=receipt)
    if u["prompt_tokens"] > input_upper or u["completion_tokens"] > output_cap:
        raise TransportStopped("Actual usage exceeds token reservation; deployment mismatch", receipt=receipt)
    for key, sub, max_value in (("prompt_tokens_details", "cached_tokens", u["prompt_tokens"]),
                                ("completion_tokens_details", "reasoning_tokens", u["completion_tokens"])):
        details = u.get(key)
        if details is not None and not isinstance(details, dict):
            raise TransportStopped("Invalid usage details", receipt=receipt)
        value = details.get(sub) if details else None
        if value is not None and (type(value) is not int or not 0 <= value <= max_value):
            raise TransportStopped("Invalid usage subset", receipt=receipt)
    return c["finish_reason"]


def build_body(messages, max_tokens, *, seed=None):
    body = dict(model="minimax-m2", messages=copy.deepcopy(messages), max_tokens=max_tokens,
                stream=False, n=1, temperature=1.0, top_p=.95, top_k=40)
    if seed is not None:
        body["seed"] = seed
    return body


class SenderError(RuntimeError):
    """A send that failed without an HTTP status. sent=False only with local proof."""
    def __init__(self, reason, *, sent=True, timed_out=False):
        super().__init__(reason)
        self.sent, self.timed_out = bool(sent), bool(timed_out)


class SyntheticSender:
    """Test sender: handler(body, attempt) -> {"status", "headers", "body"} or raises SenderError."""
    synthetic = True

    def __init__(self, handler, *, delay=0.0):
        self.handler, self.delay, self.sent = handler, delay, []

    async def send(self, body, timeout):
        self.sent.append(copy.deepcopy(body))
        if self.delay:
            await asyncio.sleep(self.delay)
        result = self.handler(copy.deepcopy(body), len(self.sent))
        if asyncio.iscoroutine(result):
            result = await result
        return result

    def close(self):
        pass


class NRPSender:
    """Live sender. Construction takes the old client's request gate EXCLUSIVELY
    for the whole campaign, so no other old-client request can run beside the
    v2 lanes; it never reads or writes the old client's state file. Requests use
    the old client's subprocess HTTP worker and v1's private cache salt."""
    synthetic = False

    def __init__(self, client_path: Path = OLD_CLIENT_PATH):
        spec = importlib.util.spec_from_file_location("continuous_memory_v2_nrp_client", client_path)
        self.old = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.old)
        self.private = Path(self.old.PRIVATE)
        self._gate = os.open(self.private / "request.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self._gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self._gate)
            self._gate = None
            raise TransportStopped("Another NRP client request is active; v2 needs the gate alone", not_sent=True)

    def _salt(self):
        path = self.private / "cache-salt"
        if not path.exists():
            self.old.private_write(path, base64.b64encode(secrets.token_hex(32).encode()).decode())
        salt = path.read_text().strip()
        if not salt or len(salt) > 128 or any(c in salt for c in "@:/\\\x00"):
            raise TransportStopped("Invalid private cache salt", not_sent=True)
        return salt

    async def send(self, body, timeout):
        salt = self._salt()
        wire = dict(body, cache_salt=salt)
        spec = {"path": "/chat/completions", "body": wire, "timeout": timeout}
        try:
            response = await asyncio.to_thread(self.old._http, spec, timeout)
        except self.old.NRPError as exc:
            raise SenderError(str(exc), sent=True, timed_out="deadline" in str(exc)) from None
        if (not isinstance(response, dict) or type(response.get("status")) is not int
                or not isinstance(response.get("headers", {}), dict)):
            raise SenderError("invalid worker response", sent=True)
        # A gateway can echo request fields in errors; keep the salt out of receipts.
        data = json.loads(json.dumps(response.get("body"), ensure_ascii=False).replace(salt, "[PRIVATE_CACHE_SALT]"))
        return {"status": response["status"], "headers": response.get("headers", {}), "body": data}

    def close(self):
        if self._gate is not None:
            os.close(self._gate)
            self._gate = None


class LaneTransport:
    def __init__(self, profile, evidence_dir, *, budget, tokenizer, sender, admission_core=None,
                 controller=None, ledger=None, max_rate_limited=3, clock=time.monotonic,
                 sleep=asyncio.sleep):
        if sender is None:
            raise ValueError("A sender is required (SyntheticSender in tests, NRPSender live)")
        if not getattr(sender, "synthetic", False) and (
                not isinstance(tokenizer, MiniMaxTokenEstimator) or not tokenizer.provenance.get("hashes_checked")):
            raise ValueError("Live requests require the frozen local tokenizer and template")
        if not getattr(sender, "synthetic", False) and ledger is None:
            raise ValueError("Live requests require the carry-over ledger")
        self.profile, self.budget, self.estimator, self.sender = profile, budget, tokenizer, sender
        self.synthetic = bool(getattr(sender, "synthetic", False))
        self.ledger = ledger
        self.max_rate_limited = max_rate_limited
        self.core = admission_core or AdmissionCore(admission_config())
        self.controller = controller or AdaptiveLanes(self.core, ceiling=self.core.lanes,
                                                      floor=min(2, self.core.lanes))
        self.admission = AsyncAdmission(self.core, clock=clock)
        self.clock, self.sleep = clock, sleep
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.evidence_dir / "transport_events.jsonl"
        self._campaign_fd = os.open(self.evidence_dir / "campaign.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self._campaign_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            resumed = budget.bind(self.log_path, profile)
            if resumed:
                first = json.loads(self.log_path.read_text().splitlines()[0])
                if (first.get("synthetic") != self.synthetic
                        or first.get("estimator") != getattr(tokenizer, "provenance", {})):
                    raise TransportStopped("Campaign estimator or synthetic/live mode changed")
        except BaseException:
            os.close(self._campaign_fd)
            raise
        self.background = set()
        self.inflight_peak = 0
        self._lanes_seen = self.core.lanes
        if not resumed:
            self._event("transport_created", synthetic=self.synthetic, profile=profile.as_dict(),
                        estimator=getattr(tokenizer, "provenance", {}), budget_limits=budget.limits(),
                        admission=self.core.cfg.__dict__,
                        carryover=None if ledger is None else {"entries": len(ledger["entries"])},
                        deadline_utc=None if budget.deadline is None else time.time() + budget.deadline - time.monotonic())
        else:
            self._event("transport_resumed", synthetic=self.synthetic, snapshot=budget.snapshot())

    def close(self):
        if self.core.inflight or self.core.waiters or self.background:
            raise TransportStopped("Cannot close while requests remain active or queued")
        if self._campaign_fd is not None:
            os.close(self._campaign_fd)
            self._campaign_fd = None
        self.sender.close()

    def _event(self, kind, **values):
        record = dict(kind=kind, monotonic=time.monotonic(), utc=time.time(), **values)
        fd = os.open(self.log_path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _save(self, key, suffix, data):
        p = self.evidence_dir / (hashlib.sha256(key.encode()).hexdigest() + "." + suffix + ".json")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())

    def _note_lanes(self, reason):
        if self.core.lanes != self._lanes_seen:
            self._lanes_seen = self.core.lanes
            self._event("lanes_changed", lanes=self.core.lanes, reason=reason)

    def snapshot(self):
        snap = self.budget.snapshot()
        snap.update(lanes=self.core.lanes, inflight_peak=self.inflight_peak,
                    admission_stats=dict(self.core.stats), lane_log=list(self.controller.log))
        return snap

    async def complete(self, messages=None, *, role, request_key, stream="default", deadline=None,
                       prepare=None, seed=None, on_attempt=None, on_result=None, input_upper=None):
        if self._campaign_fd is None:
            raise TransportStopped("Transport is closed", not_sent=True)
        if role not in ROLES:
            raise ValueError("All generation roles must use the shared transport")
        if seed is not None and type(seed) is not int:
            raise ValueError("Seed must be an integer")
        if request_key in self.budget.records:
            raise TransportStopped("Request key already reserved; do not replay", not_sent=True)
        if prepare is None:
            if not isinstance(messages, list) or not messages:
                raise ValueError("Nonempty messages required")
            input_upper = self.estimator.count(messages)
        if type(input_upper) is not int or not 0 < input_upper <= self.profile.max_input_tokens:
            raise TransportStopped("Admission input bound missing or above the profile", not_sent=True)
        state = {"started": False}
        task = asyncio.create_task(self._complete(
            messages, role=role, stream=stream, request_key=request_key, deadline=deadline, prepare=prepare,
            seed=seed, on_attempt=on_attempt, on_result=on_result, input_upper=input_upper, task_state=state))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if state["started"]:
                self.budget.poisoned = self.budget.poisoned or "caller_cancelled_inflight"
                self._event("caller_cancelled_inflight", request_key=request_key)
                self.background.add(task)
                task.add_done_callback(self._background_done)
            else:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            raise

    def _background_done(self, task):
        self.background.discard(task)
        if not task.cancelled():
            task.exception()

    async def drain(self, timeout=None):
        if not self.background:
            return True
        _, pending = await asyncio.wait(tuple(self.background), timeout=timeout)
        return not pending

    def _stop(self, request_key, record, *, reason, phase, unknown, on_result, receipt=None, notify=True):
        local = phase == "not_sent"
        if not local:
            self.budget.poisoned = self.budget.poisoned or (
                "remote_unknown" if unknown else "rate_limit_exhausted" if phase == "rejected_429"
                else "transport_or_receipt_error")
        if record is not None:
            record["phase"] = phase   # called only before a known result is recorded
        self._event("local_admission_stop" if local else "stopped", request_key=request_key,
                    request_id=record["request_id"] if record else None, reason=reason,
                    outcome_unknown=unknown, phase=phase,
                    actual_usage=record["actual_usage"] if record else None,
                    stop_reason=self.budget.poisoned,
                    commitment_retained=(record["input_upper"] + record["output_cap"]) if record and unknown else 0)
        if on_result and notify:
            on_result(request_key, {"outcome": phase, "outcome_unknown": unknown,
                                    "request_id": record["request_id"] if record else None, "receipt": receipt})
        return TransportStopped(reason, outcome_unknown=unknown, receipt=receipt, not_sent=local)

    async def _complete(self, messages, *, role, stream, request_key, deadline, prepare, seed,
                        on_attempt, on_result, input_upper, task_state):
        queued = self.clock()
        cap = self.profile.output_cap(role)
        async with self.admission.permit(stream, role, input_upper, cap) as permit:
            self.inflight_peak = max(self.inflight_peak, len(self.core.inflight))
            if self._campaign_fd is None:
                raise TransportStopped("Transport is closed", not_sent=True)
            if self.budget.poisoned:
                raise TransportStopped("Transport is stopped: " + self.budget.poisoned, not_sent=True)
            effective = min([x for x in (deadline, self.budget.deadline) if x is not None], default=None)
            if effective is not None and effective <= time.monotonic():
                raise TransportStopped("Deadline before preparation", not_sent=True)
            # The memory snapshot is chosen here, after admission: the linearization point.
            final = prepare() if prepare else messages
            if not isinstance(final, list) or not final:
                raise ValueError("Nonempty final messages required")
            final = copy.deepcopy(final)
            count = self.estimator.count(final)
            if count > input_upper:
                raise self._stop(request_key, None, reason="Prepared input exceeds its admission reservation",
                                 phase="not_sent", unknown=False, on_result=None)
            body = build_body(final, cap, seed=seed)
            if len(canonical(body)) > self.profile.max_request_bytes:
                raise self._stop(request_key, None, reason="Request byte limit exceeded",
                                 phase="not_sent", unknown=False, on_result=None)
            payload_hash = digest(body)
            if self.ledger is not None:
                try:
                    check_not_forbidden("", payload_hash, self.ledger)
                except CarryoverError as exc:
                    raise self._stop(request_key, None, reason=str(exc), phase="known_error",
                                     unknown=False, on_result=None) from None
            self.budget.reserve(request_key, role, count, cap, stream=stream)
            record = self.budget.records[request_key]
            self._event("reserved", request_key=request_key, role=role, stream=stream, input_upper=count,
                        admission_input_upper=input_upper, output_cap=cap, payload_sha256=payload_hash,
                        wait_seconds=self.clock() - queued, lanes=self.core.lanes)
            self._save(request_key, "request", body)
            rid = uuid.uuid4().hex
            if self.ledger is not None:
                check_not_forbidden(rid, payload_hash, self.ledger)
            record.update(phase="submitted", request_id=rid)
            if on_attempt:
                on_attempt(request_key, payload_hash, rid, copy.deepcopy(body))
            retries = RetryBudget(max_rate_limited=self.max_rate_limited, max_not_sent=0)
            task_state["started"] = True
            attempt = 0
            while True:
                attempt += 1
                record["attempts"] = attempt
                self._event("dispatch_attempted", request_key=request_key, request_id=rid, role=role,
                            attempt=attempt, payload_sha256=payload_hash)
                remaining = self.profile.http_deadline_seconds
                if effective is not None:
                    remaining = min(remaining, effective - time.monotonic())
                if remaining <= 0:
                    permit.output_tokens = 0
                    raise self._stop(request_key, record, reason="Deadline expired before resend",
                                     phase="rejected_429" if attempt > 1 else "not_sent", unknown=False,
                                     on_result=on_result)
                started = time.monotonic()
                try:
                    response = await self.sender.send(body, remaining)
                except SenderError as exc:
                    permit.unknown = exc.sent
                    raise self._stop(request_key, record, reason="HTTP outcome unknown: " + str(exc),
                                     phase="unknown" if exc.sent else "not_sent", unknown=exc.sent,
                                     on_result=on_result) from None
                except asyncio.CancelledError:
                    # Shutdown while a request may be running: never free its footprint.
                    permit.unknown = True
                    self._stop(request_key, record, reason="Cancelled during send; outcome unknown",
                               phase="unknown", unknown=True, on_result=on_result)
                    raise
                except Exception:
                    permit.unknown = True
                    raise self._stop(request_key, record, reason="Sender raised; outcome unknown",
                                     phase="unknown", unknown=True, on_result=on_result) from None
                latency = time.monotonic() - started
                status, headers = response.get("status"), response.get("headers") or {}
                decision = classify(sent=True, status=status, headers=headers)
                receipt = {"request_id": rid, "http_status": status, "elapsed_seconds": latency,
                           "headers": headers, "response": response.get("body"), "input_upper": count,
                           "payload_sha256": payload_hash, "attempt": attempt}
                if decision["outcome"] == "rate_limited":
                    self.controller.on_rate_limited(self.clock())
                    self._note_lanes("http_429")
                    self._event("rate_limited", request_key=request_key, request_id=rid, attempt=attempt,
                                retry_after_s=decision["retry_after_s"], headers=headers)
                    if retries.allow(decision):
                        await self.sleep(decision["retry_after_s"])
                        continue
                    permit.output_tokens = 0
                    raise self._stop(request_key, record, reason="HTTP 429 resend budget exhausted",
                                     phase="rejected_429", unknown=False, on_result=on_result, receipt=receipt)
                if decision["outcome"] != "known":
                    permit.unknown = decision["outcome"] == "unknown"
                    raise self._stop(request_key, record, reason=f"HTTP {status}; no resend",
                                     phase="unknown" if permit.unknown else "known_error",
                                     unknown=permit.unknown, on_result=on_result, receipt=receipt)
                self._save(request_key, "receipt", receipt)
                try:
                    finish = validate_receipt(receipt, count, cap)
                except TransportStopped as exc:
                    usage = (receipt["response"] or {}).get("usage") if isinstance(receipt["response"], dict) else None
                    if isinstance(usage, dict) and all(type(usage.get(k)) is int for k in ("prompt_tokens", "completion_tokens")):
                        record["actual_usage"] = copy.deepcopy(usage)
                        permit.output_tokens = usage["completion_tokens"]
                    raise self._stop(request_key, record, reason=str(exc), phase="invalid_receipt",
                                     unknown=False, on_result=on_result, receipt=receipt) from None
                usage = copy.deepcopy(receipt["response"]["usage"])
                record.update(phase="known_length" if finish == "length" else "known", actual_usage=usage)
                permit.output_tokens = usage["completion_tokens"]
                self.controller.on_speed_sample(self.clock(), speed_sample(usage["completion_tokens"], latency))
                self.controller.tick(self.clock())
                self._note_lanes("speed_or_quiet")
                result = dict(receipt, outcome="known_length" if finish == "length" else "known_stop",
                              request_key=request_key, synthetic=self.synthetic, output_cap=cap)
                self._event("response_known", request_key=request_key, request_id=rid, outcome=result["outcome"],
                            usage=usage, latency_s=latency, attempts=attempt, cash_cost_usd=None,
                            reasoning_is_completion_subset=True)
                if on_result:
                    on_result(request_key, result)
                return result

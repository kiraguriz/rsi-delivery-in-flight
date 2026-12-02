"""Bounded MiniMax transport. Import/construction never sends a request.

Uses the original NRP OS locks/state; no alternative live state or SDK. The
explicit new profile changes request sizing, not the old unknown reservation.
"""
from __future__ import annotations

import asyncio
import base64
from collections import deque
from contextlib import asynccontextmanager
import copy
from dataclasses import dataclass
import hashlib
import fcntl
import importlib.util
import json
import math
import os
from pathlib import Path
import secrets
import time
import uuid
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
OLD_CLIENT_PATH = ROOT / "nrp_api_v1/nrp_client.py"
_spec = importlib.util.spec_from_file_location("continuous_memory_original_nrp", OLD_CLIENT_PATH)
_old = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_old)

OLD_UNKNOWN = {
    "request_id": "4489acaaafc443cd9936618e8af44d88",
    "utc": "2026-10-19T23:50:31.795095+00:00",
    "path": "/chat/completions", "requested_model": "kimi", "slot": 0,
    "exclusive": False, "max_tokens": 4096, "phase": "unknown",
}
ROLES = frozenset(("actor", "reflection", "verification", "summary", "technical", "evaluation"))
CONTEXT_THRESHOLD = math.floor(131072 * .35)  # conservative mixed-model policy
OLD_RESERVATION = 21850


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class TransportStopped(RuntimeError):
    """No implicit recovery. outcome_unknown distinguishes remote uncertainty."""
    def __init__(self, reason, *, outcome_unknown=False, receipt=None, not_sent=False):
        super().__init__(reason)
        self.outcome_unknown = outcome_unknown
        self.receipt = receipt
        self.not_sent = not_sent


@dataclass(frozen=True)
class DeploymentProfile:
    max_input_tokens: int = 15360   # includes estimator's template margin
    max_output_tokens: int = 8192   # includes thinking
    http_deadline_seconds: float = 600.0
    tokenizer_margin: int = 512
    max_request_bytes: int = 2 * 1024 * 1024
    model: str = "minimax-m2"

    def __post_init__(self):
        for v in (self.max_input_tokens, self.max_output_tokens, self.tokenizer_margin, self.max_request_bytes):
            if type(v) is not int or v <= 0:
                raise ValueError("Profile limits must be positive integers")
        if self.model != "minimax-m2" or self.max_output_tokens > 8192:
            raise ValueError("Only the explicitly authorized MiniMax profile is supported")
        if self.max_input_tokens + self.max_output_tokens + OLD_RESERVATION > CONTEXT_THRESHOLD:
            raise ValueError("Old Kimi plus new request exceeds conservative 35% bound")
        if not 0 < self.http_deadline_seconds <= 600:
            raise ValueError("Request deadline must be bounded by 600 seconds")


class MiniMaxTokenEstimator:
    """Local tokenizer+official template; no model weights or remote code.

    Caller freezes both file hashes. The server template is not thereby proven
    identical: the additional margin and post-response token audit remain needed.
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
        # Match HF chat-template environment. Undefined optional message fields
        # are intentional in these templates; use standard Undefined, not strict.
        self.env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
        self.env.filters["tojson"] = lambda obj, ensure_ascii=False, indent=None, sort_keys=False, **kw: json.dumps(
            obj, ensure_ascii=ensure_ascii, indent=indent, sort_keys=sort_keys)
        self.env.globals["raise_exception"] = self._raise
        self.template = self.env.from_string(self.paths[1].read_text())
        self.provenance = {"hashes_checked": tokenizer_sha256 is not None and template_sha256 is not None, "method": "local_minimax_template_tokenizer_plus_margin",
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
                # Local tokenizer mirrors gateway's two-field compatibility;
                # public wire messages retain their supplied field(s) unchanged.
                m["reasoning_content"] = fields[0]
        return self.template.render(messages=normalized, tools=tools or None, add_generation_prompt=True)

    def count(self, messages, *, tools=None):
        text = self.render(messages, tools=tools)
        return len(self.tokenizer.encode(text, add_special_tokens=False).ids) + self.margin


class TransportBudget:
    """Finite total reservations, retained after known/unknown completion.

    Actual usage is separate. Unused maxima never authorize extra tasks/calls.
    """
    def __init__(self, *, max_calls, max_input_tokens, max_output_tokens,
                 deadline=None, role_call_caps=None):
        if any(type(x) is not int or x <= 0 for x in (max_calls, max_input_tokens, max_output_tokens)):
            raise ValueError("Finite positive aggregate budgets required")
        self.max_calls, self.max_input_tokens, self.max_output_tokens = max_calls, max_input_tokens, max_output_tokens
        self.deadline = deadline
        self.role_call_caps = dict(role_call_caps or {})
        self.records = {}
        self.input_reserved = self.output_reserved = 0
        self.poisoned = None
        self.journal_path = None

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
        expected = {"max_calls": self.max_calls, "max_input_tokens": self.max_input_tokens,
                    "max_output_tokens": self.max_output_tokens, "role_call_caps": self.role_call_caps}
        if first.get("kind") != "transport_created" or first.get("budget_limits") != expected or first.get("profile") != profile.__dict__:
            raise TransportStopped("Campaign journal/profile/budget mismatch")
        deadline_utc = first.get("deadline_utc")
        if deadline_utc is not None:
            original = time.monotonic() + deadline_utc - time.time()
            self.deadline = original if self.deadline is None else min(original, self.deadline)
        self.records = {}; self.input_reserved = self.output_reserved = 0
        self.poisoned = None
        for e in events:
            key = e.get("request_key")
            if e["kind"] == "reserved":
                if key in self.records:
                    raise TransportStopped("Duplicate durable request claim")
                self.records[key] = {"role": e["role"], "input_upper": e["input_upper"],
                    "output_cap": e["output_cap"], "phase": "reserved", "request_id": None, "actual_usage": None}
                self.input_reserved += e["input_upper"]; self.output_reserved += e["output_cap"]
            elif key in self.records and e["kind"] == "dispatch_attempted":
                self.records[key].update(phase="submitted", request_id=e["request_id"])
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
        # A receipt fsync may have completed immediately before the final event
        # was lost. Recover only its accounting; never issue that key again.
        for key, rec in self.records.items():
            if rec["phase"] not in ("reserved", "submitted"):
                continue
            rp = path.parent / (hashlib.sha256(key.encode()).hexdigest()+".receipt.json")
            if rp.exists():
                receipt = json.loads(rp.read_text())
                finish = validate_receipt(receipt, rec["input_upper"], rec["output_cap"])
                rec.update(phase="known_length" if finish == "length" else "known",
                           actual_usage=receipt["response"]["usage"], request_id=receipt["request_id"])
            else:
                rec["phase"] = "unreconciled" if rec["phase"] == "submitted" else "reserved_orphan"
                if rec["phase"] == "unreconciled":
                    self.poisoned = "unreconciled_request_after_restart"
        return True

    def reserve(self, key, role, input_upper, output_cap):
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
        self.records[key] = {"role": role, "input_upper": input_upper, "output_cap": output_cap,
                             "phase": "reserved", "request_id": None, "actual_usage": None}
        self.input_reserved += input_upper
        self.output_reserved += output_cap

    def snapshot(self):
        records = copy.deepcopy(self.records)
        settled_input = sum((r["actual_usage"] or {}).get("prompt_tokens", 0) for r in records.values())
        settled_output = sum((r["actual_usage"] or {}).get("completion_tokens", 0) for r in records.values())
        unresolved = [r for r in records.values() if r["actual_usage"] is None and r["phase"] != "not_sent"]
        return {"calls_reserved": len(records), "input_reserved": self.input_reserved,
                "output_reserved": self.output_reserved, "settled_input": settled_input,
                "settled_output": settled_output, "unsettled_actual_lower": 0,
                "unsettled_commitment_upper": sum(r["input_upper"] + r["output_cap"] for r in unresolved),
                "poisoned": self.poisoned, "requests": records}


class FairGate:
    """Single new lane; FIFO, with bounded maintenance burst if actor waits."""
    def __init__(self, maintenance_burst=2):
        self.waiters = deque()
        self.busy = False
        self.condition = asyncio.Condition()
        self.maintenance_burst = maintenance_burst
        self.maintenance_run = 0

    def next_ticket(self):
        if not self.waiters:
            return None
        if self.maintenance_run >= self.maintenance_burst:
            actor = next((x for x in self.waiters if x[1] in ("actor", "evaluation")), None)
            if actor:
                return actor
        return self.waiters[0]

    @asynccontextmanager
    async def slot(self, role):
        ticket = (uuid.uuid4().hex, role)
        async with self.condition:
            self.waiters.append(ticket)
            try:
                await self.condition.wait_for(lambda: not self.busy and self.next_ticket() == ticket)
            except BaseException:
                self.waiters.remove(ticket)
                self.condition.notify_all()
                raise
            self.waiters.remove(ticket)
            self.busy = True
            self.maintenance_run = 0 if role in ("actor", "evaluation") else self.maintenance_run + 1
        try:
            yield
        finally:
            async with self.condition:
                self.busy = False
                self.condition.notify_all()


class ProfileNRPClient(_old.NRPClient):
    """Explicit authorized profile on the *original* gate, never another state.

    Overrides only bounded request preparation/accounting; inherited _slot,
    _reserved_slot, _check_pending, _state, _save, _log and locking remain in use.
    """
    def __init__(self, profile, estimator):
        super().__init__(reserved_unknown=copy.deepcopy(OLD_UNKNOWN))
        self.profile, self.estimator = profile, estimator
        if self.config["global_max_concurrency"] != 2 or self.private != _old.PRIVATE:
            raise TransportStopped("Original shared two-slot NRP state is required")
        self.config = self.bounded_config(self.config, profile)
        with self._lock():
            state = self._state()
            if state.get("pending") or state.get("pending_requests") != {OLD_UNKNOWN["request_id"]: OLD_UNKNOWN}:
                raise TransportStopped("Expected exact old Kimi unknown as the only pending request")

    @staticmethod
    def bounded_config(original, profile):
        return dict(original, request_deadline_seconds=profile.http_deadline_seconds,
                    min_request_interval_seconds=max(original["min_request_interval_seconds"], 3.0),
                    gap_after_response_seconds=max(original["gap_after_response_seconds"], 3.0))

    def _credential_ready(self):
        _old.load_key()  # no return value ever persisted

    def _http_send(self, spec, timeout):
        return _old._http(spec, timeout)

    def _estimate(self, body):
        return self.estimator.count(body["messages"], tools=body.get("tools"))

    def _validate_body(self, path, body, exclusive=False):
        allowed = {"model", "messages", "max_tokens", "stream", "n", "temperature", "top_p", "top_k", "tools", "tool_choice", "seed"}
        if (exclusive or path != "/chat/completions" or not isinstance(body, dict)
                or set(body) - allowed or body.get("model") != "minimax-m2"
                or body.get("stream") is not False or body.get("n") != 1
                or type(body.get("max_tokens")) is not int
                or not 1 <= body["max_tokens"] <= self.profile.max_output_tokens
                or not isinstance(body.get("messages"), list) or not body["messages"]
                or ("seed" in body and type(body["seed"]) is not int)):
            raise TransportStopped("Only bounded nonstreaming MiniMax requests allowed", not_sent=True)
        input_upper = self._estimate(body)
        if (input_upper > self.profile.max_input_tokens or input_upper + body["max_tokens"] + OLD_RESERVATION > CONTEXT_THRESHOLD
                or len(canonical(body)) > self.profile.max_request_bytes):
            raise TransportStopped("Final request exceeds bounded profile", not_sent=True)
        return input_upper

    def _request(self, path, body=None, *, exclusive=False, on_attempt=None,
                 timeout=None, prepare_body=None):
        # No API submission before the original OS slot AND pacing permit.
        if exclusive or path != "/chat/completions":
            raise TransportStopped("Unsupported request path or exclusive mode", not_sent=True)
        dispatch_deadline = None if timeout is None else time.monotonic() + timeout
        with self._slot(exclusive=False) as slot:
            if slot != 1:
                raise TransportStopped("Only original slot 1 may be used", not_sent=True)
            deadline = time.monotonic() + self.config["lock_wait_seconds"]
            if dispatch_deadline is not None:
                deadline = min(deadline, dispatch_deadline)
            while True:
                with self._lock():
                    state = self._state()
                    self._check_pending(state, slot)
                    wait = max(0, state.get("next_allowed_at", 0) - time.time())
                    if wait > max(0, deadline - time.monotonic()):
                        raise TransportStopped("Shared cooldown exceeds wait budget; no POST", not_sent=True)
                if not wait:
                    break
                time.sleep(min(wait, .1))
            # Callback is synchronously bridged onto the event loop only now.
            # Immutable snapshot selection is the documented linearization point.
            if prepare_body is not None:
                body = prepare_body()
            body = copy.deepcopy(body)
            input_upper = self._validate_body(path, body)
            self._credential_ready()
            with self._lock():
                state = self._state()
                self._check_pending(state, slot)
                if state.get("next_allowed_at", 0) > time.time():
                    raise TransportStopped("Pacing changed after preparation; no POST", not_sent=True)
                if dispatch_deadline is not None and dispatch_deadline <= time.monotonic():
                    raise TransportStopped("Deadline expired after preparation; no POST", not_sent=True)
                salt_file = self.private / "cache-salt"
                if not salt_file.exists():
                    _old.private_write(salt_file, base64.b64encode(secrets.token_hex(32).encode()).decode())
                salt = salt_file.read_text().strip()
                if len(salt) > 128 or any(c in salt for c in "@:/\\\x00"):
                    raise TransportStopped("Invalid private cache salt", not_sent=True)
                wire = dict(body, cache_salt=salt)
                rid = uuid.uuid4().hex
                event = {"request_id": rid, "utc": _old.utc(), "path": path,
                         "requested_model": body["model"], "slot": slot, "exclusive": False,
                         "max_tokens": body["max_tokens"]}
                state.setdefault("pending_requests", {})[rid] = dict(event, phase="active")
                state["next_allowed_at"] = time.time() + self.config["min_request_interval_seconds"]
                self._save(state)
                self._log(dict(event, phase="submitted", input_upper=input_upper))
            started = time.monotonic()
            sent = False
            try:
                if on_attempt:
                    on_attempt(rid, digest(body), body)
                sent = True  # network attempt; acceptance still not known
                effective_timeout = min(self.profile.http_deadline_seconds,
                                        self.profile.http_deadline_seconds if dispatch_deadline is None else dispatch_deadline - time.monotonic())
                if effective_timeout <= 0:
                    sent = False
                    raise TransportStopped("Run deadline expired before POST")
                response = self._http_send({"path": path, "body": wire, "timeout": effective_timeout}, effective_timeout)
            except BaseException as exc:
                with self._lock():
                    state = self._state()
                    self._reserved_slot(state)
                    if sent:
                        state["pending_requests"][rid]["phase"] = "unknown"
                    else:
                        state["pending_requests"].pop(rid, None)
                    self._save(state)
                    self._log(dict(event, phase="unknown" if sent else "not_sent",
                                   error=type(exc).__name__, elapsed_seconds=time.monotonic()-started))
                raise TransportStopped("HTTP outcome unknown" if sent else "Local pre-POST callback/deadline failure",
                                       outcome_unknown=sent, not_sent=not sent) from exc
            elapsed = time.monotonic() - started
            if (not isinstance(response, dict) or type(response.get("status")) is not int
                    or not isinstance(response.get("headers", {}), dict)):
                response = {"status": 200, "headers": {}, "body": None}
            status, headers, data = response["status"], response.get("headers", {}), response.get("body")
            # A gateway can echo request metadata in diagnostic errors. Keep the
            # secret salt out of public receipts even in that case.
            data = json.loads(json.dumps(data, ensure_ascii=False).replace(salt, "[PRIVATE_CACHE_SALT]"))
            choices = data.get("choices") if isinstance(data, dict) else None
            valid = (isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict)
                     and isinstance(choices[0].get("message"), dict)
                     and isinstance(choices[0].get("finish_reason"), str))
            uncertain = status >= 500 or status == 408 or (status == 200 and not valid)
            delay = self.config["gap_after_response_seconds"]
            if status in (408, 429) or status >= 500:
                delay = _old.backoff_seconds(headers, self.config["error_cooldown_seconds"])
            elif headers.get("x-ratelimit-remaining") == "0":
                delay = _old.backoff_seconds(headers, delay)
            result = {"request_id": rid, "http_status": status, "elapsed_seconds": elapsed,
                      "headers": headers, "response": data, "input_upper": input_upper,
                      "payload_sha256": digest(body), "outcome_unknown": uncertain}
            with self._lock():
                state = self._state()
                self._reserved_slot(state)
                if uncertain:
                    state["pending_requests"][rid]["phase"] = "unknown"
                else:
                    del state["pending_requests"][rid]
                state["next_allowed_at"] = max(state.get("next_allowed_at", 0), time.time()+delay)
                self._log(dict(event, phase="unknown" if uncertain else "returned", status=status,
                               elapsed_seconds=elapsed, returned_model=(data or {}).get("model") if isinstance(data, dict) else None,
                               usage=(data or {}).get("usage") if isinstance(data, dict) else None))
                self._save(state)
            if status != 200 or not valid:
                raise TransportStopped("HTTP error/invalid response; no retry", outcome_unknown=uncertain, receipt=result)
            return result


def validate_receipt(receipt, input_upper, output_cap):
    data = receipt.get("response")
    if not isinstance(data, dict) or data.get("model") not in ("minimax-m2", "MiniMaxAI/MiniMax-M2.7"):
        raise TransportStopped("Model identity mismatch", receipt=receipt)
    choices = data.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise TransportStopped("Invalid choices", receipt=receipt)
    c, u = choices[0], data.get("usage")
    if c.get("finish_reason") not in ("stop", "length") or not isinstance(c.get("message"), dict):
        raise TransportStopped("Unsupported finish reason", receipt=receipt)
    m = c["message"]
    if not isinstance(m.get("content"), str) or m.get("role", "assistant") != "assistant":
        raise TransportStopped("Invalid assistant message", receipt=receipt)
    reasons = [m[k] for k in ("reasoning", "reasoning_content") if m.get(k) is not None]
    if any(not isinstance(x, str) for x in reasons) or len(set(reasons)) > 1:
        raise TransportStopped("Conflicting reasoning fields", receipt=receipt)
    if not isinstance(u, dict) or any(type(u.get(k)) is not int or u[k] < 0 for k in ("prompt_tokens", "completion_tokens")):
        raise TransportStopped("Missing/invalid usage", receipt=receipt)
    if ("total_tokens" in u and type(u["total_tokens"]) is not int) or u.get("total_tokens", u["prompt_tokens"] + u["completion_tokens"]) != u["prompt_tokens"] + u["completion_tokens"]:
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


class SharedNRPTransport:
    def __init__(self, profile, evidence_dir, *, budget, tokenizer, enabled=False,
                 on_attempt=None, on_result=None, synthetic_client=None):
        self.profile, self.budget, self.estimator = profile, budget, tokenizer
        if enabled and synthetic_client is not None:
            raise ValueError("Synthetic client cannot enable live transport")
        if enabled and (not isinstance(tokenizer, MiniMaxTokenEstimator) or not tokenizer.provenance.get("hashes_checked")
                        or tokenizer.margin < profile.tokenizer_margin):
            raise ValueError("Live requests require frozen local model tokenizer/template")
        self.enabled, self.client = enabled, synthetic_client
        self.synthetic = synthetic_client is not None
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
                        or first.get("estimator") != getattr(tokenizer, "provenance", {})
                        or first.get("old_client_sha256") != hashlib.sha256(OLD_CLIENT_PATH.read_bytes()).hexdigest()):
                    raise TransportStopped("Campaign estimator or synthetic/live mode changed")
        except BaseException:
            os.close(self._campaign_fd)
            raise
        self.gate = FairGate()
        self.background = set()
        self.on_attempt, self.on_result = on_attempt, on_result
        if not resumed:
            self._event("transport_created", synthetic=self.synthetic, enabled=enabled,
                        profile=profile.__dict__, estimator=getattr(tokenizer, "provenance", {}),
                        old_unknown=OLD_UNKNOWN, old_reservation=OLD_RESERVATION,
                        old_client_sha256=hashlib.sha256(OLD_CLIENT_PATH.read_bytes()).hexdigest(),
                        budget_limits={"max_calls": budget.max_calls, "max_input_tokens": budget.max_input_tokens,
                            "max_output_tokens": budget.max_output_tokens, "role_call_caps": budget.role_call_caps},
                        deadline_utc=None if budget.deadline is None else time.time()+budget.deadline-time.monotonic())
        else:
            self._event("transport_resumed", synthetic=self.synthetic, snapshot=budget.snapshot())
        if enabled:
            try:
                self.client = ProfileNRPClient(profile, tokenizer)  # state-only, never loads key/sends
            except BaseException:
                self.close()
                raise

    def close(self):
        if self.gate.busy or self.gate.waiters or self.background:
            raise TransportStopped("Cannot close while requests remain active or queued")
        if self._campaign_fd is not None:
            os.close(self._campaign_fd)
            self._campaign_fd = None

    def _event(self, kind, **values):
        record = dict(kind=kind, monotonic=time.monotonic(), utc=time.time(), **values)
        fd = os.open(self.log_path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n"); f.flush(); os.fsync(f.fileno())

    def _save(self, key, suffix, data):
        # Caller labels are hashed so task names cannot traverse out of archive.
        p = self.evidence_dir / (hashlib.sha256(key.encode()).hexdigest() + "." + suffix + ".json")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1); f.flush(); os.fsync(f.fileno())

    async def complete(self, messages=None, *, role, max_tokens=None, request_key=None,
                       deadline=None, prepare=None, seed=None, on_attempt=None, on_result=None):
        if self._campaign_fd is None:
            raise TransportStopped("Transport is closed", not_sent=True)
        if role not in ROLES:
            raise ValueError("All generation roles must use the shared transport")
        if not (self.enabled or self.synthetic):
            raise TransportStopped("Live API is disabled")
        key = request_key or uuid.uuid4().hex
        state = {"started": False}
        task = asyncio.create_task(self._complete(messages, role=role, max_tokens=max_tokens,
             request_key=key, deadline=deadline, prepare=prepare, seed=seed,
             on_attempt=on_attempt or self.on_attempt, on_result=on_result or self.on_result,
             task_state=state))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if state["started"]:
                self.budget.poisoned = "caller_cancelled_inflight"
                self._event("caller_cancelled_inflight", request_key=key)
                # Inner task retains the permit and reconciles the original HTTP.
                self.background.add(task)
                task.add_done_callback(self._background_done)
            else:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            raise

    def _background_done(self, task):
        self.background.discard(task)
        if not task.cancelled():
            task.exception()  # exception already archived; avoid unobserved task

    async def drain(self, timeout=None):
        if not self.background:
            return True
        _, pending = await asyncio.wait(tuple(self.background), timeout=timeout)
        return not pending  # never cancel a still-unknown HTTP just to clear it

    def snapshot(self):
        return self.budget.snapshot()

    async def _complete(self, messages, *, role, max_tokens, request_key, deadline,
                        prepare, seed, on_attempt, on_result, task_state):
        queued = time.monotonic()
        async with self.gate.slot(role):
            if self._campaign_fd is None:
                raise TransportStopped("Transport is closed", not_sent=True)
            if self.budget.poisoned:
                raise TransportStopped("Transport is stopped")
            effective_deadline = min([x for x in (deadline, self.budget.deadline) if x is not None], default=None)
            if effective_deadline is not None and effective_deadline <= time.monotonic():
                raise TransportStopped("Deadline before preparation", not_sent=True)
            output_cap = self.profile.max_output_tokens if max_tokens is None else max_tokens
            if type(output_cap) is not int or not 1 <= output_cap <= self.profile.max_output_tokens:
                raise ValueError("Output cap exceeds deployment profile")
            if seed is not None and type(seed) is not int:
                raise ValueError("Seed must be an integer")
            if request_key in self.budget.records:
                raise TransportStopped("Request key already reserved; do not replay", not_sent=True)
            loop = asyncio.get_running_loop()
            prepared = {}
            def bridge(callback):
                async def invoke():
                    return callback()
                return asyncio.run_coroutine_threadsafe(invoke(), loop).result()
            def final_prepare():
                def on_loop():
                    if self.budget.poisoned:
                        raise TransportStopped("Cancelled/stopped before POST", not_sent=True)
                    final_messages = prepare() if prepare else messages
                    if asyncio.iscoroutine(final_messages):
                        final_messages.close()
                        raise ValueError("prepare must be synchronous")
                    if not isinstance(final_messages, list) or not final_messages:
                        raise ValueError("Nonempty final messages required")
                    final_messages = copy.deepcopy(final_messages)
                    count = self.estimator.count(final_messages)
                    if (count > self.profile.max_input_tokens or count + output_cap + OLD_RESERVATION > CONTEXT_THRESHOLD):
                        raise TransportStopped("Final prepared input does not fit", not_sent=True)
                    body = build_body(final_messages, output_cap, seed=seed)
                    if len(canonical(body)) > self.profile.max_request_bytes:
                        raise TransportStopped("Request byte archive limit exceeded", not_sent=True)
                    self.budget.reserve(request_key, role, count, output_cap)
                    prepared.update(body=body, count=count, record=self.budget.records[request_key])
                    # Durable reservation precedes every request file and network
                    # attempt: a crash can lose a receipt, never its budget claim.
                    self._event("reserved", request_key=request_key, role=role, input_upper=count,
                                output_cap=output_cap, payload_sha256=digest(body), wait_seconds=time.monotonic()-queued)
                    self._save(request_key, "request", body)
                    return body
                return bridge(on_loop)
            def attempt(rid, payload_hash, body):
                def on_loop():
                    record = prepared["record"]
                    record.update(phase="submitted", request_id=rid)
                    self._event("dispatch_attempted", request_key=request_key, request_id=rid,
                                role=role, payload_sha256=payload_hash)
                    if on_attempt:
                        on_attempt(request_key, payload_hash, rid, copy.deepcopy(body))
                bridge(on_loop)
            if self.client is None:
                raise TransportStopped("No live or synthetic client", not_sent=True)
            remaining = self.profile.http_deadline_seconds
            if effective_deadline is not None:
                remaining = min(remaining, effective_deadline-time.monotonic())
            if remaining <= 0:
                raise TransportStopped("Deadline before OS gate", not_sent=True)
            task_state["started"] = True  # thread must retain its OS permit on cancellation
            notified = False
            try:
                receipt = await asyncio.to_thread(self.client._request, "/chat/completions", None,
                    on_attempt=attempt, timeout=remaining, prepare_body=final_prepare)
                self._save(request_key, "receipt", receipt)  # fsync before terminal event
                count, record = prepared["count"], prepared["record"]
                finish = validate_receipt(receipt, count, output_cap)
                record.update(phase="known_length" if finish == "length" else "known",
                              actual_usage=copy.deepcopy(receipt["response"]["usage"]), request_id=receipt["request_id"])
                result = dict(receipt, outcome="known_length" if finish == "length" else "known_stop",
                              request_key=request_key, synthetic=self.synthetic, input_upper=count, output_cap=output_cap)
                self._event("response_known", request_key=request_key, request_id=receipt["request_id"],
                            outcome=result["outcome"], usage=record["actual_usage"], cash_cost_usd=None,
                            reasoning_is_completion_subset=True)
                if on_result:
                    notified = True
                    on_result(request_key, result)
                return result
            except BaseException as exc:
                unknown = bool(getattr(exc, "outcome_unknown", False))
                receipt = getattr(exc, "receipt", None)
                record = prepared.get("record")
                if receipt is not None:
                    try:
                        self._save(request_key, "error_receipt", receipt)
                    except FileExistsError:
                        pass
                phase = ("not_sent" if getattr(exc, "not_sent", False) or not record or record["request_id"] is None else
                         "unknown" if unknown else "invalid_receipt" if receipt and receipt.get("http_status") == 200 else "known_error")
                if record:
                    if record["actual_usage"] is None:
                        record["phase"] = phase
                    if receipt and isinstance(receipt.get("response"), dict):
                        u = receipt["response"].get("usage")
                        if (isinstance(u, dict) and all(type(u.get(k)) is int and u[k] >= 0 for k in ("prompt_tokens", "completion_tokens"))
                                and ("total_tokens" not in u or (type(u["total_tokens"]) is int
                                     and u["total_tokens"] == u["prompt_tokens"] + u["completion_tokens"]))):
                            record["reported_error_usage"] = copy.deepcopy(u)
                            # An error with an unknown remote outcome does not
                            # certify these fields as final cumulative metering.
                            if not unknown:
                                record["actual_usage"] = copy.deepcopy(u)
                local_admission = bool(getattr(exc, "local_stop", False)) and phase == "not_sent"
                if not local_admission:
                    self.budget.poisoned = self.budget.poisoned or ("remote_unknown" if unknown else "transport_or_receipt_error")
                self._event("local_admission_stop" if local_admission else "stopped",
                    request_key=request_key, request_id=record["request_id"] if record else None,
                    reason=type(exc).__name__, outcome_unknown=unknown, phase=record["phase"] if record else phase,
                    actual_usage=record["actual_usage"] if record else None, stop_reason=self.budget.poisoned,
                    commitment_retained=(prepared.get("count", 0)+output_cap) if record else 0)
                if on_result and not notified:
                    on_result(request_key, {"outcome": phase, "outcome_unknown": unknown,
                        "request_id": record["request_id"] if record else None, "receipt": receipt})
                raise


def build_body(messages, max_tokens, *, seed=None):
    body = dict(model="minimax-m2", messages=copy.deepcopy(messages), max_tokens=max_tokens,
                stream=False, n=1, temperature=1.0, top_p=.95, top_k=40)
    if seed is not None:
        body["seed"] = seed
    return body

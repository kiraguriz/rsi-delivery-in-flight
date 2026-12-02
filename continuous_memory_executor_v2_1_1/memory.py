"""Versioned public memory (v2); standard library only, no model/network/environment code.

v1.1 (see DESIGN_V1_1.zh-CN.md): quotes are resolved mechanically to exact source
spans and admitted per reference; a trial revision may be held by up to
`trial_capacity` recipients (default 2) and busy entries are skipped one by one;
entry scopes keep only semantic keys; snapshots derive two frozen evaluation
views; unresolved dependency ids are dropped and recorded instead of fatal.

v2 (outcome_signal=True, see DESIGN_V2.zh-CN.md): the coordinator records each
practice source's binary result (pass/fail/unknown) with record_outcome. Only
that bit is stored, never test contents. A trial entry becomes supported when
its own source passed, or when a recipient that adopted it with a direct check
passed; the v1 two-source rule still applies. Entries whose source did not pass
stay trial and carry a rendered note. Refutations still make entries disputed.
With outcome_signal=False the store behaves exactly as v1.1.

Coordinator contract
--------------------
MemoryStore(path, mode='A-live', source_batches=[['P01', 'P02']], run_id='r1')
append_public_event({id, source_id, kind, text, scope, check?}) -> event id
  kind: observation | action | local_check | verified_check. check contains claim_key, result
  (support/refute/unknown), direct=True, action_ref (a same-source action id).
  Only verified_check contributes votes; it additionally binds original public
  evidence_refs/evidence_quotes and one verification_id per source. It is derived
  from the coordinator's one budgeted verifier job, never an overwritten raw event.
commit({source_id, idempotency_key, operations}, expected_version) -> receipt
  add/revise: claim_key, claim, procedure, check (text), scope, evidence_refs,
  evidence_quotes {event_id: exact quote}, optionally entry_id, tags;
  revise additionally expected_revision. semantic_verified=True means the
  coordinator's budgeted semantic check accepted the patch. Without it the
  candidate is quarantined. The store proves bindings, not natural-language truth.
close_source(source_id, terminal) -> receipt; terminal is known, never unknown.
snapshot_for_task(task_id, first_send=True) -> immutable MemorySnapshot. N is
empty; S/A-new pin the entire semantic snapshot; A-live refreshes. Call on actual
first-send preparation, not task allocation. Subsequent selection remains dynamic
within the pinned snapshot. select(snapshot, query, max_tokens) -> Selection.
reserve_selection(selection, recipient, deadline) -> {revision_id: ticket_id}.
record_dispatch(request_id, recipient, selection, request_payload, tickets)
  -> {exposure_ids, request_hash}. request_payload is the EXACT final JSON body;
  caller sends that body. A selection is not exposure; known=False is ambiguous.
record_response(request_id, known=True/False); append_check(exposure_id,
  evidence_refs, adopted, result, idempotency_key) verifies direct action/check.
record_not_sent(request_id) closes only an initial dispatch attempt for which the
  trusted transport proved no POST happened; it cannot erase a known/unknown result.
close_trials(recipient, reason='task_end') / expire_trials(now) release only
resource leases, never silently change semantic confidence. Unknown dispatches
retain their possible-exposure lease. Feedback itself never releases a lease.

S stores pending patches/feedback separately. A batch releases when every fixed
member has known termination. Independently ready batches may release; ready
patches are rebased in candidate-ready journal order. Pending contents do not
affect published wording, status, index, retrieval or trial availability.

The JSONL journal is fsync'd, hash chained, and protected with flock + an RLock.
Every public operation reloads under lock, so separate coordinator processes see
one committer/CAS. An incomplete/corrupt tail fails closed; no silent truncation.
Snapshots/Selections are immutable JSON values, not aliases into mutable state.
"""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .quotes import resolve_quote


class MemoryErrorBase(ValueError):
    pass


class CASConflict(MemoryErrorBase):
    pass


class InvalidEvidence(MemoryErrorBase):
    pass


class JournalCorrupt(MemoryErrorBase):
    pass


class TrialUnavailable(MemoryErrorBase):
    pass


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def token_upper_bound(text: str) -> int:
    """UTF-8 bytes: a deliberately conservative payload bound, NOT exact tokens."""
    return len(text.encode("utf-8"))


# Applicability keys an entry may require. Task image ids and the benchmark's
# coarse category labels only describe the source task, so v1.1 never matches on them.
SEMANTIC_SCOPE_KEYS = ("benchmark", "platform", "architecture", "families")
# Frozen evaluation views derived from one runtime snapshot.
EVALUATION_VIEWS = {"supported": frozenset({"supported"}),
                    "supported_plus_trial": frozenset({"supported", "trial"})}
# v2 binary practice results; the store never sees anything else about the checks.
OUTCOMES = frozenset({"pass", "fail", "unknown"})
SOURCE_NOT_PASSED_NOTE = ("The source attempt did not pass its task checks (or its result is "
                          "unknown); treat this as an unverified hint.")


@dataclass(frozen=True)
class MemorySnapshot:
    version: int
    payload_json: str
    sha256: str

    @property
    def entries(self) -> list[dict]:
        return json.loads(self.payload_json)["entries"]

    def as_dict(self) -> dict:
        return {"version": self.version, "payload_json": self.payload_json, "sha256": self.sha256}

    @classmethod
    def from_dict(cls, value: dict) -> "MemorySnapshot":
        obj = cls(**value)
        obj.validate()
        return obj

    def validate(self) -> None:
        if hashlib.sha256(self.payload_json.encode()).hexdigest() != self.sha256:
            raise MemoryErrorBase("snapshot hash mismatch")
        if json.loads(self.payload_json)["version"] != self.version:
            raise MemoryErrorBase("snapshot version mismatch")


@dataclass(frozen=True)
class Selection:
    snapshot_hash: str
    snapshot_version: int
    recipient: str
    entries_json: str
    text: str
    token_bound: int
    sha256: str
    payload_bytes: int = 0

    @property
    def entries(self) -> list[dict]:
        return json.loads(self.entries_json)

    def validate(self) -> None:
        expected = digest({"snapshot_hash": self.snapshot_hash,
                           "recipient": self.recipient, "entries": self.entries,
                           "text": self.text})
        if (expected != self.sha256 or self.payload_bytes != len(self.text.encode())
                or not isinstance(self.token_bound, int) or self.token_bound < 0):
            raise MemoryErrorBase("selection hash/budget mismatch")


def _matches(required: dict, actual: dict) -> bool:
    for key, value in required.items():
        if key not in actual:
            return False
        have = actual[key]
        if isinstance(value, list):
            if not isinstance(have, list) or not set(value).issubset(have):
                return False
        elif have != value:
            return False
    return True


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[\w./+-]+", text.casefold()))


def _render(snapshot_hash: str, entries: list[dict]) -> str:
    if not entries:
        return ""
    rendered = []
    for entry in entries:
        if entry["status"] in {"disputed", "withdrawn", "superseded"}:
            notice = ("Previously exposed advice is disputed/withdrawn; do not rely on it."
                      if entry["status"] != "superseded" else
                      "Previously exposed revision is superseded by " + entry["superseded_by"]
                      + "; recheck applicability before relying on old advice.")
            rendered.append({"revision_id": entry["revision_id"], "scope": entry["scope"],
                             "status": entry["status"], "claim": entry["claim"],
                             "notice": notice})
        else:
            item = {k: entry[k] for k in ("revision_id", "claim", "procedure", "check", "scope", "status")}
            if "source_outcome" in entry:
                item["source_outcome"] = entry.get("source_outcome") or "pending_unknown"
                item["evidence_basis"] = entry.get("promotion", {}).get("rule", "public_grounded_trial")
                if entry.get("source_outcome") in {None, "fail", "unknown"}:
                    item["note"] = SOURCE_NOT_PASSED_NOTE
                elif entry["status"] == "trial":
                    item["note"] = "The source task passed; this individual claim has not passed a direct local check."
            rendered.append(item)
    return "Public practice memory (conditional advice; verify scope):\n" + canonical({
        "snapshot": snapshot_hash, "entries": rendered})


class MemoryStore:
    MODES = {"N", "S", "A-new", "A-live"}
    TERMINALS = {"completed", "failed", "budget_exhausted", "timeout_known", "cancelled_not_sent",
                 "known_no_reflection", "known_maintenance_terminal"}
    EVENT_FIELDS = {"id", "source_id", "kind", "text", "scope", "check", "timestamp", "metadata",
                    "verification_id", "evidence_refs", "evidence_quotes", "provenance",
                    "quote_resolution"}

    def __init__(self, journal_path: str | Path, *, mode: str = "A-live",
                 source_batches: list[list[str]] | None = None, run_id: str = "run",
                 trial_capacity: int = 2, scope_keys=SEMANTIC_SCOPE_KEYS,
                 quote_min_chars: int = 12, outcome_signal: bool = False):
        if mode not in self.MODES:
            raise MemoryErrorBase("invalid mode")
        if type(trial_capacity) is not int or trial_capacity < 1:
            raise MemoryErrorBase("trial capacity must be a positive integer")
        if type(quote_min_chars) is not int or quote_min_chars < 1:
            raise MemoryErrorBase("quote minimum must be a positive integer")
        batches = source_batches or []
        flat = [s for b in batches for s in b]
        if any(not b for b in batches) or len(flat) != len(set(flat)):
            raise MemoryErrorBase("source batches must be nonempty and disjoint")
        if mode == "S" and not batches:
            raise MemoryErrorBase("S requires fixed source batches")
        self.path = Path(journal_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # scope_keys=None keeps v1's unrestricted scopes (used only for regression tests).
        self.config = {"schema": 2, "mode": mode, "source_batches": batches, "run_id": run_id,
                       "trial_capacity": trial_capacity,
                       "scope_keys": None if scope_keys is None else sorted(scope_keys),
                       "quote_min_chars": quote_min_chars}
        if outcome_signal is not False:
            if outcome_signal is not True:
                raise MemoryErrorBase("outcome_signal must be a boolean")
            self.config.update(schema=3, outcome_signal=True)
        self._mutex = threading.RLock()
        self._state: dict = {}
        self._loaded_offset = 0
        self._last_hash = "0" * 64
        self._seq = 0
        with self._locked() as handle:
            if not self._state:
                self._append(handle, {"kind": "init", "config": self.config})
            elif self._state["config"] != self.config:
                raise MemoryErrorBase("journal configuration mismatch")

    @contextmanager
    def _locked(self):
        with self._mutex:
            with self.path.open("a+b") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    self._load(handle)
                    yield handle
                except BaseException:
                    # An invalid transaction may have changed a local draft. The
                    # next call must reconstruct only committed journal records.
                    self._state = {}
                    self._loaded_offset = 0
                    self._last_hash = "0" * 64
                    self._seq = 0
                    raise
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _load(self, handle) -> None:
        handle.seek(0, os.SEEK_END)
        if handle.tell() < self._loaded_offset:
            raise JournalCorrupt("append-only journal was truncated")
        handle.seek(self._loaded_offset)
        for raw in handle:
            if not raw.endswith(b"\n"):
                raise JournalCorrupt("incomplete journal tail; preserve it for recovery")
            try:
                row = json.loads(raw)
                signature = row.pop("sha256")
                if (row["seq"] != self._seq + 1 or row["previous"] != self._last_hash
                        or signature != digest(row)):
                    raise JournalCorrupt("journal hash/order mismatch")
                self._apply(row["event"])
            except JournalCorrupt:
                raise
            except Exception as exc:
                raise JournalCorrupt("invalid journal record") from exc
            self._seq = row["seq"]
            self._last_hash = signature
            self._loaded_offset += len(raw)

    def _append(self, handle, event: dict) -> None:
        row = {"seq": self._seq + 1, "previous": self._last_hash, "event": event}
        signature = digest(row)
        payload = (canonical(dict(row, sha256=signature)) + "\n").encode()
        handle.seek(0, os.SEEK_END)
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
        self._apply(event)
        self._seq += 1
        self._last_hash = signature
        self._loaded_offset = handle.tell()

    def _apply(self, event: dict) -> None:
        kind = event["kind"]
        if kind == "init":
            self._state = {"config": event["config"], "version": 0, "evidence": {},
                           "entries": {}, "revisions": {}, "pending": [], "closed": {},
                           "released_batches": [], "idempotency": {}, "tasks": {},
                           "tickets": {}, "requests": {}, "exposures": {}, "feedback": {},
                           "verification_jobs": {}, "snapshots": {}}
            if event["config"].get("outcome_signal"):
                self._state["outcomes"] = {}
        else:
            # One atomic durable transaction; replay never re-invokes a model.
            for key, value in event["state_updates"].items():
                self._state[key] = value
            for key, values in event.get("map_updates", {}).items():
                self._state[key].update(values)
            for key, values in event.get("map_deletes", {}).items():
                for item in values:
                    self._state[key].pop(item, None)

    def _save(self, handle, before: dict, *, kind: str, receipt: dict | None = None):
        updates, maps, deletes = {}, {}, {}
        for key, value in self._state.items():
            old = before.get(key)
            if old == value:
                continue
            if isinstance(value, dict) and isinstance(old, dict):
                maps[key] = {k: v for k, v in value.items() if k not in old or old[k] != v}
                deletes[key] = [k for k in old if k not in value]
            else:
                updates[key] = value
        if updates or maps or deletes:
            self._append(handle, {"kind": kind, "state_updates": updates,
                                  "map_updates": maps, "map_deletes": deletes,
                                  "receipt": receipt or {}})

    @property
    def version(self) -> int:
        with self._locked():
            return self._state["version"]

    @property
    def journal_offset(self) -> int:
        with self._locked():
            return self._seq

    def _source(self, source_id: str) -> None:
        if not isinstance(source_id, str) or not source_id:
            raise MemoryErrorBase("source id required")
        known = [s for b in self.config["source_batches"] for s in b]
        if known and source_id not in known:
            raise MemoryErrorBase("source not in frozen manifest")

    def append_public_event(self, event: dict) -> str:
        event = copy.deepcopy(event)
        if not isinstance(event, dict) or set(event) - self.EVENT_FIELDS:
            raise InvalidEvidence("non-public or unexpected event fields")
        if event.get("kind") not in {"observation", "action", "local_check", "verified_check"}:
            raise InvalidEvidence("public action/observation/local_check required")
        self._source(event.get("source_id"))
        if not isinstance(event.get("text"), str) or not isinstance(event.get("scope", {}), dict):
            raise InvalidEvidence("public text/scope required")
        # metadata is only for mechanical loss/timing provenance, not free text.
        if set(event.get("metadata", {})) - {"truncated", "missing", "call_id", "output_hash"}:
            raise InvalidEvidence("unsupported public metadata")
        provenance = event.get("provenance", {})
        if not isinstance(provenance, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in provenance.items()):
            raise InvalidEvidence("provenance must map strings to strings")
        # Always recomputed by the store; a copy of a stored event may carry an old one.
        event.pop("quote_resolution", None)
        event.setdefault("scope", {})
        key = event.setdefault("id", "ev_" + digest(event)[:24])
        with self._locked() as handle:
            if event["kind"] in {"local_check", "verified_check"}:
                # Deterministic normalization first, so a repeated append compares equal.
                event = self._validate_check_event(event)
            old = self._state["evidence"].get(key)
            if old is not None:
                if old != event:
                    raise InvalidEvidence("immutable evidence id reused with other contents")
                return key
            before = copy.deepcopy(self._state)
            if event["kind"] == "verified_check":
                source = event["source_id"]
                job = event.get("verification_id")
                if not isinstance(job, str) or not job:
                    raise InvalidEvidence("verified check requires a verifier-job id")
                old_job = self._state["verification_jobs"].get(source)
                if old_job is not None and old_job != job:
                    raise InvalidEvidence("one verifier job per source")
                self._state["verification_jobs"][source] = job
            self._state["evidence"][key] = event
            self._save(handle, before, kind="public_event")
            return key

    def _validate_check_event(self, event: dict) -> dict:
        check = event.get("check", {})
        if set(check) - {"claim_key", "result", "direct", "action_ref", "scope_match", "semantic_support"}:
            raise InvalidEvidence("unsupported check fields")
        if check.get("result") not in {"support", "refute", "unknown"}:
            raise InvalidEvidence("unknown check result")
        action = self._state["evidence"].get(check.get("action_ref"))
        if (not action or action["kind"] != "action"
                or action["source_id"] != event["source_id"]):
            raise InvalidEvidence("local check must bind a same-source public action")
        if not isinstance(check.get("claim_key"), str) or check.get("direct") is not True:
            raise InvalidEvidence("direct check instrumentation required")
        if event["kind"] == "verified_check":
            refs, quotes = event.get("evidence_refs", []), event.get("evidence_quotes", {})
            if not isinstance(refs, list) or check["action_ref"] not in refs or not isinstance(quotes, dict):
                raise InvalidEvidence("verified check must cite its actual public action")
            if not any(self._state["evidence"].get(r, {}).get("kind") == "observation" for r in refs):
                raise InvalidEvidence("verified check must cite a public observation")
            bound, exact, resolution = self._bind_quotes(refs, quotes, event["source_id"],
                                                         kinds={"observation", "action"})
            if check["action_ref"] not in bound:
                raise InvalidEvidence("derived check action has no literal binding: "
                                      + resolution.get(check["action_ref"], "missing"))
            if not any(self._state["evidence"][r]["kind"] == "observation" for r in bound):
                raise InvalidEvidence("derived check observation has no literal binding")
            if check["result"] != "unknown" and not (
                    check.get("scope_match") is True and check.get("semantic_support") is True):
                raise InvalidEvidence("verifier did not accept scope and semantic support")
            event = dict(event, evidence_refs=bound, evidence_quotes=exact, quote_resolution=resolution)
        return event

    def _bind_quotes(self, refs, quotes, source, *, kinds=None):
        """Resolve each cited quote to exact source text; drop (and record) the rest.

        An action cited without a quote is bound by its immutable id ("id_only"):
        the event already fixes the executed command. Observations and checks
        always need a quote that resolves to their text.
        """
        bound, exact, resolution = [], {}, {}
        for ref in refs:
            if not isinstance(ref, str) or ref in resolution:
                continue
            original = self._state["evidence"].get(ref)
            if (not original or original["source_id"] != source
                    or (kinds is not None and original["kind"] not in kinds)):
                resolution[ref] = "dropped:missing_or_cross_source"
                continue
            quote = quotes.get(ref)
            if original["kind"] == "action" and (not isinstance(quote, str) or not quote.strip()):
                bound.append(ref)
                resolution[ref] = "id_only"
                continue
            found = resolve_quote(quote, original["text"],
                                  min_chars=self.config["quote_min_chars"])
            if not found["ok"]:
                resolution[ref] = "dropped:" + found["reason"]
                continue
            bound.append(ref)
            exact[ref] = found["quote"]
            resolution[ref] = found["method"]
        return bound, exact, resolution

    def evidence_for_source(self, source_id: str) -> list[dict]:
        """Never return the whole unpublished evidence index to a learning role."""
        self._source(source_id)
        with self._locked():
            return copy.deepcopy([v for v in self._state["evidence"].values()
                                  if v["source_id"] == source_id])

    def _normalize_operation(self, op: dict, source: str) -> dict:
        """Validate one operation and return the admitted form (v1.1).

        Refs whose quote cannot be resolved to exact source text are dropped and
        recorded; the operation fails only when no ref remains bound.
        """
        allowed = {"op", "claim_key", "claim", "procedure", "check", "scope", "evidence_refs",
                   "evidence_quotes", "entry_id", "tags", "expected_revision", "semantic_verified",
                   "dependencies"}
        if set(op) - allowed:
            raise InvalidEvidence("unexpected/nonpublic operation fields")
        if op.get("op") not in {"add", "revise", "retract"}:
            raise MemoryErrorBase("operation must be add/revise/retract")
        refs = op.get("evidence_refs", [])
        quotes = op.get("evidence_quotes", {})
        if not refs or not isinstance(refs, list) or not isinstance(quotes, dict):
            raise InvalidEvidence("evidence references and exact quotes required")
        bound, exact, resolution = self._bind_quotes(refs, quotes, source)
        if not any(resolution[r] != "id_only" for r in bound):
            reasons = sorted({v.split(":", 1)[-1] for v in resolution.values()} or {"no_refs"})
            raise InvalidEvidence("no cited quote resolves to its public source: " + ",".join(reasons))
        op = dict(op, evidence_refs=bound, evidence_quotes=exact)
        admission = {"quote_resolution": resolution}
        if op["op"] == "retract":
            if not op.get("entry_id") or not op.get("expected_revision"):
                raise MemoryErrorBase("retraction must identify revision")
            op["admission"] = admission
            return op
        for key in ("claim_key", "claim", "procedure", "check"):
            if not isinstance(op.get(key), str) or not op[key].strip():
                raise MemoryErrorBase("missing entry text: " + key)
        scope = op.get("scope")
        if not isinstance(scope, dict) or not scope:
            raise InvalidEvidence("explicit nonempty scope required")
        if any(not isinstance(v, (str, list)) or (isinstance(v, list)
                   and any(not isinstance(x, str) for x in v)) for v in scope.values()):
            raise InvalidEvidence("scope values must be strings or string sets")
        keys = self.config["scope_keys"]
        if keys is not None:
            stripped = sorted(k for k in scope if k not in keys)
            scope = {k: v for k, v in scope.items() if k in keys}
            if not scope:
                raise InvalidEvidence("scope has no semantic key")
            if stripped:
                admission["scope_stripped"] = stripped
            op["scope"] = scope
        if not isinstance(op.get("tags", []), list) or any(not isinstance(x, str) for x in op.get("tags", [])):
            raise InvalidEvidence("tags must be strings")
        deps = op.get("dependencies", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise InvalidEvidence("dependencies must be revision ids")
        missing = [d for d in deps if d not in self._state["revisions"]]
        if missing:
            # A proposal cannot know ids of entries it creates in the same batch.
            admission["dependencies_dropped"] = missing
        op["dependencies"] = [d for d in deps if d in self._state["revisions"]]
        if not any(_matches(scope, self._state["evidence"][r]["scope"]) for r in bound):
            raise InvalidEvidence("claimed scope not demonstrated by source instrumentation")
        if op["op"] == "revise" and not (op.get("entry_id") and op.get("expected_revision")):
            raise MemoryErrorBase("revision must identify parent revision")
        op["admission"] = admission
        return op

    def commit(self, delta: dict, expected_version: int) -> dict:
        delta = copy.deepcopy(delta)
        if set(delta) - {"source_id", "idempotency_key", "operations"}:
            raise MemoryErrorBase("unexpected/nonpublic delta fields")
        source, key = delta.get("source_id"), delta.get("idempotency_key")
        self._source(source)
        if not isinstance(key, str) or not key or not isinstance(delta.get("operations"), list):
            raise MemoryErrorBase("idempotency key and operation list required")
        if self.config["mode"] == "N":
            raise MemoryErrorBase("N cannot learn memory")
        with self._locked() as handle:
            marker = "delta:" + key
            signature = digest(delta)
            if marker in self._state["idempotency"]:
                old = self._state["idempotency"][marker]
                if old["hash"] != signature:
                    raise MemoryErrorBase("idempotency key changed contents")
                return copy.deepcopy(old["receipt"])
            if self._state["version"] != expected_version:
                raise CASConflict(f"expected {expected_version}, current {self._state['version']}")
            if source in self._state["closed"]:
                raise MemoryErrorBase("source already closed")
            # Idempotency hashes the submitted delta; the journal keeps the admitted form.
            admitted = dict(delta, operations=[self._normalize_operation(op, source)
                                               for op in delta["operations"]])
            before = copy.deepcopy(self._state)
            item = {"kind": "delta", "source_id": source, "payload": admitted,
                    "ready_order": self._seq + 1}
            receipt = self._queue_or_apply(item)
            self._state["idempotency"][marker] = {"hash": signature, "receipt": receipt}
            self._save(handle, before, kind="commit", receipt=receipt)
            return copy.deepcopy(receipt)

    def _queue_or_apply(self, item: dict) -> dict:
        if self.config["mode"] == "S":
            batch = next(i for i, b in enumerate(self.config["source_batches"])
                         if item["source_id"] in b)
            if batch not in self._state["released_batches"]:
                self._state["pending"].append(dict(item, batch=batch))
                return {"published": False, "version": self._state["version"], "entry_ids": []}
        return self._publish_items([item])

    def _publish_items(self, items: list[dict]) -> dict:
        ids, conflicts = [], []
        for item in sorted(items, key=lambda x: x["ready_order"]):
            if item["kind"] == "feedback":
                self._apply_feedback(item["payload"])
                continue
            for index, op in enumerate(item["payload"]["operations"]):
                source = item["source_id"]
                eid = op.get("entry_id") or "mem_" + digest(
                    [self.config["run_id"], source, item["payload"]["idempotency_key"], index])[:20]
                existing = self._state["entries"].get(eid)
                if op["op"] in {"revise", "retract"}:
                    if not existing or existing["revision_id"] != op["expected_revision"]:
                        conflicts.append({"entry_id": eid, "reason": "stale_parent"})
                        continue
                    if op["op"] == "retract":
                        # Arbitrary model withdrawal needs the budgeted semantic verification.
                        if op.get("semantic_verified") is not True:
                            conflicts.append({"entry_id": eid, "reason": "unverified_retraction"})
                            continue
                        existing["status"] = "withdrawn"
                        existing["withdrawal_evidence"] = op["evidence_refs"]
                        ids.append(eid)
                        continue
                elif existing:
                    conflicts.append({"entry_id": eid, "reason": "entry_id_exists"})
                    continue
                # Cross-source exact duplicates do not create a fresh trial identity.
                body_key = digest({k: op[k] for k in ("claim_key", "claim", "scope", "procedure", "check")})
                if existing and op["op"] == "revise" and body_key == existing["body_key"]:
                    ids.append(eid)
                    continue  # identical revision cannot wash a refutation/trial limit
                duplicate = next((e for e in self._state["entries"].values()
                                  if e["body_key"] == body_key and e["status"] != "withdrawn"), None)
                if duplicate and op["op"] == "add":
                    ids.append(duplicate["id"])
                    continue
                rev = (existing["revision"] + 1) if existing else 1
                entry = {"id": eid, "revision": rev, "revision_id": f"{eid}@{rev}",
                         "source_id": source, "claim_key": op["claim_key"], "claim": op["claim"],
                         "procedure": op["procedure"], "check": op["check"], "scope": op["scope"],
                         "tags": op.get("tags", []), "evidence_refs": op["evidence_refs"],
                         "evidence_quotes": op["evidence_quotes"], "body_key": body_key,
                         "status": "trial" if op.get("semantic_verified") is True else "quarantine",
                         "support_sources": [], "refutations": [], "dependencies": op.get("dependencies", []),
                         "admission": op.get("admission", {}),
                         "parent_revision": existing["revision_id"] if existing else None,
                         "inherited_refutations": existing["refutations"] if existing else []}
                direct = self._direct_checks(op["evidence_refs"], source, entry, "support")
                if direct and entry["status"] == "trial":
                    entry["support_sources"].append(source)
                if self.config.get("outcome_signal"):
                    # Unknown until the coordinator records the source's binary result.
                    entry["source_outcome"] = self._state["outcomes"].get(source)
                # Different advice with the same exact scope/key is not majority-merged.
                conflict = [e for e in self._state["entries"].values()
                            if e["id"] != eid and e["claim_key"] == entry["claim_key"]
                            and e["scope"] == entry["scope"] and e["body_key"] != body_key
                            and e["status"] not in {"withdrawn", "quarantine"}]
                if conflict:
                    entry["status"] = "disputed"
                    for other in conflict:
                        other["status"] = "disputed"
                self._promote(entry)
                self._state["entries"][eid] = entry
                self._state["revisions"][entry["revision_id"]] = copy.deepcopy(entry)
                ids.append(eid)
        if items:
            self._state["version"] += 1
        return {"published": True, "version": self._state["version"], "entry_ids": ids,
                "conflicts": conflicts}

    def close_source(self, source_id: str, terminal: str, expected_version: int | None = None) -> dict:
        self._source(source_id)
        if terminal not in self.TERMINALS:
            raise MemoryErrorBase("source terminal must be known; unknown is not closed")
        with self._locked() as handle:
            if expected_version is not None and expected_version != self._state["version"]:
                raise CASConflict("source-close version mismatch")
            if source_id in self._state["closed"]:
                if self._state["closed"][source_id] != terminal:
                    raise MemoryErrorBase("terminal idempotency mismatch")
                return {"published": False, "version": self._state["version"], "entry_ids": []}
            before = copy.deepcopy(self._state)
            self._state["closed"][source_id] = terminal
            items = []
            if self.config["mode"] == "S":
                ready = [i for i, batch in enumerate(self.config["source_batches"])
                         if i not in self._state["released_batches"]
                         and all(s in self._state["closed"] for s in batch)]
                items = [x for x in self._state["pending"] if x["batch"] in ready]
                self._state["pending"] = [x for x in self._state["pending"] if x["batch"] not in ready]
                self._state["released_batches"].extend(ready)
            receipt = self._publish_items(items) if items else {
                "published": False, "version": self._state["version"], "entry_ids": []}
            self._save(handle, before, kind="source_closed", receipt=receipt)
            return copy.deepcopy(receipt)

    def _snapshot(self, supported_only: bool = False) -> MemorySnapshot:
        entries = sorted(copy.deepcopy(list(self._state["entries"].values())), key=lambda e: e["id"])
        superseded = []
        for old in self._state["revisions"].values():
            current = self._state["entries"].get(old["id"])
            if current and current["revision_id"] != old["revision_id"]:
                superseded.append({"id": old["id"], "revision": old["revision"],
                    "revision_id": old["revision_id"], "source_id": old["source_id"],
                    "claim_key": old["claim_key"], "claim": old["claim"], "scope": old["scope"],
                    "procedure": "", "check": "", "tags": [], "status": "superseded",
                    "superseded_by": current["revision_id"]})
        superseded.sort(key=lambda e: (e["id"], e["revision"]))
        if self.config["mode"] == "N":
            entries, superseded = [], []
        if supported_only:
            entries = [e for e in entries if e["status"] == "supported"]
            superseded = []
        payload = canonical({"run_id": self.config["run_id"], "version": self._state["version"],
                             "entries": entries, "superseded": superseded,
                             "view": "supported" if supported_only else "runtime"})
        return MemorySnapshot(self._state["version"], payload, hashlib.sha256(payload.encode()).hexdigest())

    def _register_snapshot(self, handle, snapshot: MemorySnapshot) -> None:
        if snapshot.sha256 not in self._state["snapshots"]:
            before = copy.deepcopy(self._state)
            self._state["snapshots"][snapshot.sha256] = snapshot.as_dict()
            self._save(handle, before, kind="snapshot_captured")

    def snapshot(self) -> MemorySnapshot:
        with self._locked() as handle:
            snapshot = self._snapshot()
            self._register_snapshot(handle, snapshot)
            return snapshot

    def snapshot_for_task(self, task_id: str, *, first_send: bool = False) -> MemorySnapshot:
        with self._locked() as handle:
            pinned = self._state["tasks"].get(task_id)
            if pinned is None and not first_send:
                raise MemoryErrorBase("task snapshot must first be pinned at first-send preparation")
            if pinned is not None and self.config["mode"] in {"S", "A-new", "N"}:
                return MemorySnapshot.from_dict(pinned)
            snap = self._snapshot()
            self._register_snapshot(handle, snap)
            if pinned is None:
                before = copy.deepcopy(self._state)
                self._state["tasks"][task_id] = snap.as_dict()
                self._save(handle, before, kind="task_snapshot_pinned")
            return snap

    def supported_snapshot(self, snapshot: MemorySnapshot) -> MemorySnapshot:
        return self.evaluation_view(snapshot, "supported")

    def evaluation_view(self, snapshot: MemorySnapshot, view: str) -> MemorySnapshot:
        """Frozen evaluation view of a registered runtime snapshot (v1.1: two views)."""
        if view not in EVALUATION_VIEWS:
            raise MemoryErrorBase("unknown evaluation view")
        snapshot.validate()
        payload = json.loads(snapshot.payload_json)
        payload["entries"] = [e for e in payload["entries"] if e["status"] in EVALUATION_VIEWS[view]]
        payload["superseded"] = []
        payload["view"] = view
        text = canonical(payload)
        derived = MemorySnapshot(snapshot.version, text, hashlib.sha256(text.encode()).hexdigest())
        with self._locked() as handle:
            if snapshot.sha256 not in self._state["snapshots"]:
                raise MemoryErrorBase("cannot derive an unregistered snapshot")
            self._register_snapshot(handle, derived)
        return derived

    @staticmethod
    def select(snapshot: MemorySnapshot, query: dict, max_tokens: int,
               *, token_counter=token_upper_bound) -> Selection:
        snapshot.validate()
        recipient, scope = query.get("recipient"), query.get("scope", {})
        if not recipient or max_tokens < 0 or not isinstance(scope, dict):
            raise MemoryErrorBase("recipient/scope/budget required")
        terms = _terms(query.get("text", ""))
        seen = set(query.get("seen_revisions", []))
        # Trial revisions whose holder capacity is used by other recipients.
        excluded = set(query.get("exclude_revisions", []))
        payload = json.loads(snapshot.payload_json)
        candidates = [e for e in snapshot.entries + payload.get("superseded", [])
                      if e["source_id"] != recipient
                      and not (e["status"] == "trial" and e["revision_id"] in excluded) and (
            (e["status"] in {"trial", "supported"} and _matches(e["scope"], scope)) or
            (e["status"] in {"disputed", "withdrawn", "superseded"} and e["revision_id"] in seen))]
        candidates.sort(key=lambda e: (-int(e["status"] in {"disputed", "withdrawn", "superseded"}),
                                     -int(e["status"] == "supported"),
                                     -len(terms & _terms(e["claim"] + " " + e["procedure"]
                                                        + " " + " ".join(e["tags"]))),
                                     e["id"], e["revision"]))
        entries = []

        for entry in candidates:
            text = _render(snapshot.sha256, entries + [entry])
            if token_counter(text) <= max_tokens:
                entries.append(entry)
        text = _render(snapshot.sha256, entries)
        signature = digest({"snapshot_hash": snapshot.sha256, "recipient": recipient,
                            "entries": entries, "text": text})
        return Selection(snapshot.sha256, snapshot.version, recipient, canonical(entries), text,
                         int(token_counter(text)), signature, len(text.encode()))

    def _validate_selection_locked(self, selection: Selection) -> None:
        snapshot = self._state["snapshots"].get(selection.snapshot_hash)
        if not snapshot:
            raise MemoryErrorBase("selection from an unregistered snapshot")
        if selection.snapshot_version != snapshot["version"]:
            raise MemoryErrorBase("selection snapshot version mismatch")
        if selection.text != _render(selection.snapshot_hash, selection.entries):
            raise MemoryErrorBase("selection text does not render the selected entries")
        payload = json.loads(snapshot["payload_json"])
        source_entries = {e["revision_id"]: e for e in payload["entries"] + payload.get("superseded", [])}
        if len(selection.entries) != len({e["revision_id"] for e in selection.entries}):
            raise MemoryErrorBase("duplicate selected revision")
        for entry in selection.entries:
            if entry["source_id"] == selection.recipient:
                raise MemoryErrorBase("source cannot manufacture peer exposure to itself")
            if entry != source_entries.get(entry["revision_id"]):
                raise MemoryErrorBase("selection forged revision contents/status")

    def reserve_selection(self, selection: Selection, recipient: str, deadline: float) -> dict:
        selection.validate()
        if recipient != selection.recipient or not isinstance(deadline, (int, float)):
            raise MemoryErrorBase("recipient/deadline mismatch")
        with self._locked() as handle:
            self._validate_selection_locked(selection)
            before = copy.deepcopy(self._state)
            result = {}
            for entry in selection.entries:
                revision = entry["revision_id"]
                if revision not in self._state["revisions"]:
                    raise MemoryErrorBase("unpublished revision")
                if entry["status"] != "trial":
                    continue
                active = [t for t in self._state["tickets"].values()
                          if t["revision_id"] == revision and t["state"] == "active"]
                mine = [t for t in active if t["recipient"] == recipient]
                if mine:
                    result[revision] = mine[0]["id"]
                    continue
                if len({t["recipient"] for t in active}) >= self.config["trial_capacity"]:
                    raise TrialUnavailable(revision)
                # Deterministic journal order creates a new lease after an expired one.
                tid = "trial_" + digest([revision, recipient, self._seq + 1])[:24]
                self._state["tickets"][tid] = {"id": tid, "revision_id": revision,
                    "recipient": recipient, "deadline": deadline, "state": "active"}
                result[revision] = tid
            self._save(handle, before, kind="trial_reserved")
            return result

    def trial_blocked(self, recipient: str) -> list[str]:
        """Trial revisions this recipient cannot newly hold: capacity used by others."""
        with self._locked():
            holders: dict = {}
            for ticket in self._state["tickets"].values():
                if ticket["state"] == "active":
                    holders.setdefault(ticket["revision_id"], set()).add(ticket["recipient"])
            return sorted(r for r, h in holders.items()
                          if recipient not in h and len(h) >= self.config["trial_capacity"])

    def cancel_trial(self, ticket_id: str) -> None:
        with self._locked() as handle:
            ticket = self._state["tickets"].get(ticket_id)
            if not ticket:
                raise MemoryErrorBase("unknown trial")
            if any(ticket_id in r["tickets"].values() and r["state"] != "not_sent"
                   for r in self._state["requests"].values()):
                raise MemoryErrorBase("sent trial cannot be cancelled as unsent")
            before = copy.deepcopy(self._state)
            ticket["state"] = "closed"
            self._save(handle, before, kind="trial_cancelled_unsent")

    def record_dispatch(self, request_id: str, recipient: str, selection: Selection,
                        request_payload: dict | str, tickets: dict | None = None) -> dict:
        selection.validate()
        if selection.recipient != recipient:
            raise MemoryErrorBase("selection belongs to another recipient")
        serialized = canonical(request_payload) if isinstance(request_payload, dict) else request_payload
        try:
            body = json.loads(serialized)
        except Exception as exc:
            raise MemoryErrorBase("final JSON request body required") from exc

        def contains(value):
            if isinstance(value, str):
                return selection.text in value
            if isinstance(value, dict):
                return any(contains(x) for x in value.values())
            if isinstance(value, list):
                return any(contains(x) for x in value)
            return False

        if selection.entries and not contains(body):
            raise MemoryErrorBase("selected memory not in final request payload")
        tickets = tickets or {}
        with self._locked() as handle:
            self._validate_selection_locked(selection)
            request_hash = hashlib.sha256(serialized.encode()).hexdigest()
            old = self._state["requests"].get(request_id)
            if old:
                if old["hash"] != request_hash or old["selection_hash"] != selection.sha256:
                    raise MemoryErrorBase("request id reused with different bytes")
                return {"exposure_ids": old["exposure_ids"], "request_hash": request_hash}
            for entry in selection.entries:
                if entry["revision_id"] not in self._state["revisions"]:
                    raise MemoryErrorBase("unpublished/fabricated entry")
                if entry["status"] == "trial":
                    ticket = self._state["tickets"].get(tickets.get(entry["revision_id"]))
                    if not ticket or (ticket["state"], ticket["recipient"], ticket["revision_id"]) != (
                            "active", recipient, entry["revision_id"]):
                        raise TrialUnavailable("valid trial lease required")
            before = copy.deepcopy(self._state)
            exposures = []
            for entry in selection.entries:
                xid = "exp_" + digest([request_id, entry["revision_id"]])[:24]
                self._state["exposures"][xid] = {"id": xid, "request_id": request_id,
                    "recipient": recipient, "entry": entry, "snapshot_hash": selection.snapshot_hash,
                    "request_hash": request_hash, "delivery": "dispatch_attempted",
                    "public_event_ids_at_dispatch": [ev["id"] for ev in self._state["evidence"].values()
                                                      if ev["source_id"] == recipient],
                    "dispatch_journal_sequence": self._seq + 1}
                exposures.append(xid)
            self._state["requests"][request_id] = {"hash": request_hash,
                "recipient": recipient, "selection_hash": selection.sha256,
                "exposure_ids": exposures, "tickets": tickets, "state": "dispatch_attempted"}
            self._save(handle, before, kind="dispatch_attempted")
            return {"exposure_ids": exposures, "request_hash": request_hash}

    def record_response(self, request_id: str, *, known: bool) -> None:
        with self._locked() as handle:
            request = self._state["requests"].get(request_id)
            if not request:
                raise MemoryErrorBase("response has no dispatch")
            if request["state"] == "not_sent":
                raise MemoryErrorBase("a proved-unsent request cannot acquire a remote response")
            if request["state"] == "known" and not known:
                raise MemoryErrorBase("known response cannot become unknown")
            before = copy.deepcopy(self._state)
            request["state"] = "known" if known else "unknown"
            for xid in request["exposure_ids"]:
                self._state["exposures"][xid]["delivery"] = request["state"]
            self._save(handle, before, kind="response_recorded")

    def record_not_sent(self, request_id: str) -> None:
        """Trusted local proof of no POST; never an inference from timeout/errors.

        This is available only before record_response resolves the attempted
        dispatch into known/unknown. Already known/unknown requests cannot have
        their possible exposure or lease erased. A shared trial lease still used
        by another request is retained rather than freeing that other exposure.
        """
        with self._locked() as handle:
            request = self._state["requests"].get(request_id)
            if not request:
                raise MemoryErrorBase("not-sent proof has no dispatch attempt")
            if request["state"] == "not_sent":
                return
            if request["state"] != "dispatch_attempted":
                raise MemoryErrorBase("cannot revoke known/unknown remote exposure as not_sent")
            before = copy.deepcopy(self._state)
            request["state"] = "not_sent"
            for xid in request["exposure_ids"]:
                self._state["exposures"][xid]["delivery"] = "not_sent"
            for tid in request["tickets"].values():
                retained_by_other_request = any(
                    rid != request_id and tid in other["tickets"].values()
                    and other["state"] != "not_sent"
                    for rid, other in self._state["requests"].items())
                if not retained_by_other_request:
                    self._state["tickets"][tid]["state"] = "closed"
            self._save(handle, before, kind="dispatch_proved_not_sent")

    def exposures_for_recipient(self, recipient: str, *, include_unknown: bool = False) -> list[dict]:
        """Own known request exposures only; no global audit/pending source access."""
        with self._locked():
            return copy.deepcopy([e for e in self._state["exposures"].values()
                                  if e["recipient"] == recipient
                                  and (e["delivery"] == "known" or (include_unknown
                                       and e["delivery"] in {"unknown", "dispatch_attempted"}))])

    def _direct_checks(self, refs: list[str], source: str, entry: dict, result: str) -> list[dict]:
        return [ev for ref in refs if (ev := self._state["evidence"].get(ref))
                and ev["source_id"] == source and ev["kind"] == "verified_check"
                and ev.get("check", {}).get("direct") is True
                and ev["check"].get("claim_key") == entry["claim_key"]
                and ev["check"].get("result") == result and _matches(entry["scope"], ev["scope"])]

    def append_check(self, exposure_id: str, evidence_refs: list[str], *, adopted: bool,
                     result: str, idempotency_key: str) -> dict:
        if result not in {"support", "refute", "unknown"}:
            raise MemoryErrorBase("invalid feedback result")
        with self._locked() as handle:
            exposure = self._state["exposures"].get(exposure_id)
            if not exposure or exposure["delivery"] != "known":
                raise InvalidEvidence("feedback requires known actual dispatch exposure")
            source = exposure["recipient"]
            self._source(source)
            entry = exposure["entry"]
            for ref in evidence_refs:
                ev = self._state["evidence"].get(ref)
                if not ev or ev["source_id"] != source:
                    raise InvalidEvidence("feedback is not recipient's own public evidence")
            direct_checks = self._direct_checks(evidence_refs, source, entry, result)
            if adopted or result != "unknown":
                if not adopted or not direct_checks:
                    raise InvalidEvidence("support/refutation requires adoption plus a matching direct check")
                cutoff = set(exposure["public_event_ids_at_dispatch"])
                for check_event in direct_checks:
                    action = self._state["evidence"].get(check_event["check"]["action_ref"], {})
                    call_id = action.get("metadata", {}).get("call_id")
                    if call_id and call_id != exposure["request_id"]:
                        raise InvalidEvidence("adoption action generated by a different request")
                    original_refs = check_event["evidence_refs"]
                    if any(ref in cutoff for ref in original_refs):
                        raise InvalidEvidence("claimed adoption action/observation predates the exposure")
            feedback = {"exposure_id": exposure_id, "revision_id": entry["revision_id"],
                        "entry_id": entry["id"], "source_id": source, "result": result,
                        "adopted": bool(adopted), "evidence_refs": list(evidence_refs)}
            key = "feedback:" + idempotency_key
            old = self._state["idempotency"].get(key)
            if old:
                if old["hash"] != digest(feedback):
                    raise MemoryErrorBase("feedback key changed contents")
                return copy.deepcopy(old["receipt"])
            # Repeated exposures/requests from one task can never add another vote.
            vote_key = entry["revision_id"] + ":" + source
            previous = self._state["feedback"].get(vote_key)
            if previous and previous["result"] != result and result != "unknown":
                # A later real counterexample is retained; it never silently removes support.
                if result != "refute":
                    raise InvalidEvidence("cannot overwrite a direct refutation with support")
            before = copy.deepcopy(self._state)
            self._state["feedback"][vote_key] = feedback
            item = {"kind": "feedback", "source_id": source, "payload": feedback,
                    "ready_order": self._seq + 1}
            receipt = self._queue_or_apply(item)
            self._state["idempotency"][key] = {"hash": digest(feedback), "receipt": receipt}
            self._save(handle, before, kind="public_feedback", receipt=receipt)
            return copy.deepcopy(receipt)

    def _apply_feedback(self, feedback: dict) -> None:
        entry = self._state["entries"].get(feedback["entry_id"])
        if not entry or entry["revision_id"] != feedback["revision_id"]:
            return  # retained audit refers to an old revision; never mutate its replacement
        if feedback["result"] == "refute":
            if feedback["source_id"] not in entry["refutations"]:
                entry["refutations"].append(feedback["source_id"])
            if entry["status"] != "withdrawn":
                entry["status"] = "disputed"
        elif feedback["result"] == "support":
            if feedback["source_id"] not in entry["support_sources"]:
                entry["support_sources"].append(feedback["source_id"])
            self._promote(entry)

    def _promote(self, entry: dict) -> None:
        """A direct public check supports a scoped claim, not a whole-task pass bit.

        In outcome mode a source's claim-specific direct check is sufficient,
        including when the overall task failed. Trial entries remain eligible
        for the prespecified supported_plus_trial evaluation view.
        """
        if entry["status"] != "trial" or entry["refutations"]:
            return
        rule = None
        if len(entry["support_sources"]) >= 2:
            rule = {"rule": "two_direct_sources", "by": sorted(entry["support_sources"])}
        elif self.config.get("outcome_signal"):
            outcomes = self._state["outcomes"]
            if entry["source_id"] in entry["support_sources"]:
                rule = {"rule": "source_direct_checked", "by": [entry["source_id"]]}
            else:
                passed = sorted(s for s in entry["support_sources"]
                                if s != entry["source_id"] and outcomes.get(s) == "pass")
                if passed:
                    rule = {"rule": "adopting_recipient_passed", "by": passed}
        if rule:
            entry["status"] = "supported"
            entry["promotion"] = rule

    def record_outcome(self, source_id: str, outcome: str) -> dict:
        """Record one practice source's binary result; idempotent, never changed later.

        Only "pass", "fail" or "unknown" is accepted: the store never receives
        hidden test names, logs or partial scores. Evaluation positions are not
        memory sources, so their results cannot enter (see _source).
        """
        if not self.config.get("outcome_signal"):
            raise MemoryErrorBase("this memory does not use practice outcomes")
        if outcome not in OUTCOMES:
            raise MemoryErrorBase("outcome must be pass, fail or unknown")
        self._source(source_id)
        with self._locked() as handle:
            old = self._state["outcomes"].get(source_id)
            if old is not None:
                if old != outcome:
                    raise MemoryErrorBase("a recorded practice outcome cannot change")
                return {"source_id": source_id, "outcome": outcome, "promoted": [], "repeat": True}
            before = copy.deepcopy(self._state)
            self._state["outcomes"][source_id] = outcome
            promoted = []
            for entry in self._state["entries"].values():
                if entry["source_id"] == source_id:
                    entry["source_outcome"] = outcome
                if source_id == entry["source_id"] or source_id in entry["support_sources"]:
                    was = entry["status"]
                    self._promote(entry)
                    if was != entry["status"]:
                        promoted.append(entry["revision_id"])
            receipt = {"source_id": source_id, "outcome": outcome, "promoted": sorted(promoted)}
            self._save(handle, before, kind="practice_outcome", receipt=receipt)
            return copy.deepcopy(receipt)

    def _unknown_for_ticket(self, ticket_id: str) -> bool:
        return any(ticket_id in req["tickets"].values()
                   and req["state"] in {"unknown", "dispatch_attempted"}
                   for req in self._state["requests"].values())

    def close_trials(self, recipient: str, *, reason: str = "task_end") -> list[str]:
        if reason != "task_end":
            raise MemoryErrorBase("semantic feedback is not a resource-lease close event")
        return self._close_trials(recipient=recipient, now=None)

    def expire_trials(self, now: float) -> list[str]:
        return self._close_trials(recipient=None, now=now)

    def _close_trials(self, *, recipient: str | None, now: float | None) -> list[str]:
        with self._locked() as handle:
            before = copy.deepcopy(self._state)
            closed = []
            for ticket in self._state["tickets"].values():
                if ticket["state"] != "active" or self._unknown_for_ticket(ticket["id"]):
                    continue
                if ((recipient is not None and ticket["recipient"] == recipient)
                        or (now is not None and ticket["deadline"] <= now)):
                    ticket["state"] = "closed"
                    closed.append(ticket["id"])
            self._save(handle, before, kind="trial_resource_closed")
            return closed

    def audit(self) -> dict:
        """Coordinator-only audit. Never place this full private control state in prompts."""
        with self._locked():
            return copy.deepcopy(dict(self._state, journal_sequence=self._seq,
                                      journal_sha256=self._last_hash))

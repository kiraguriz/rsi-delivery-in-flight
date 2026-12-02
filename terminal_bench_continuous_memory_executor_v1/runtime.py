"""Learning/runtime boundary: no imports or reads of native evaluation results."""
import asyncio
import copy
import json
import time
from pathlib import Path

from .common import Journal, digest, save
from .memory import MemoryStore, MemorySnapshot, TrialUnavailable, MemoryErrorBase
from .transport import TransportStopped

CURRENT = None


class TaskStop(RuntimeError):
    # Explicitly known, local task termination; never a remote-unknown retry.
    local_stop = True


def json_object(text):
    text = text.strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError("Expected one JSON object")
    return obj


def bounded_history(messages, estimator, cap=15360):
    """Same policy for every arm. Raw chat/evidence is never overwritten."""
    messages = copy.deepcopy(messages)
    dropped = 0
    while estimator.count(messages) > cap and len(messages) > 2:
        # First user contains original task. Remove old full assistant/user
        # pairs but retain the latest observation and original instruction.
        if len(messages) > 3:
            del messages[1:3]
            dropped += 2
        else:
            del messages[1]
            dropped += 1
    if estimator.count(messages) > cap:
        raise TaskStop("base_context_exceeds_deployment")
    return messages, dropped


class Context:
    def __init__(self, output, manifest, transport, *, synthetic=False):
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.manifest = manifest
        self.transport = transport
        self.synthetic = synthetic
        self.events = Journal(self.output / "events.jsonl")
        self.positions = {p["position_id"]: p for p in manifest["task_manifest"]["positions"]}
        self.tasks = manifest["task_manifest"]["tasks"]
        self.image_ids = {i["task"]: i["id"] for i in manifest.get("images", {}).get("images", [])}
        self.agents, self.actor_counts, self.actor_stop = {}, {}, {}
        self.last_context, self.last_assistant, self.public = {}, {}, {}
        self.exposures, self.deadlines = {}, {}
        self.memories, self.frozen_evaluation = {}, {}
        self.maintenance, self.source_terminal = {}, {}
        self.learning_started, self.snapshots = {}, {}
        self.fatal = None
        self.started = time.monotonic()
        self.deadline = transport.budget.deadline
        self.source_ids = {}
        for run in manifest["task_manifest"]["runs"]:
            rid = run["run_id"]
            ids = run["practice_position_ids"]
            self.source_ids[rid] = ids
            self.memories[rid] = MemoryStore(
                self.output / "memory" / f"{rid}.jsonl", mode=run["arm"],
                source_batches=[ids[i:i+3] for i in range(0, len(ids), 3)], run_id=rid)
            self.source_terminal[rid] = set()

    def fail(self, reason, exc=None):
        self.fatal = self.fatal or reason
        self.transport.budget.poisoned = self.transport.budget.poisoned or reason
        self.events.event("global_stop", reason=reason,
                          error_type=type(exc).__name__ if exc else None)

    def scope(self, key):
        task = self.tasks[self.positions[key]["task_id"]]
        return {"benchmark": "terminal-bench-2", "platform": "linux", "architecture": "amd64",
                "image_id": self.image_ids.get(self.positions[key]["task_id"], "synthetic-or-unavailable"),
                "families": task.get("opportunity_families", []),
                "category": task.get("category", "")}

    def public_event(self, key, kind, text):
        sequence = len(self.public.setdefault(key, [])) + 1
        event = {"id": f"{key}:public:{sequence}", "source_id": key,
                 "kind": "observation" if kind == "instruction" else kind,
                 "text": text, "scope": self.scope(key)}
        if kind == "instruction":
            event["metadata"] = {"call_id": "original_instruction"}
        self.public[key].append(copy.deepcopy(event))
        Journal(self.output / "public" / f"{key}.jsonl").event("public_event", event=event)
        if self.positions[key]["phase"] == "practice":
            self.memories[self.positions[key]["run_id"]].append_public_event(event)
        return event["id"]

    def _empty_snapshot(self):
        payload = {"version": 0, "entries": []}
        # MemorySnapshot uses exact payload-byte hashing.
        from .memory import canonical
        import hashlib
        raw = canonical(payload)
        return MemorySnapshot(0, raw, hashlib.sha256(raw.encode()).hexdigest())

    async def actor_call(self, key, history, prompt):
        if self.fatal or self.transport.budget.poisoned:
            raise TaskStop("global_transport_stop")
        count = self.actor_counts.get(key, 0)
        if count >= 32:
            raise TaskStop("actor_call_cap")
        if time.monotonic() + 620 > self.deadlines.get(key, self.deadline):
            raise TaskStop("actor_deadline_admission_reserve")
        position = self.positions[key]
        practice = position["phase"] == "practice"
        memory = self.memories.get(position["run_id"]) if practice else None
        base, dropped = bounded_history(list(history) + [{"role": "user", "content": prompt}],
                                        self.transport.estimator)
        request_key = f"{key}:actor:{count+1}"
        state = {"tickets": {}, "attempted": False, "request_id": None,
                 "selection": None, "messages": None}
        self.actor_counts[key] = count + 1

        def prepare():
            # Transport invokes this only after shared API permit/admission.
            if self.fatal or self.transport.budget.poisoned:
                raise TaskStop("global_stop_before_dispatch")
            if time.monotonic() + 620 > self.deadlines.get(key, self.deadline):
                raise TaskStop("actor_deadline_after_queue")
            snap = (memory.snapshot_for_task(key, first_send=True) if practice else
                    self.frozen_evaluation.get(key, self._empty_snapshot()))
            query = {"recipient": key, "scope": self.scope(key), "text": prompt,
                     "seen_revisions": [e["entry"]["revision_id"] for e in
                                        memory.exposures_for_recipient(key)] if practice else []}
            counter = lambda s: len(self.transport.estimator.tokenizer.encode(
                s, add_special_tokens=False).ids)
            allowance = self.manifest.get("memory_payload_tokens_max", 2048)
            while True:
                selection = MemoryStore.select(snap, query, allowance, token_counter=counter)
                messages = copy.deepcopy(base)
                if selection.text:
                    messages[-1]["content"] += "\n\n" + selection.text
                if self.transport.estimator.count(messages) <= 15360:
                    break
                allowance = max(0, allowance // 2)
            if practice and selection.entries:
                try:
                    state["tickets"] = memory.reserve_selection(selection, key, time.time()+1800)
                except TrialUnavailable:
                    self.events.event("memory_not_selected", position=key, reason="trial_lease_busy")
                    selection = MemoryStore.select(snap, query, 0)
                    messages = copy.deepcopy(base)
            state.update(selection=selection, messages=messages)
            self.last_context[key] = copy.deepcopy(messages)
            self.events.event("request_prepared", position=key, request_key=request_key,
                base_dropped_messages=dropped, visible_snapshot=snap.sha256,
                selection_hash=selection.sha256, selected=[e["revision_id"] for e in selection.entries],
                memory_tokens=counter(selection.text), input_upper=self.transport.estimator.count(messages))
            return messages

        def attempted(reqkey, payload_hash, rid, body=None):
            state.update(attempted=True, request_id=rid)
            if body is None:
                raise RuntimeError("Exact dispatched request body is required")
            if digest(body) != payload_hash:
                raise RuntimeError("Dispatch payload hash mismatch")
            if practice:
                r = memory.record_dispatch(rid, key, state["selection"], body, state["tickets"])
                self.exposures.setdefault(key, []).extend(r["exposure_ids"])
            else:
                self.events.event("evaluation_exposure_attempt", position=key, request_id=rid,
                                  payload_hash=payload_hash, selection_hash=state["selection"].sha256)

        def result(reqkey, receipt):
            known = receipt.get("outcome") in {"known_stop", "known_length"}
            if practice and state["request_id"]:
                if receipt.get("outcome") == "not_sent":
                    memory.record_not_sent(state["request_id"])
                else:
                    memory.record_response(state["request_id"], known=known)
            self.events.event("actor_delivery", position=key, request_key=reqkey,
                              request_id=state["request_id"], known=known)

        try:
            receipt = await self.transport.complete(
                base, role="actor" if practice else "evaluation",
                request_key=request_key, deadline=self.deadlines.get(key, self.deadline),
                seed=position["seed"] + count, prepare=prepare,
                on_attempt=attempted, on_result=result)
            message = receipt["response"]["choices"][0]["message"]
            self.last_assistant[key] = copy.deepcopy(message)
            return receipt
        except asyncio.CancelledError:
            if state["attempted"]:
                self.fail("actor_cancelled_after_dispatch")
            raise
        except TransportStopped as exc:
            if self.transport.budget.poisoned or exc.outcome_unknown:
                self.fail("transport_stopped", exc)
            raise TaskStop(str(exc)) from exc
        finally:
            if memory and not state["attempted"]:
                for ticket in state["tickets"].values():
                    memory.cancel_trial(ticket)

    def capture(self, run_id, node):
        memory = self.memories[run_id]
        runtime_view = memory.snapshot()
        supported = memory.supported_snapshot(runtime_view)
        item = {"run_id": run_id, "node": node, "monotonic": time.monotonic(),
                "learning_wall_seconds": time.monotonic()-self.learning_started[run_id],
                "runtime_memory": runtime_view.as_dict(),
                "supported_memory": supported.as_dict(),
                "status_counts": {s: sum(e["status"] == s for e in runtime_view.entries)
                                  for s in {"trial", "supported", "disputed", "quarantine", "withdrawn"}},
                "ledger": self.transport.snapshot(),
                "source_terminal_ids": sorted(self.source_terminal[run_id]),
                "memory_journal_offset": memory.journal_offset}
        save(self.output / "snapshots" / f"{run_id}_{node}.json", item)
        self.snapshots[(run_id, node)] = item
        self.events.event("snapshot", run_id=run_id, node=node,
                          runtime_hash=runtime_view.sha256, supported_hash=supported.sha256,
                          learning_wall_seconds=item["learning_wall_seconds"])

    def actor_ended(self, key):
        pos = self.positions[key]
        if pos["phase"] != "practice":
            return
        rid = pos["run_id"]
        memory = self.memories[rid]
        memory.close_trials(key, reason="task_end")
        if self.fatal or self.transport.budget.poisoned:
            self.events.event("source_unknown", position=key, stop=self.actor_stop.get(key))
            return
        own = copy.deepcopy(self.last_context.get(key, []))
        if key in self.last_assistant:
            own.append(copy.deepcopy(self.last_assistant[key]))
        public = copy.deepcopy(self.public.get(key, []))
        save(self.output/"source_contexts"/f"{key}.json",
             {"own_context": own, "public": public, "source": key,
              "stop": self.actor_stop.get(key)})
        self.events.event("source_known", position=key, run_id=rid,
                          stop=self.actor_stop.get(key))
        self.source_terminal[rid].add(key)
        if len(self.source_terminal[rid]) == 6:
            self.capture(rid, "mid")
        if len(self.source_terminal[rid]) == 12:
            self.capture(rid, "sources_terminal")
        if pos["arm"] != "N" and key in self.last_context:
            # Deep copy before native grading begins. Environment worker does not await maintenance.
            self.maintenance[key] = asyncio.create_task(self.learn(key, own, public))
        else:
            memory.close_source(key, "known_no_reflection")

    async def learn(self, key, own, public):
        """One own-context reflection and one batch semantic verifier per source."""
        from .prompts import REFLECTION, VERIFICATION
        memory = self.memories[self.positions[key]["run_id"]]
        try:
            if self.fatal or self.transport.budget.poisoned:
                return
            visible = memory.snapshot()
            exposure_list = memory.exposures_for_recipient(key)
            # Repeated delivery is not additional evidence. Keep one exact
            # known exposure per revision for this source's verifier.
            by_revision = {}
            for exposure in exposure_list:
                by_revision[exposure["entry"]["revision_id"]] = exposure
            exposures = list(by_revision.values())
            counter = lambda s: len(self.transport.estimator.tokenizer.encode(
                s, add_special_tokens=False).ids)
            relevant = MemoryStore.select(visible, {
                "recipient": key, "scope": self.scope(key),
                "text": "\n".join(e["text"] for e in public[-8:])}, 2048,
                token_counter=counter)
            # Restore public evidence absent from rolling actor context, newest
            # first, with exact ids. Do not mislabel an omitted event as read.
            evidence = []
            last = {"role": "user", "content": ""}
            template = {"scope": self.scope(key), "visible_memory": relevant.entries,
                        "visible_snapshot_hash": visible.sha256,
                        "known_exposures": exposures, "public_evidence": evidence}
            # The actual retained actor context is the prefix; budget its replay.
            prefix, _ = bounded_history(own + [{"role": "user", "content": REFLECTION}],
                                        self.transport.estimator, cap=8500)
            prefix = prefix[:-1]
            for event in reversed(public):
                candidate = [event] + evidence
                template["public_evidence"] = candidate
                last["content"] = REFLECTION + "\n" + json.dumps(template, ensure_ascii=False)
                if self.transport.estimator.count(prefix+[last]) <= 15360:
                    evidence = candidate
            template["public_evidence"] = evidence
            last["content"] = REFLECTION + "\n" + json.dumps(template, ensure_ascii=False)
            messages, removed = bounded_history(prefix+[last], self.transport.estimator)
            self.events.event("reflection_context", source=key, evidence_ids=[e["id"] for e in evidence],
                evidence_omitted=[e["id"] for e in public if e not in evidence],
                removed_messages=removed, visible_hash=visible.sha256)
            response = await self.once_generation(messages, role="reflection",
                request_key=key+":reflection", seed=self.positions[key]["seed"])
            if response["outcome"] != "known_stop":
                self.events.event("reflection_rejected", source=key, reason="known_length")
                return
            proposal = json_object(response["response"]["choices"][0]["message"]["content"])
            if set(proposal) - {"operations", "checks"}:
                raise ValueError("Unexpected reflection fields")
            operations, checks = proposal.get("operations", []), proposal.get("checks", [])
            if not isinstance(operations, list) or not isinstance(checks, list):
                raise ValueError("Reflection lists required")
            # Empty is a valid result and consumes no extra verifier request.
            if not operations and not checks:
                self.events.event("reflection_empty", source=key)
                return
            vinput = {"proposal": proposal, "scope": self.scope(key),
                      "public_evidence": evidence, "visible_memory": relevant.entries,
                      "known_exposures": exposures}
            vmessages = [{"role": "user", "content": VERIFICATION+"\n"+json.dumps(vinput, ensure_ascii=False)}]
            if self.transport.estimator.count(vmessages) > 15360:
                self.events.event("verification_rejected", source=key, reason="input_cap")
                return
            vresponse = await self.once_generation(vmessages, role="verification",
                request_key=key+":verification", seed=self.positions[key]["seed"])
            if vresponse["outcome"] != "known_stop":
                self.events.event("verification_rejected", source=key, reason="known_length")
                return
            verdict = json_object(vresponse["response"]["choices"][0]["message"]["content"])
            valid_ops, valid_checks = verdict.get("accepted_operations", []), verdict.get("accepted_checks", [])
            if (any(type(i) is not int or not 0 <= i < len(operations) for i in valid_ops)
                    or any(type(i) is not int or not 0 <= i < len(checks) for i in valid_checks)):
                raise ValueError("Verifier indices invalid")
            derived = {}
            for i in valid_checks:
                c = checks[i]
                check_id = f"{key}:verified_check:{i}"
                event = {"id": check_id, "source_id": key, "kind": "verified_check",
                    "text": f"Budgeted semantic verification accepted {c['result']} for {c['claim_key']}",
                    "scope": self.scope(key), "verification_id": key+":verification",
                    "evidence_refs": c["evidence_refs"], "evidence_quotes": c["evidence_quotes"],
                    "check": {"claim_key": c["claim_key"], "result": c["result"],
                              "direct": True, "action_ref": c["action_ref"],
                              "scope_match": True, "semantic_support": True}}
                try:
                    memory.append_public_event(event)
                    derived.setdefault(c["claim_key"], []).append(event)
                    if c.get("exposure_id"):
                        memory.append_check(c["exposure_id"], [check_id],
                            adopted=c.get("adopted") is True, result=c["result"],
                            idempotency_key=check_id)
                except MemoryErrorBase as exc:
                    self.events.event("check_rejected", source=key, index=i, reason=str(exc))
            for i in valid_ops:
                op = copy.deepcopy(operations[i])
                op["semantic_verified"] = True
                for e in derived.get(op.get("claim_key"), []):
                    op["evidence_refs"] = list(op["evidence_refs"]) + [e["id"]]
                    op["evidence_quotes"] = dict(op["evidence_quotes"], **{e["id"]: e["text"]})
                try:
                    receipt = memory.commit({"source_id": key,
                        "idempotency_key": f"{key}:patch:{i}", "operations": [op]},
                        expected_version=memory.version)
                    self.events.event("patch_committed", source=key, index=i, receipt=receipt)
                except MemoryErrorBase as exc:
                    self.events.event("patch_rejected", source=key, index=i, reason=str(exc))
        except TransportStopped as exc:
            self.fail("maintenance_transport_stopped", exc)
        except (ValueError, KeyError, TypeError, TaskStop) as exc:
            self.events.event("maintenance_rejected", source=key, error=type(exc).__name__, detail=str(exc))
        finally:
            if not self.transport.budget.poisoned:
                memory.close_source(key, "known_maintenance_terminal")
            self.events.event("maintenance_end", source=key, stopped=bool(self.fatal))

    async def once_generation(self, messages, *, role, request_key, seed):
        """A used maintenance claim requires explicit original-input recovery."""
        if self.fatal or self.transport.budget.poisoned:
            raise TransportStopped("Global stop before maintenance dispatch")
        record = self.transport.budget.records.get(request_key)
        if record is not None:
            raise TransportStopped("Maintenance claim already used; original-input recovery required",
                                   outcome_unknown=record["phase"] not in {"known", "known_length"})
        def prepare():
            if self.fatal or self.transport.budget.poisoned:
                raise TransportStopped("Global stop while maintenance queued")
            return messages
        return await self.transport.complete(messages, role=role, request_key=request_key,
                                             seed=seed, prepare=prepare)

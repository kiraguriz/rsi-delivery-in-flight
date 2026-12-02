"""Learning/runtime boundary: no imports or reads of native evaluation results.

v1.1: semantic scope plus separate provenance, per-entry trial skipping, two
frozen evaluation views, tolerant reflection parsing. It imports no live
transport; TransportStopped comes from errors.py.

v2 (manifest "outcome_signal": true): the coordinator passes each practice
source's binary result to record_outcome after the native verifier finishes.
The source's reflection waits for it (at most outcome_wait_seconds) and sees only
"passed", "did_not_pass" or "unknown"; the memory store applies the promotion
rules. Requests carry their stream (run id) and an admission input bound for
the multi-lane transport. Without the flag the runtime behaves as v1.1.
"""
import asyncio
import copy
import json
import time
from pathlib import Path

from .common import Journal, digest, save
from .memory import (MemoryStore, MemorySnapshot, TrialUnavailable, MemoryErrorBase,
                     EVALUATION_VIEWS, SEMANTIC_SCOPE_KEYS)
from .errors import TransportStopped

# v1 manifests name the evaluation memory "supported_only_frozen".
VIEW_ALIASES = {"supported_only_frozen": "supported",
                "supported_plus_trial_frozen": "supported_plus_trial"}

CURRENT = None
# The only outcome text a reflection or verifier ever sees.
OUTCOME_WORDS = {"pass": "passed", "fail": "did_not_pass", "unknown": "unknown"}


class TaskStop(RuntimeError):
    # Explicitly known, local task termination; never a remote-unknown retry.
    local_stop = True


def json_object(text):
    text = (text or "").strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        # v1.1: accept exactly one object surrounded by stray prose; an empty or
        # unparseable reply still fails as before.
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise
        obj = json.loads(text[start:end + 1])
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
        self.generating_request = {}
        self.memories, self.frozen_evaluation = {}, {}
        self.maintenance, self.source_terminal = {}, {}
        self.learning_started, self.snapshots = {}, {}
        self.outcome_signal = manifest.get("outcome_signal", False) is True
        self.outcome_wait = manifest.get("outcome_wait_seconds", 300)
        self.outcomes, self.outcome_futures = {}, {}
        snapshots = manifest["task_manifest"].get("snapshots", {})
        self.mid_after = 6 if "mid" in snapshots else None
        self.fatal = None
        self.stop_event = asyncio.Event()
        self.started = time.monotonic()
        self.deadline = transport.budget.deadline
        self.source_ids = {}
        for run in manifest["task_manifest"]["runs"]:
            rid = run["run_id"]
            ids = run["practice_position_ids"]
            self.source_ids[rid] = ids
            batches = run.get("source_batches")
            if not (isinstance(batches, list) and all(isinstance(b, list) for b in batches)):
                # v1 manifests describe batches by task; their positions come in threes.
                batches = [ids[i:i+3] for i in range(0, len(ids), 3)]
            self.memories[rid] = MemoryStore(
                self.output / "memory" / f"{rid}.jsonl", mode=run["arm"],
                source_batches=batches, run_id=rid,
                trial_capacity=manifest.get("trial_capacity", 2),
                scope_keys=manifest.get("scope_keys", SEMANTIC_SCOPE_KEYS),
                outcome_signal=self.outcome_signal)
            self.source_terminal[rid] = set()

    def fail(self, reason, exc=None):
        self.fatal = self.fatal or reason
        self.stop_event.set()
        self.transport.budget.poisoned = self.transport.budget.poisoned or reason
        self.events.event("global_stop", reason=reason,
                          error_type=type(exc).__name__ if exc else None)

    def scope(self, key):
        """Semantic applicability keys only; image id and category moved to provenance."""
        task = self.tasks[self.positions[key]["task_id"]]
        return {"benchmark": "terminal-bench-2", "platform": "linux", "architecture": "amd64",
                "families": task.get("opportunity_families", [])}

    def provenance(self, key):
        task = self.tasks[self.positions[key]["task_id"]]
        return {"image_id": self.image_ids.get(self.positions[key]["task_id"], "synthetic-or-unavailable"),
                "category": task.get("category", "")}

    def public_event(self, key, kind, text):
        sequence = len(self.public.setdefault(key, [])) + 1
        event = {"id": f"{key}:public:{sequence}", "source_id": key,
                 "kind": "observation" if kind == "instruction" else kind,
                 "text": text, "scope": self.scope(key), "provenance": self.provenance(key)}
        if kind != "instruction" and key in self.generating_request:
            event["metadata"] = {"call_id": self.generating_request[key]}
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
        generic = self.manifest["task_manifest"].get("generic")
        if generic and not practice:
            prompt += "\n\nShared general reminder:\n" + generic
        base, dropped = bounded_history(list(history) + [{"role": "user", "content": prompt}],
                                        self.transport.estimator)
        # Admission reserves the base prompt plus the largest memory block it may carry.
        input_upper = min(15360, self.transport.estimator.count(base)
                          + self.manifest.get("memory_payload_tokens_max", 2048) + 16)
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
            blocked = set(memory.trial_blocked(key)) if practice else set()
            query = {"recipient": key, "scope": self.scope(key), "text": prompt,
                     "seen_revisions": [e["entry"]["revision_id"] for e in
                                        memory.exposures_for_recipient(key)] if practice else [],
                     "exclude_revisions": sorted(blocked)}
            counter = lambda s: len(self.transport.estimator.tokenizer.encode(
                s, add_special_tokens=False).ids)

            def choose():
                allowance = self.manifest.get("memory_payload_tokens_max", 2048)
                while True:
                    chosen = MemoryStore.select(snap, query, allowance, token_counter=counter)
                    msgs = copy.deepcopy(base)
                    if chosen.text:
                        msgs[-1]["content"] += "\n\n" + chosen.text
                    if self.transport.estimator.count(msgs) <= input_upper:
                        return chosen, msgs
                    allowance = max(0, allowance // 2)

            selection, messages = choose()
            raced = []
            while practice and selection.entries:
                try:
                    state["tickets"] = memory.reserve_selection(selection, key, time.time()+1800)
                    break
                except TrialUnavailable as exc:
                    # v1 dropped the whole memory block here; v1.1 skips only the busy entry.
                    revision = str(exc.args[0]) if exc.args else ""
                    if revision in blocked or revision not in {
                            e["revision_id"] for e in selection.entries}:
                        raise
                    blocked.add(revision)
                    raced.append(revision)
                    query["exclude_revisions"] = sorted(blocked)
                    selection, messages = choose()
            if blocked:
                self.events.event("memory_trial_capacity_skip", position=key,
                                  revisions=sorted(blocked), raced=raced)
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
                self.events.event("practice_exposure_attempt", position=key, request_id=rid,
                                  selected=[e["revision_id"] for e in state["selection"].entries],
                                  payload_hash=payload_hash)
            else:
                self.events.event("evaluation_exposure_attempt", position=key, request_id=rid,
                                  payload_hash=payload_hash, selection_hash=state["selection"].sha256,
                                  selected=[e["revision_id"] for e in state["selection"].entries],
                                  entries=state["selection"].entries)

        def result(reqkey, receipt):
            known = receipt.get("outcome") in {"known_stop", "known_length"}
            if practice and state["request_id"]:
                if receipt.get("outcome") in {"not_sent", "rejected_429"}:
                    # A gateway 429 rejects the request before the model reads it.
                    memory.record_not_sent(state["request_id"])
                else:
                    memory.record_response(state["request_id"], known=known)
            self.events.event("actor_delivery", position=key, request_key=reqkey,
                              request_id=state["request_id"], known=known, outcome=receipt.get("outcome"))

        try:
            receipt = await self.transport.complete(
                base, role="actor" if practice else "evaluation",
                request_key=request_key, deadline=self.deadlines.get(key, self.deadline),
                seed=position["seed"] + count, prepare=prepare,
                on_attempt=attempted, on_result=result,
                stream=position["run_id"], input_upper=input_upper)
            message = receipt["response"]["choices"][0]["message"]
            self.last_assistant[key] = copy.deepcopy(message)
            self.generating_request[key] = receipt["request_id"]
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
        views = {name: memory.evaluation_view(runtime_view, name) for name in sorted(EVALUATION_VIEWS)}
        supported = views["supported"]
        revisions = {name: [e["revision_id"] for e in view.entries] for name, view in views.items()}
        # Identical or empty views are flagged so a prespecified plan can share runs.
        identity = {name: "empty" for name, ids in revisions.items() if not ids}
        if revisions["supported_plus_trial"] == revisions["supported"] and revisions["supported"]:
            identity["supported_plus_trial"] = "same_as:supported"
        item = {"run_id": run_id, "node": node, "monotonic": time.monotonic(),
                "learning_wall_seconds": time.monotonic()-self.learning_started[run_id],
                "runtime_memory": runtime_view.as_dict(),
                "supported_memory": supported.as_dict(),
                "evaluation_views": {name: {"snapshot": view.as_dict(), "revision_ids": revisions[name]}
                                     for name, view in views.items()},
                "view_identity": identity,
                "status_counts": {s: sum(e["status"] == s for e in runtime_view.entries)
                                  for s in {"trial", "supported", "disputed", "quarantine", "withdrawn"}},
                "ledger": self.transport.snapshot(),
                "source_terminal_ids": sorted(self.source_terminal[run_id]),
                "memory_journal_offset": memory.journal_offset}
        save(self.output / "snapshots" / f"{run_id}_{node}.json", item)
        self.snapshots[(run_id, node)] = item
        self.events.event("snapshot", run_id=run_id, node=node,
                          runtime_hash=runtime_view.sha256, supported_hash=supported.sha256,
                          view_hashes={n: v.sha256 for n, v in views.items()},
                          view_counts={n: len(r) for n, r in revisions.items()},
                          view_identity=identity,
                          learning_wall_seconds=item["learning_wall_seconds"])

    def freeze_evaluation(self, key):
        """Bind an evaluation position to its prespecified frozen view (v1.1)."""
        position = self.positions[key]
        if position["phase"] != "evaluation":
            raise ValueError("only evaluation positions read frozen views")
        view = position.get("memory_view") or VIEW_ALIASES.get(position.get("memory"))
        if view not in EVALUATION_VIEWS:
            raise ValueError("evaluation position has no prespecified view")
        item = self.snapshots[(position["run_id"], position["snapshot"])]
        self.frozen_evaluation[key] = MemorySnapshot.from_dict(item["evaluation_views"][view]["snapshot"])
        return view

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
        if self.mid_after and len(self.source_terminal[rid]) == self.mid_after:
            self.capture(rid, "mid")
        if len(self.source_terminal[rid]) == len(self.source_ids[rid]):
            self.capture(rid, "sources_terminal")
        if pos["arm"] != "N" and key in self.last_context:
            # Deep copy before native grading begins. Environment worker does not await maintenance.
            if self.outcome_signal:
                self.outcome_futures.setdefault(key, asyncio.get_running_loop().create_future())
            self.maintenance[key] = asyncio.create_task(self.learn(key, own, public))
        else:
            memory.close_source(key, "known_no_reflection")

    def record_outcome(self, key, reward):
        """Binary practice result from the native verifier (1 pass, 0 fail, else unknown).

        Called by the coordinator after verification; only practice positions of
        learning arms reach memory. Nothing but this one value is passed on.
        """
        pos = self.positions[key]
        if pos["phase"] != "practice":
            raise ValueError("only practice results may reach memory")
        outcome = ("pass" if reward == 1 and type(reward) in (int, float) else
                   "fail" if reward == 0 and type(reward) in (int, float) else "unknown")
        self.outcomes[key] = outcome
        self.events.event("practice_outcome", position=key, outcome=outcome)
        future = self.outcome_futures.setdefault(key, asyncio.get_running_loop().create_future())
        if not future.done():
            future.set_result(outcome)
        if self.outcome_signal and pos["arm"] != "N":
            self.memories[pos["run_id"]].record_outcome(key, outcome)
        return outcome

    async def _await_outcome(self, key):
        future = self.outcome_futures.get(key)
        if future is None:
            return None
        try:
            outcome = await asyncio.wait_for(asyncio.shield(future), timeout=self.outcome_wait)
        except asyncio.TimeoutError:
            self.events.event("outcome_wait_timeout", source=key, seconds=self.outcome_wait)
            return "unknown"
        return outcome

    async def learn(self, key, own, public):
        """One own-context reflection and one batch semantic verifier per source."""
        from .prompts import REFLECTION, VERIFICATION, REFLECTION_V2, VERIFICATION_V2
        if self.outcome_signal:
            REFLECTION, VERIFICATION = REFLECTION_V2, VERIFICATION_V2
        memory = self.memories[self.positions[key]["run_id"]]
        try:
            if self.fatal or self.transport.budget.poisoned:
                return
            outcome = await self._await_outcome(key) if self.outcome_signal else None
            if self.fatal or self.transport.budget.poisoned:
                return
            visible = memory.snapshot()
            exposure_list = memory.exposures_for_recipient(key)
            from .contracts import exposure_view, evidence_groups, admit_items, verdict_indices
            exposures = exposure_list
            exposure_dispatches, exposure_entries = exposure_view(exposures)
            counter = lambda s: len(self.transport.estimator.tokenizer.encode(
                s, add_special_tokens=False).ids)
            relevant = MemoryStore.select(visible, {
                "recipient": key, "scope": self.scope(key),
                "text": "\n".join(e["text"] for e in public[-8:])}, 2048,
                token_counter=counter)
            # Restore public evidence absent from rolling actor context, newest
            # first, with exact ids. Do not mislabel an omitted event as read.
            # Provenance (image id, category) is audit metadata, not prompt evidence.
            public = [{k: v for k, v in e.items() if k != "provenance"} for e in public]
            evidence = []
            last = {"role": "user", "content": ""}
            template = {"scope": self.scope(key), "visible_memory": relevant.entries,
                        "visible_snapshot_hash": visible.sha256,
                        "known_exposures": exposure_dispatches, "exposure_entries": exposure_entries, "public_evidence": evidence}
            if self.outcome_signal:
                template = {"outcome": OUTCOME_WORDS[outcome or "unknown"], **template}
            # The actual retained actor context is the prefix; budget its replay.
            prefix, _ = bounded_history(own + [{"role": "user", "content": REFLECTION}],
                                        self.transport.estimator, cap=8500)
            prefix = prefix[:-1]
            for group in evidence_groups(public):
                candidate = group + evidence
                template["public_evidence"] = candidate
                last["content"] = REFLECTION + "\n" + json.dumps(template, ensure_ascii=False)
                if self.transport.estimator.count(prefix+[last]) <= 15360:
                    evidence = candidate
            template["public_evidence"] = evidence
            last["content"] = REFLECTION + "\n" + json.dumps(template, ensure_ascii=False)
            messages, removed = bounded_history(prefix+[last], self.transport.estimator)
            self.events.event("reflection_context", source=key, evidence_ids=[e["id"] for e in evidence],
                evidence_omitted=[e["id"] for e in public if e not in evidence],
                removed_messages=removed, visible_hash=visible.sha256, outcome=outcome)
            response = await self.once_generation(messages, role="reflection",
                request_key=key+":reflection", seed=self.positions[key]["seed"])
            if response["outcome"] != "known_stop":
                self.events.event("reflection_rejected", source=key, reason="known_length")
                return
            try:
                proposal = json_object(response["response"]["choices"][0]["message"]["content"])
            except (ValueError, TypeError) as exc:
                self.events.event("reflection_rejected", source=key, reason="parse_invalid", detail=str(exc))
                return
            extra = sorted(set(proposal) - {"operations", "checks"})
            if extra:
                self.events.event("reflection_fields_ignored", source=key, fields=extra)
                proposal = {k:v for k,v in proposal.items() if k in {"operations", "checks"}}
            try:
                proposal, original_indices, structural_rejections = admit_items(proposal, self.scope(key), evidence, exposures, relevant.entries)
                self.events.event("schema_admission", source=key, original_indices=original_indices, rejections=structural_rejections)
            except ValueError as exc:
                self.events.event("reflection_rejected", source=key, reason="schema_or_binding", detail=str(exc))
                return
            operations, checks = proposal["operations"], proposal["checks"]
            # Empty is a valid result and consumes no extra verifier request.
            if not operations and not checks:
                self.events.event("reflection_rejected" if structural_rejections else "reflection_empty", source=key,
                                  reason="all_items_schema_or_binding_rejected" if structural_rejections else "legal_empty")
                return
            vinput = {"proposal": proposal, "scope": self.scope(key),
                      "public_evidence": evidence, "visible_memory": relevant.entries,
                      "known_exposures": exposure_dispatches, "exposure_entries": exposure_entries}
            if self.outcome_signal:
                vinput = {"source_outcome": OUTCOME_WORDS[outcome or "unknown"], **vinput}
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
            valid_ops, valid_checks = verdict_indices(verdict, operations, checks)
            self.events.event("semantic_verdict", source=key, operation_count=len(operations),
                              check_count=len(checks), accepted_operations=valid_ops, accepted_checks=valid_checks,
                              rejections=verdict.get("rejections", []))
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
                    if receipt.get("published"):
                        entries = {e["id"]: e for e in memory.snapshot().entries}
                        self.events.event("memory_publication", source=key,
                            revisions=[entries[eid]["revision_id"] for eid in receipt["entry_ids"]
                                       if eid in entries])
                except MemoryErrorBase as exc:
                    self.events.event("patch_rejected", source=key, index=i, reason=str(exc))
        except TransportStopped as exc:
            self.fail("maintenance_transport_stopped", exc)
        except (ValueError, KeyError, TypeError, TaskStop) as exc:
            self.events.event("maintenance_rejected", source=key, error=type(exc).__name__, detail=str(exc))
        finally:
            if not self.transport.budget.poisoned:
                memory.close_source(key, "known_maintenance_terminal")
                # Includes S's batch release; the report uses the earliest publication.
                self.events.event("memory_publication", source=key,
                    revisions=[e["revision_id"] for e in memory.snapshot().entries])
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
                                             seed=seed, prepare=prepare,
                                             stream=self.positions[request_key.split(":")[0]]["run_id"],
                                             input_upper=self.transport.estimator.count(messages))

"""Offline counterexamples for memory.py; no model, scorer or environments.

Run: python3 -I -B test_memory.py
"""
import concurrent.futures
import dataclasses
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from memory import (MemoryStore, MemorySnapshot, Selection, CASConflict, InvalidEvidence,
                    JournalCorrupt, TrialUnavailable, MemoryErrorBase, canonical, digest)


SCOPE = {"interface": "fixture-v1", "image": "image-a"}


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.serial = 0

    def store(self, mode="A-live", name="memory", batches=None):
        return MemoryStore(Path(self.tmp.name) / (name + ".jsonl"), mode=mode,
                           source_batches=batches or [["P01", "P02"], ["P03", "P04"]], run_id="r")

    def evidence(self, store, source="P01", claim="wait", result="support", *, scope=None):
        self.serial += 1
        prefix = source + "_" + str(self.serial)
        scope = scope or SCOPE
        action = store.append_public_event({"id": prefix + "_action", "source_id": source,
            "kind": "action", "text": "wait until prompt returns", "scope": scope})
        obs = store.append_public_event({"id": prefix + "_obs", "source_id": source,
            "kind": "observation", "text": "prompt returned; exit code zero", "scope": scope})
        check = store.append_public_event({"id": prefix + "_check", "source_id": source,
            "kind": "verified_check", "text": "direct check " + result, "scope": scope,
            "verification_id": source + "_verify", "evidence_refs": [action, obs],
            "evidence_quotes": {action: "wait until prompt returns", obs: "prompt returned"},
            "check": {"claim_key": claim, "result": result, "direct": True,
                      "action_ref": action, "scope_match": True, "semantic_support": True}})
        return action, obs, check

    def delta(self, store, source="P01", eid="m1", *, verified=True, claim="wait", procedure="wait once"):
        action, obs, check = self.evidence(store, source, claim)
        return {"source_id": source, "idempotency_key": source + ":" + eid,
                "operations": [{"op": "add", "entry_id": eid, "claim_key": claim,
                    "claim": "wait for the prompt", "procedure": procedure, "check": "prompt returned",
                    "scope": SCOPE, "evidence_refs": [action, obs, check],
                    "evidence_quotes": {action: "wait until prompt returns", obs: "prompt returned",
                                        check: "direct check support"}, "semantic_verified": verified}]}

    def publish(self, store, **kwargs):
        delta = self.delta(store, **kwargs)
        return store.commit(delta, store.version)

    def selection(self, store, recipient="P02", snapshot=None, *, scope=None, budget=10000, **kwargs):
        return store.select(snapshot or store.snapshot(),
                            {"recipient": recipient, "scope": scope or SCOPE, "text": "wait prompt"},
                            budget, **kwargs)

    def dispatch(self, store, recipient="P02", request="req1", selection=None):
        sel = selection or self.selection(store, recipient)
        tickets = store.reserve_selection(sel, recipient, deadline=100)
        result = store.record_dispatch(request, recipient, sel,
            {"messages": [{"role": "user", "content": "task\n" + sel.text}]}, tickets)
        return sel, tickets, result

    def test_evidence_is_immutable_and_cannot_accept_private_fields(self):
        s = self.store()
        event = {"id": "raw", "source_id": "P01", "kind": "observation", "text": "real output", "scope": SCOPE}
        self.assertEqual(s.append_public_event(event), "raw")
        self.assertEqual(s.append_public_event(event), "raw")
        with self.assertRaises(InvalidEvidence):
            s.append_public_event(dict(event, text="rewritten"))
        with self.assertRaises(InvalidEvidence):
            s.append_public_event(dict(event, reasoning="private"))
        self.assertEqual(s.evidence_for_source("P01")[0]["text"], "real output")

    def test_verified_check_preserves_original_and_binds_action_observation(self):
        s = self.store()
        ids = self.evidence(s)
        events = s.evidence_for_source("P01")
        self.assertEqual(len(events), 3)
        self.assertEqual(events[1]["text"], "prompt returned; exit code zero")
        bad = dict(events[2], id="bad", evidence_quotes={ids[0]: "invented", ids[1]: "prompt"})
        with self.assertRaises(InvalidEvidence):
            s.append_public_event(bad)

    def test_one_verifier_job_per_source(self):
        s = self.store()
        self.evidence(s)
        old = s.evidence_for_source("P01")[-1]
        with self.assertRaises(InvalidEvidence):
            s.append_public_event(dict(old, id="secondcheck", verification_id="another_job"))

    def test_unverified_candidate_quarantined(self):
        s = self.store()
        self.publish(s, verified=False)
        self.assertEqual(s.snapshot().entries[0]["status"], "quarantine")
        self.assertEqual(self.selection(s).entries, [])

    def test_cross_source_or_fabricated_quotes_rejected(self):
        s = self.store()
        delta = self.delta(s)
        delta["operations"][0]["evidence_quotes"][delta["operations"][0]["evidence_refs"][0]] = "missing"
        with self.assertRaises(InvalidEvidence):
            s.commit(delta, 0)
        delta = self.delta(s, eid="m2")
        delta["source_id"] = "P02"
        with self.assertRaises(InvalidEvidence):
            s.commit(delta, 0)
        self.assertEqual(s.version, 0)

    def test_cas_and_idempotency(self):
        s = self.store()
        d = self.delta(s)
        first = s.commit(d, 0)
        self.assertEqual(s.commit(d, 0), first)
        other = self.delta(s, source="P03", eid="m2", claim="other")
        with self.assertRaises(CASConflict):
            s.commit(other, 0)
        changed = json.loads(canonical(d))
        changed["operations"][0]["procedure"] = "changed"
        with self.assertRaises(MemoryErrorBase):
            s.commit(changed, s.version)

    def test_two_committers_cannot_win_same_cas(self):
        s = self.store()
        d1 = self.delta(s)
        d2 = self.delta(s, source="P03", eid="m2", claim="other")
        peer = self.store()

        def work(store, delta):
            try:
                store.commit(delta, 0)
                return "ok"
            except CASConflict:
                return "cas"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda args: work(*args), [(s, d1), (peer, d2)]))
        self.assertCountEqual(results, ["ok", "cas"])
        self.assertEqual(s.version, 1)

    def test_snapshot_is_immutable_copy(self):
        s = self.store()
        self.publish(s)
        snap = s.snapshot()
        changed = snap.entries
        changed[0]["claim"] = "mutated"
        self.assertNotEqual(snap.entries[0]["claim"], "mutated")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            snap.version = 99

    def test_s_pending_noninterference_and_atomic_batch_release(self):
        a, b = self.store("S", "a"), self.store("S", "b")
        self.publish(a, procedure="secret branch A")
        self.publish(b, procedure="secret branch B")
        self.assertEqual(a.snapshot().sha256, b.snapshot().sha256)
        self.assertEqual(self.selection(a).text, self.selection(b).text)
        self.assertEqual(a.version, 0)
        a.close_source("P01", "completed")
        self.assertEqual(a.snapshot().entries, [])
        a.close_source("P02", "budget_exhausted")
        self.assertEqual(a.snapshot().entries[0]["procedure"], "secret branch A")
        self.assertEqual(b.snapshot().entries, [])

    def test_s_ready_batch_does_not_need_unrelated_batch_to_finish(self):
        s = self.store("S")
        self.publish(s, source="P03")
        s.close_source("P03", "completed")
        s.close_source("P04", "failed")
        self.assertEqual(len(s.snapshot().entries), 1)
        self.assertNotIn("P01", s.audit()["closed"])

    def test_unknown_is_not_source_closure(self):
        s = self.store("S")
        with self.assertRaises(MemoryErrorBase):
            s.close_source("P01", "unknown")

    def test_new_freezes_all_semantics_live_refreshes(self):
        for mode in ("S", "A-new", "A-live"):
            s = self.store(mode, mode)
            frozen = s.snapshot_for_task("receiver", first_send=True)
            self.publish(s)
            if mode == "S":
                s.close_source("P01", "completed")
                s.close_source("P02", "completed")
            later = s.snapshot_for_task("receiver")
            self.assertEqual(bool(later.entries), mode == "A-live")
            if mode != "A-live":
                self.assertEqual(later.sha256, frozen.sha256)

    def test_fixed_snapshot_still_retrieves_for_current_scope(self):
        s = self.store("A-new")
        self.publish(s)
        snap = s.snapshot_for_task("P02", first_send=True)
        self.assertEqual(self.selection(s, snapshot=snap, scope={"image": "wrong"}).entries, [])
        self.assertEqual(len(self.selection(s, snapshot=snap).entries), 1)

    def test_budget_includes_whole_render_skip_oversize_and_custom_token_count(self):
        s = self.store()
        self.publish(s, eid="a_big", procedure="x" * 4000)
        self.publish(s, source="P03", eid="z_small", claim="other", procedure="short")
        self.assertEqual(self.selection(s, budget=1).entries, [])
        small = self.selection(s, budget=1000)
        self.assertEqual([e["id"] for e in small.entries], ["z_small"])
        self.assertLessEqual(small.token_bound, 1000)
        custom = self.selection(s, budget=2048, token_counter=lambda text: len(text) // 4)
        self.assertGreater(custom.payload_bytes, 2048)
        self.assertLessEqual(custom.token_bound, 2048)

    def test_selection_is_not_exposure_and_unsent_trial_cancelled(self):
        s = self.store()
        self.publish(s)
        selected = self.selection(s)
        tickets = s.reserve_selection(selected, "P02", 100)
        self.assertEqual(s.exposures_for_recipient("P02"), [])
        s.cancel_trial(next(iter(tickets.values())))
        self.assertEqual(s.audit()["tickets"][next(iter(tickets.values()))]["state"], "closed")

    def test_one_trial_holder_and_same_recipient_reuses(self):
        s = self.store()
        self.publish(s)
        first = self.selection(s)
        ticket = s.reserve_selection(first, "P02", 100)
        self.assertEqual(s.reserve_selection(first, "P02", 200), ticket)
        with self.assertRaises(TrialUnavailable):
            s.reserve_selection(self.selection(s, "P03"), "P03", 100)
        s.cancel_trial(next(iter(ticket.values())))
        self.assertTrue(s.reserve_selection(self.selection(s, "P03"), "P03", 100))

    def test_failed_reservation_rolls_back_all_local_drafts(self):
        s = self.store()
        self.publish(s, eid="a", claim="a")
        self.publish(s, source="P03", eid="b", claim="b")
        snap = s.snapshot()
        only_b = s.select(snap, {"recipient": "P01", "scope": SCOPE, "text": "b"}, 10000)
        s.reserve_selection(only_b, "P01", 100)
        before = s.audit()["tickets"]
        with self.assertRaises(TrialUnavailable):
            s.reserve_selection(self.selection(s), "P02", 100)
        self.assertEqual(s.audit()["tickets"], before)

    def test_dispatch_must_bind_actual_payload(self):
        s = self.store()
        self.publish(s)
        sel = self.selection(s)
        tickets = s.reserve_selection(sel, "P02", 100)
        with self.assertRaises(MemoryErrorBase):
            s.record_dispatch("q", "P02", sel, {"messages": [{"content": "no memory"}]}, tickets)
        self.assertEqual(s.exposures_for_recipient("P02", include_unknown=True), [])

    def test_unknown_dispatch_not_confirmed_and_lease_not_released(self):
        s = self.store()
        self.publish(s)
        _, tickets, receipt = self.dispatch(s)
        self.assertEqual(s.exposures_for_recipient("P02"), [])
        self.assertEqual(len(s.exposures_for_recipient("P02", include_unknown=True)), 1)
        self.assertEqual(s.expire_trials(1000), [])
        self.assertEqual(s.close_trials("P02"), [])
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], [], adopted=True, result="support", idempotency_key="f")
        with self.assertRaises(MemoryErrorBase):
            s.cancel_trial(next(iter(tickets.values())))

    def test_real_exposure_required_and_check_must_be_recipient(self):
        s = self.store()
        self.publish(s)
        with self.assertRaises(InvalidEvidence):
            s.append_check("invented", [], adopted=True, result="support", idempotency_key="f")
        _, _, receipt = self.dispatch(s)
        s.record_response("req1", known=True)
        ids = self.evidence(s, "P03")
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], list(ids), adopted=True, result="support", idempotency_key="f")

    def test_pre_exposure_action_cannot_be_relabelled_as_adoption(self):
        s = self.store()
        self.publish(s)
        old_refs = self.evidence(s, "P02")
        _, _, receipt = self.dispatch(s)
        s.record_response("req1", known=True)
        exposure = s.exposures_for_recipient("P02")[0]
        self.assertTrue(set(old_refs).issubset(exposure["public_event_ids_at_dispatch"]))
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], list(old_refs), adopted=True,
                           result="support", idempotency_key="oldcheck")
        # Even a newly created derived record cannot launder old action/observation ids.
        old_event = s.evidence_for_source("P02")[-1]
        late = dict(old_event, id="derived_after_dispatch")
        s.append_public_event(late)
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], [late["id"]], adopted=True,
                           result="support", idempotency_key="laundered")
        fresh_refs = self.evidence(s, "P02")
        s.append_check(receipt["exposure_ids"][0], list(fresh_refs), adopted=True,
                       result="support", idempotency_key="fresh")
        self.assertEqual(s.snapshot().entries[0]["status"], "supported")

    def test_two_sources_support_then_one_direct_counterexample_pauses(self):
        s = self.store()
        self.publish(s)
        sel, _, receipt = self.dispatch(s)
        frozen = s.snapshot()
        s.record_response("req1", known=True)
        ids = self.evidence(s, "P02")
        s.append_check(receipt["exposure_ids"][0], list(ids), adopted=True,
                       result="support", idempotency_key="support1")
        self.assertEqual(s.snapshot().entries[0]["status"], "supported")
        self.assertEqual(s.snapshot().entries[0]["support_sources"], ["P01", "P02"])
        s.append_check(receipt["exposure_ids"][0], list(ids), adopted=True,
                       result="support", idempotency_key="support-repeat")
        self.assertEqual(len(s.snapshot().entries[0]["support_sources"]), 2)
        self.assertEqual(frozen.entries[0]["status"], "trial")
        self.assertEqual(len(s.supported_snapshot(frozen).entries), 0)
        self.assertEqual(len(s.supported_snapshot(s.snapshot()).entries), 1)
        self.assertEqual(s.expire_trials(101), [next(iter(s.audit()["tickets"]))])
        _, _, next_receipt = self.dispatch(s, "P03", "req2")
        s.record_response("req2", known=True)
        ref = self.evidence(s, "P03", result="refute")
        s.append_check(next_receipt["exposure_ids"][0], list(ref), adopted=True,
                       result="refute", idempotency_key="counterexample")
        self.assertEqual(s.snapshot().entries[0]["status"], "disputed")
        self.assertEqual(self.selection(s, "P04").entries, [])
        # An old pinned semantic snapshot does not receive a hidden live overlay.
        self.assertEqual(len(self.selection(s, "P04", snapshot=frozen).entries), 1)

    def test_no_adoption_or_wrong_scope_cannot_confirm(self):
        s = self.store()
        self.publish(s)
        _, _, receipt = self.dispatch(s)
        s.record_response("req1", known=True)
        ids = self.evidence(s, "P02")
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], list(ids), adopted=False,
                           result="support", idempotency_key="noadopt")
        ids2 = self.evidence(s, "P02", scope={"image": "other"})
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], list(ids2), adopted=True,
                           result="support", idempotency_key="wrongscope")

    def test_unknown_feedback_no_downgrade_and_lease_close_not_semantic(self):
        s = self.store()
        self.publish(s)
        _, _, receipt = self.dispatch(s)
        s.record_response("req1", known=True)
        s.append_check(receipt["exposure_ids"][0], [], adopted=False,
                       result="unknown", idempotency_key="unknown")
        self.assertEqual(s.snapshot().entries[0]["status"], "trial")
        self.assertTrue(s.close_trials("P02"))
        self.assertEqual(s.snapshot().entries[0]["status"], "trial")

    def test_s_feedback_cannot_leak_before_receiving_source_batch_release(self):
        s = self.store("S")
        self.publish(s)
        s.close_source("P01", "completed")
        s.close_source("P02", "completed")
        _, _, receipt = self.dispatch(s, "P03")
        s.record_response("req1", known=True)
        ids = self.evidence(s, "P03")
        before = s.snapshot()
        s.append_check(receipt["exposure_ids"][0], list(ids), adopted=True,
                       result="support", idempotency_key="support")
        self.assertEqual(s.snapshot().sha256, before.sha256)
        s.close_source("P03", "completed")
        self.assertEqual(s.snapshot().sha256, before.sha256)
        s.close_source("P04", "failed")
        self.assertEqual(s.snapshot().entries[0]["status"], "supported")

    def test_conflicting_entries_preserved_not_overwritten(self):
        s = self.store()
        self.publish(s)
        self.publish(s, source="P03", eid="conflict", procedure="never wait")
        entries = s.snapshot().entries
        self.assertEqual(len(entries), 2)
        self.assertEqual({e["status"] for e in entries}, {"disputed"})

    def test_stale_revisions_do_not_overwrite_on_s_release(self):
        s = self.store("S")
        self.publish(s)
        s.close_source("P01", "completed")
        s.close_source("P02", "completed")
        parent = s.snapshot().entries[0]["revision_id"]
        first = self.delta(s, source="P03", eid="m1", procedure="better A")
        second = self.delta(s, source="P04", eid="m1", procedure="better B")
        for delta in (first, second):
            delta["operations"][0].update(op="revise", expected_revision=parent)
            s.commit(delta, s.version)
        s.close_source("P03", "completed")
        receipt = s.close_source("P04", "completed")
        self.assertEqual(s.snapshot().entries[0]["procedure"], "better A")
        self.assertEqual(receipt["conflicts"][0]["reason"], "stale_parent")

    def test_replay_snapshots_exposures_and_trials_identical(self):
        s = self.store()
        self.publish(s)
        self.dispatch(s)
        s.record_response("req1", known=True)
        self.assertEqual(self.store().audit(), s.audit())
        self.assertEqual(self.store().snapshot().sha256, s.snapshot().sha256)

    def test_partial_or_corrupt_journal_fails_closed(self):
        s = self.store()
        self.publish(s)
        with s.path.open("ab") as handle:
            handle.write(b'{"partial":')
        with self.assertRaises(JournalCorrupt):
            self.store()
        s2 = self.store(name="corrupt")
        data = s2.path.read_bytes().replace(b'"run_id":"r"', b'"run_id":"x"')
        s2.path.write_bytes(data)
        with self.assertRaises(JournalCorrupt):
            self.store(name="corrupt")

    def test_no_memory_mode_forbids_learning(self):
        s = self.store("N")
        d = self.delta(s)
        with self.assertRaises(MemoryErrorBase):
            s.commit(d, 0)
        self.assertEqual(s.snapshot().entries, [])

    def test_forged_self_signed_snapshot_rejected_by_dispatch(self):
        s = self.store()
        self.publish(s)
        snap = s.snapshot()
        body = json.loads(snap.payload_json)
        body["entries"][0]["status"] = "supported"
        text = canonical(body)
        forged = MemorySnapshot(snap.version, text, hashlib.sha256(text.encode()).hexdigest())
        selected = self.selection(s, snapshot=forged)
        with self.assertRaises(MemoryErrorBase):
            s.reserve_selection(selected, "P02", 100)

    def test_selection_entries_cannot_be_absent_from_rendered_payload(self):
        s = self.store()
        self.publish(s)
        sel = self.selection(s)
        forged_text = "ordinary request without the selected advice"
        sig = digest({"snapshot_hash": sel.snapshot_hash, "recipient": sel.recipient,
                      "entries": sel.entries, "text": forged_text})
        forged = dataclasses.replace(sel, text=forged_text, sha256=sig,
                                     payload_bytes=len(forged_text.encode()), token_bound=10)
        with self.assertRaises(MemoryErrorBase):
            s.reserve_selection(forged, "P02", 100)

    def test_live_withdrawal_notice_only_for_previously_exposed_revision(self):
        s = self.store()
        self.publish(s)
        _, _, rec = self.dispatch(s)
        s.record_response("req1", known=True)
        refs = self.evidence(s, "P02", result="refute")
        s.append_check(rec["exposure_ids"][0], list(refs), adopted=True,
                       result="refute", idempotency_key="counter")
        snap = s.snapshot()
        seen = [e["entry"]["revision_id"] for e in s.exposures_for_recipient("P02")]
        notice = s.select(snap, {"recipient": "P02", "scope": SCOPE,
                               "seen_revisions": seen}, 10000)
        self.assertIn("do not rely", notice.text)
        self.assertEqual(notice.entries[0]["status"], "disputed")
        self.assertEqual(self.selection(s, "P03").entries, [])

    def test_identical_revision_does_not_wash_refutation(self):
        s = self.store()
        self.publish(s)
        _, _, rec = self.dispatch(s)
        s.record_response("req1", known=True)
        refs = self.evidence(s, "P02", result="refute")
        s.append_check(rec["exposure_ids"][0], list(refs), adopted=True,
                       result="refute", idempotency_key="counter")
        op = self.delta(s, source="P03", eid="m1")["operations"][0]
        op.update(op="revise", expected_revision="m1@1")
        s.commit({"source_id": "P03", "idempotency_key": "wash", "operations": [op]}, s.version)
        self.assertEqual(s.snapshot().entries[0]["revision_id"], "m1@1")
        self.assertEqual(s.snapshot().entries[0]["status"], "disputed")

    def test_runtime_known_terminal_aliases_close(self):
        s = self.store("S")
        s.close_source("P01", "known_no_reflection")
        s.close_source("P02", "known_maintenance_terminal")
        self.assertEqual(s.audit()["released_batches"], [0])

    def test_superseded_notice_survives_scope_narrowing_and_freezes_with_snapshot(self):
        s = self.store()
        self.publish(s)
        frozen = s.snapshot_for_task("P02", first_send=True)
        _, _, receipt = self.dispatch(s)
        s.record_response("req1", known=True)
        new_scope = {"interface": "fixture-v1", "image": "image-b"}
        action, obs, check = self.evidence(s, "P03", scope=new_scope)
        op = {"op": "revise", "entry_id": "m1", "expected_revision": "m1@1",
              "claim_key": "wait", "claim": "wait only on image-b", "procedure": "wait differently",
              "check": "prompt returned", "scope": new_scope,
              "evidence_refs": [action, obs, check],
              "evidence_quotes": {action: "wait until prompt returns", obs: "prompt returned",
                                  check: "direct check support"}, "semantic_verified": True}
        s.commit({"source_id": "P03", "idempotency_key": "narrow", "operations": [op]}, s.version)
        current = s.snapshot()
        self.assertEqual(self.selection(s, snapshot=current).entries, [])
        seen = [e["entry"]["revision_id"] for e in s.exposures_for_recipient("P02")]
        query = {"recipient": "P02", "scope": SCOPE, "seen_revisions": seen}
        live = s.select(current, query, 10000)
        self.assertEqual([e["status"] for e in live.entries], ["superseded"])
        self.assertIn("m1@2", live.text)
        self.assertNotIn("wait differently", live.text)
        self.assertEqual(s.select(current, query, 1).entries, [])
        fixed = s.select(frozen, query, 10000)
        self.assertEqual([e["status"] for e in fixed.entries], ["trial"])
        self.assertNotIn("superseded", fixed.text)
        # Notice is bound to the same immutable snapshot/body as normal advice.
        reserved = s.reserve_selection(live, "P02", 100)
        self.assertEqual(reserved, {})
        s.record_dispatch("notice", "P02", live, {"messages": [{"content": live.text}]}, reserved)
        self.assertEqual(json.loads(s.supported_snapshot(current).payload_json)["superseded"], [])

    def test_proved_not_sent_preserves_audit_excludes_exposure_releases_lease(self):
        s = self.store()
        self.publish(s)
        _, tickets, receipt = self.dispatch(s)
        s.record_not_sent("req1")
        s.record_not_sent("req1")  # idempotent proof, no duplicate side effects
        self.assertEqual(s.audit()["requests"]["req1"]["state"], "not_sent")
        self.assertEqual(s.audit()["exposures"][receipt["exposure_ids"][0]]["delivery"], "not_sent")
        self.assertEqual(s.exposures_for_recipient("P02", include_unknown=True), [])
        self.assertEqual(s.audit()["tickets"][next(iter(tickets.values()))]["state"], "closed")
        self.assertTrue(s.reserve_selection(self.selection(s, "P03"), "P03", 100))
        with self.assertRaises(InvalidEvidence):
            s.append_check(receipt["exposure_ids"][0], [], adopted=False,
                           result="unknown", idempotency_key="cannot_vote")
        with self.assertRaises(MemoryErrorBase):
            s.record_response("req1", known=True)
        self.assertEqual(self.store().audit(), s.audit())

    def test_not_sent_cannot_erase_known_or_unknown_response(self):
        for known in (True, False):
            s = self.store(name="response_" + str(known))
            self.publish(s)
            _, tickets, _ = self.dispatch(s)
            s.record_response("req1", known=known)
            with self.assertRaises(MemoryErrorBase):
                s.record_not_sent("req1")
            self.assertEqual(s.audit()["requests"]["req1"]["state"], "known" if known else "unknown")
            self.assertEqual(s.audit()["tickets"][next(iter(tickets.values()))]["state"], "active")

    def test_later_unsent_attempt_does_not_release_earlier_exposure_lease(self):
        s = self.store()
        self.publish(s)
        sel, tickets, _ = self.dispatch(s)
        s.record_response("req1", known=True)
        again = s.reserve_selection(sel, "P02", 100)
        self.assertEqual(again, tickets)
        s.record_dispatch("req2", "P02", sel, {"messages": [{"content": sel.text}]}, again)
        s.record_not_sent("req2")
        self.assertEqual(s.audit()["tickets"][next(iter(tickets.values()))]["state"], "active")
        with self.assertRaises(TrialUnavailable):
            s.reserve_selection(self.selection(s, "P03"), "P03", 100)
        self.assertTrue(s.close_trials("P02"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

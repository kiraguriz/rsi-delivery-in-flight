"""Offline fault/gate/accounting tests. All state/HTTP is synthetic and isolated."""
import asyncio
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("continuous_transport_test_target", HERE / "transport.py")
t = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = t
spec.loader.exec_module(t)


class Counter:
    provenance = {"method": "synthetic_counter"}
    def count(self, messages, tools=None):
        return 100 + sum(len(str(m.get("content", ""))) for m in messages)


class FixtureClient(t.ProfileNRPClient):
    def __init__(self, directory, *, response=None, failure=None, delay=0):
        # Deliberately do not invoke live constructor, credential lookup or HTTP.
        self.private = Path(directory)
        self.private.mkdir()
        self.profile, self.estimator = t.DeploymentProfile(), Counter()
        self.reserved_unknown = copy.deepcopy(t.OLD_UNKNOWN)
        self.config = dict(global_max_concurrency=2, lock_wait_seconds=.3,
                           min_request_interval_seconds=0, gap_after_response_seconds=0,
                           error_cooldown_seconds=.1, request_deadline_seconds=600)
        self.response, self.failure, self.delay = response, failure, delay
        self.sent = []
        self._save({"pending_requests": {t.OLD_UNKNOWN["request_id"]: copy.deepcopy(t.OLD_UNKNOWN)}})
        (self.private / "cache-salt").write_text("ZmFrZS1wcml2YXRlLXNhbHQ=")
    def _credential_ready(self):
        pass
    def _http_send(self, spec, timeout):
        self.sent.append(copy.deepcopy(spec))
        if self.delay:
            time.sleep(self.delay)
        if self.failure:
            raise self.failure
        return copy.deepcopy(self.response or response())


def response(*, finish="stop", tokens=20, status=200):
    return {"status": status, "headers": {}, "body": {"model": "MiniMaxAI/MiniMax-M2.7",
      "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": "[]", "reasoning": "own thought"}}],
      "usage": {"prompt_tokens": 10, "completion_tokens": tokens, "total_tokens": 10+tokens,
                "prompt_tokens_details": None, "completion_tokens_details": {"reasoning_tokens": min(tokens, 10)}}}}


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.transport = None
    def tearDown(self):
        if self.transport is not None and not self.transport.gate.busy and not self.transport.background:
            self.transport.close()
        self.temp.cleanup()
    def make(self, *, client=None, max_calls=10, output_max=100000, input_max=100000):
        client = client or FixtureClient(self.root / "private")
        self.transport = t.SharedNRPTransport(t.DeploymentProfile(), self.root / "evidence",
            budget=t.TransportBudget(max_calls=max_calls, max_input_tokens=input_max,
                                     max_output_tokens=output_max, deadline=time.monotonic()+60),
            tokenizer=Counter(), synthetic_client=client)
        return self.transport, client
    async def test_full_receipt_seed_hash_and_callbacks(self):
        x, client = self.make()
        seen = []
        def attempt(key, h, rid, body):
            self.assertEqual(h, t.digest(body))
            self.assertEqual(body["seed"], 42)
            self.assertTrue(rid)
            seen.append(key)
        result = await x.complete(role="reflection", request_key="r1", seed=42,
                    prepare=lambda: [{"role":"user", "content":"final snapshot"}], on_attempt=attempt)
        self.assertEqual(result["outcome"], "known_stop")
        self.assertEqual(seen, ["r1"])
        self.assertEqual(len(client.sent), 1)
        self.assertEqual(x.snapshot()["settled_input"], 10)
        self.assertNotIn("cache_salt", json.dumps([json.loads(p.read_text()) for p in (self.root/"evidence").glob("*.request.json")]))
        self.assertEqual(client._state()["pending_requests"], {t.OLD_UNKNOWN["request_id"]: t.OLD_UNKNOWN})
    async def test_known_length_is_metered_not_poisoned(self):
        client = FixtureClient(self.root/"private", response=response(finish="length", tokens=8192))
        x, _ = self.make(client=client)
        r = await x.complete([{"role":"user","content":"x"}], role="actor", request_key="length")
        self.assertEqual(r["outcome"], "known_length")
        self.assertIsNone(x.budget.poisoned)
        self.assertEqual(x.snapshot()["settled_output"], 8192)
        await x.complete([{"role":"user","content":"next regular turn"}], role="actor", request_key="next")
        self.assertEqual(len(client.sent), 2)
    async def test_timeout_keeps_new_unknown_and_blocks(self):
        client = FixtureClient(self.root/"private", failure=TimeoutError())
        x, _ = self.make(client=client)
        with self.assertRaises(t.TransportStopped) as cm:
            await x.complete([{"role":"user","content":"x"}], role="actor", request_key="unknown")
        self.assertTrue(cm.exception.outcome_unknown)
        state = client._state()["pending_requests"]
        self.assertEqual(state[t.OLD_UNKNOWN["request_id"]], t.OLD_UNKNOWN)
        self.assertEqual(len(state), 2)
        self.assertEqual(next(v for k,v in state.items() if k != t.OLD_UNKNOWN["request_id"])["phase"], "unknown")
        with self.assertRaises(t.TransportStopped):
            await x.complete([{"role":"user","content":"x"}], role="technical", request_key="other")
        self.assertEqual(len(client.sent), 1)
        self.assertGreater(x.snapshot()["unsettled_commitment_upper"], 0)
    async def test_unknown_error_usage_is_not_final_settlement(self):
        client = FixtureClient(self.root/"private", response=response(status=500))
        x, _ = self.make(client=client)
        with self.assertRaises(t.TransportStopped):
            await x.complete([{"role":"user","content":"x"}], role="actor", request_key="partial")
        self.assertEqual(x.snapshot()["settled_output"], 0)
        self.assertGreater(x.snapshot()["unsettled_commitment_upper"], 8192)
        self.assertEqual(x.snapshot()["requests"]["partial"]["reported_error_usage"]["completion_tokens"],20)

    async def test_known_local_admission_stop_does_not_poison_campaign(self):
        class LocalStop(RuntimeError):
            local_stop = True
        x,client=self.make()
        def stop():
            raise LocalStop("synthetic task deadline")
        with self.assertRaises(LocalStop):
            await x.complete(role="actor",prepare=stop,request_key="no_dispatch")
        self.assertIsNone(x.budget.poisoned)
        self.assertFalse(client.sent)
        events=[json.loads(line) for line in x.log_path.read_text().splitlines()]
        self.assertTrue(any(e["kind"] == "local_admission_stop" for e in events))
        self.assertFalse(any(e["kind"] == "stopped" for e in events))
        await x.complete([{"role":"user","content":"other task"}],role="actor",request_key="other")
        x.close()
        y=t.SharedNRPTransport(t.DeploymentProfile(),self.root/"evidence",
          budget=t.TransportBudget(max_calls=10,max_input_tokens=100000,max_output_tokens=100000),
          tokenizer=Counter(),synthetic_client=client)
        self.transport=y
        self.assertIsNone(y.budget.poisoned)

    async def test_malformed_worker_result_is_unknown(self):
        client = FixtureClient(self.root/"private", response={"missing": "status"})
        x, _ = self.make(client=client)
        with self.assertRaises(t.TransportStopped) as cm:
            await x.complete([{"role":"user","content":"x"}], role="actor")
        self.assertTrue(cm.exception.outcome_unknown)
        self.assertEqual(len(client._state()["pending_requests"]), 2)
    async def test_http_429_stops_no_retry_and_preserves_old(self):
        client = FixtureClient(self.root/"private", response={"status":429,"headers":{"retry-after":".1"},"body":{"error":"busy"}})
        x, _ = self.make(client=client)
        with self.assertRaises(t.TransportStopped) as cm:
            await x.complete([{"role":"user","content":"x"}], role="technical")
        self.assertFalse(cm.exception.outcome_unknown)
        self.assertEqual(len(client.sent), 1)
        self.assertEqual(client._state()["pending_requests"], {t.OLD_UNKNOWN["request_id"]:t.OLD_UNKNOWN})
        self.assertGreater(x.snapshot()["unsettled_commitment_upper"], 0) # no usage is not free
    async def test_prepare_runs_after_os_pacing(self):
        x, client = self.make()
        state = client._state(); state["next_allowed_at"] = time.time()+.08; client._save(state)
        version = [1]
        async def publish():
            await asyncio.sleep(.025); version[0] = 2
        pub = asyncio.create_task(publish())
        r = await x.complete(role="actor", request_key="latest", prepare=lambda:[{"role":"user","content":str(version[0])}])
        await pub
        self.assertEqual(client.sent[0]["body"]["messages"][0]["content"], "2")
        self.assertEqual(r["input_upper"], 101)
    async def test_prepared_oversize_never_posts(self):
        x, client = self.make()
        with self.assertRaises(t.TransportStopped):
            await x.complete(role="actor", prepare=lambda:[{"role":"user","content":"x"*16000}])
        self.assertEqual(len(client.sent), 0)
        self.assertEqual(x.snapshot()["calls_reserved"], 0)
        self.assertEqual(len(client._state()["pending_requests"]), 1)
    async def test_budget_blocks_second_generation(self):
        x, client = self.make(max_calls=1)
        await x.complete([{"role":"user","content":"x"}], role="actor", request_key="one")
        with self.assertRaises(t.TransportStopped):
            await x.complete([{"role":"user","content":"x"}], role="verification", request_key="two")
        self.assertEqual(len(client.sent), 1)
    async def test_cancel_waiting_ticket_does_not_block_next(self):
        gate = t.FairGate()
        log = []
        async with gate.slot("actor"):
            async def waiter(name):
                async with gate.slot("reflection"):
                    log.append(name)
            one = asyncio.create_task(waiter("cancelled")); two = asyncio.create_task(waiter("live"))
            await asyncio.sleep(.01); one.cancel()
            await asyncio.gather(one, return_exceptions=True)
        await two
        self.assertEqual(log, ["live"])
        self.assertFalse(gate.waiters)
    async def test_fair_maintenance_burst(self):
        gate = t.FairGate(maintenance_burst=2)
        gate.maintenance_run = 2
        log = []
        async with gate.slot("actor"):
            async def waiter(name, role):
                async with gate.slot(role):
                    log.append(name)
            tasks = [asyncio.create_task(waiter(str(i), "reflection")) for i in range(4)]
            tasks.append(asyncio.create_task(waiter("actor", "actor")))
            await asyncio.sleep(.01)
        await asyncio.gather(*tasks)
        self.assertEqual(log, ["0","1","actor","2","3"])
    async def test_cancel_http_retains_permit_until_settled(self):
        client = FixtureClient(self.root/"private", delay=.08)
        x, _ = self.make(client=client)
        task = asyncio.create_task(x.complete([{"role":"user","content":"x"}], role="actor", request_key="cancel"))
        while not client.sent:
            await asyncio.sleep(.002)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(x.gate.busy)
        self.assertTrue(x.background)
        self.assertTrue(await x.drain(timeout=1))
        self.assertFalse(x.gate.busy)
        self.assertEqual(x.snapshot()["settled_output"], 20)
        self.assertIsNotNone(x.budget.poisoned)
    async def test_old_event_change_blocks_without_post(self):
        x, client = self.make()
        state = client._state(); state["pending_requests"][t.OLD_UNKNOWN["request_id"]]["max_tokens"] = 4095; client._save(state)
        with self.assertRaises(Exception):
            await x.complete([{"role":"user","content":"x"}], role="actor")
        self.assertFalse(client.sent)
    async def test_resume_replays_claims_actuals_and_limits(self):
        x, client = self.make(max_calls=2)
        await x.complete([{"role":"user","content":"x"}], role="actor", request_key="original")
        original_deadline = x.budget.deadline
        x.close()
        y = t.SharedNRPTransport(t.DeploymentProfile(), self.root/"evidence",
            budget=t.TransportBudget(max_calls=2,max_input_tokens=100000,max_output_tokens=100000,deadline=time.monotonic()+600),
            tokenizer=Counter(),synthetic_client=client)
        self.transport = y
        self.assertEqual(y.snapshot()["calls_reserved"], 1)
        self.assertEqual(y.snapshot()["settled_output"], 20)
        self.assertLessEqual(y.budget.deadline, original_deadline+.02)
        with self.assertRaises(t.TransportStopped):
            await y.complete([{"role":"user","content":"x"}],role="actor",request_key="original")
        await y.complete([{"role":"user","content":"x"}],role="actor",request_key="new")
        self.assertEqual(len(client.sent), 2)
    async def test_receipt_before_terminal_event_recoverable(self):
        x, client = self.make()
        await x.complete([{"role":"user","content":"x"}],role="actor",request_key="recover")
        path = x.log_path
        lines = path.read_text().splitlines()
        path.write_text("\n".join(line for line in lines if json.loads(line)["kind"] != "response_known")+"\n")
        x.close()
        y = t.SharedNRPTransport(t.DeploymentProfile(), self.root/"evidence",
            budget=t.TransportBudget(max_calls=10,max_input_tokens=100000,max_output_tokens=100000),
            tokenizer=Counter(),synthetic_client=client)
        self.transport=y
        self.assertEqual(y.snapshot()["settled_output"],20)
        self.assertEqual(len(client.sent),1)
    async def test_simultaneous_campaign_owner_rejected(self):
        x, client = self.make()
        with self.assertRaises(BlockingIOError):
            t.SharedNRPTransport(t.DeploymentProfile(), self.root/"evidence",
              budget=t.TransportBudget(max_calls=10,max_input_tokens=100000,max_output_tokens=100000),
              tokenizer=Counter(),synthetic_client=client)
    async def test_disabled_never_builds_live_client(self):
        x=t.SharedNRPTransport(t.DeploymentProfile(),self.root/"disabled",
            budget=t.TransportBudget(max_calls=1,max_input_tokens=20000,max_output_tokens=10000),tokenizer=Counter())
        self.transport=x
        with self.assertRaises(t.TransportStopped):
            await x.complete([{"role":"user","content":"x"}],role="actor")
        self.assertIsNone(x.client)

    async def test_closed_owner_cannot_send_after_resume(self):
        x, client = self.make()
        x.close()
        with self.assertRaises(t.TransportStopped):
            await x.complete([{"role":"user","content":"x"}],role="actor")
        self.assertFalse(client.sent)
    async def test_resume_missing_receipt_stops_without_replay(self):
        x, client = self.make()
        await x.complete([{"role":"user","content":"x"}],role="actor",request_key="lost")
        path=x.log_path
        lines=path.read_text().splitlines()
        path.write_text("\n".join(line for line in lines if json.loads(line)["kind"] != "response_known")+"\n")
        for rp in (self.root/"evidence").glob("*.receipt.json"):
            rp.unlink()
        x.close()
        y=t.SharedNRPTransport(t.DeploymentProfile(),self.root/"evidence",
          budget=t.TransportBudget(max_calls=10,max_input_tokens=100000,max_output_tokens=100000),
          tokenizer=Counter(),synthetic_client=client)
        self.transport=y
        self.assertEqual(y.budget.poisoned,"unreconciled_request_after_restart")
        with self.assertRaises(t.TransportStopped):
            await y.complete([{"role":"user","content":"x"}],role="actor",request_key="different")
        self.assertEqual(len(client.sent),1)
    async def test_profile_change_on_resume_rejected(self):
        x, client=self.make(); x.close()
        with self.assertRaises(t.TransportStopped):
            t.SharedNRPTransport(t.DeploymentProfile(max_output_tokens=4096),self.root/"evidence",
             budget=t.TransportBudget(max_calls=10,max_input_tokens=100000,max_output_tokens=100000),
             tokenizer=Counter(),synthetic_client=client)
    async def test_prepost_callback_error_clears_only_own_pending(self):
        x, client=self.make()
        def fail(*args):
            raise RuntimeError("synthetic callback fault")
        with self.assertRaises(t.TransportStopped) as cm:
            await x.complete([{"role":"user","content":"x"}],role="actor",on_attempt=fail,request_key="callback")
        self.assertTrue(cm.exception.not_sent)
        self.assertFalse(client.sent)
        self.assertEqual(client._state()["pending_requests"],{t.OLD_UNKNOWN["request_id"]:t.OLD_UNKNOWN})
        self.assertEqual(x.snapshot()["requests"]["callback"]["phase"],"not_sent")
    async def test_local_count_underestimation_poison_not_silent(self):
        r=response();r["body"]["usage"].update(prompt_tokens=1000,total_tokens=1020)
        x,client=self.make(client=FixtureClient(self.root/"private",response=r))
        with self.assertRaises(t.TransportStopped):
            await x.complete([{"role":"user","content":"x"}],role="actor",request_key="badcount")
        self.assertEqual(len(client.sent),1)
        self.assertIsNotNone(x.budget.poisoned)
        self.assertEqual(x.snapshot()["settled_input"],1000)


class ProfileTests(unittest.TestCase):
    def test_profile_pacing_never_reduces_original(self):
        for original in (2, 7):
            old = dict(min_request_interval_seconds=original, gap_after_response_seconds=original, other=1)
            new = t.ProfileNRPClient.bounded_config(old, t.DeploymentProfile())
            self.assertEqual(new["min_request_interval_seconds"], max(3, original))
            self.assertEqual(new["gap_after_response_seconds"], max(3, original))
            self.assertEqual(old["min_request_interval_seconds"], original)
            self.assertEqual(new["other"], 1)
    def test_profile_aggregate(self):
        p=t.DeploymentProfile()
        self.assertEqual(p.max_input_tokens+p.max_output_tokens+t.OLD_RESERVATION,45402)
        with self.assertRaises(ValueError): t.DeploymentProfile(max_input_tokens=20000)
    def test_actual_usage_bound_and_reasoning_subset(self):
        r={"response":response()["body"]}
        self.assertEqual(t.validate_receipt(r,100,8192),"stop")
        with self.assertRaises(t.TransportStopped): t.validate_receipt(r,5,8192)
        r["response"]["usage"]["completion_tokens_details"]["reasoning_tokens"]=21
        with self.assertRaises(t.TransportStopped): t.validate_receipt(r,100,8192)
    def test_template_turn_semantics_when_assets_available(self):
        candidates=[Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/continuous-memory-v1/assets'),
                    Path('/Users/haitianzhu/Projects/Research/runtime/continuous-memory-v1/assets')]
        assets=next((p for p in candidates if (p/'tokenizer.json').exists()),None)
        if assets is None:
            self.skipTest("Pinned tokenizer assets not present at known paths")
        try:
            estimator=t.MiniMaxTokenEstimator(assets/'tokenizer.json',assets/'chat_template.jinja',
             tokenizer_sha256='757622126525aeeb131756849d93298070ff3f0319c455ec8c5bb0f6b1cebbe8',
             template_sha256='893d908f7b5cc65fdde270dcae5ea1a99647c6a7ce572ae874a57b7160069566')
        except ImportError:
            self.skipTest("Use TB runtime with tokenizers and jinja2")
        thought='UNIQUE_PRIVATE_REASONING'
        history=[{'role':'user','content':'initial'},{'role':'assistant','content':'answer','reasoning_content':thought}]
        self.assertIn(thought,estimator.render(history))
        self.assertNotIn(thought,estimator.render(history+[{'role':'user','content':'new observation'}]))
        self.assertGreater(estimator.count(history),512)


if __name__ == '__main__':
    unittest.main(verbosity=2)

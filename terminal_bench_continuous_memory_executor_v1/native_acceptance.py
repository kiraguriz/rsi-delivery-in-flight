"""Two real Harbor/container lifecycles, deterministic fake HTTP, no NRP access."""
import asyncio
import copy
import json
import time
from pathlib import Path

from harbor.models.trial.config import TrialConfig, TaskConfig, AgentConfig, EnvironmentConfig, VerifierConfig
from harbor.trial.trial import Trial
from harbor.trial.hooks import TrialEvent
from .common import HERE, RUN_ROOT, save, claim
from .prepare import budget
from .run import configure_environment, archive
from .transport import DeploymentProfile, MiniMaxTokenEstimator, TransportBudget, SharedNRPTransport
from .test_transport import FixtureClient
from . import runtime


class NativeFixtureClient(FixtureClient):
    def _http_send(self, spec, timeout):
        self.sent.append(copy.deepcopy(spec))
        messages = spec["body"]["messages"]
        if len(messages) == 1:
            content = {"analysis": "Synthetic lifecycle check, not a benchmark solution.",
                       "plan": "Write and verify marker.",
                       "commands": [{"keystrokes": "printf 'fixture-ok\\n' > /tmp/research-smoke-marker; uname -m; python3 -c 'print(6*7)'\n",
                                     "duration": 1}], "task_complete": False}
        else:
            content = {"analysis": "Synthetic marker complete.", "plan": "Finish.",
                       "commands": [], "task_complete": True}
        return {"status": 200, "headers": {}, "body": {
            "model": "MiniMaxAI/MiniMax-M2.7",
            "choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(content), "reasoning_content": "synthetic-own-state"}}],
            "usage": {"prompt_tokens": self.estimator.count(messages)-512,
                      "completion_tokens": 80,
                      "total_tokens": self.estimator.count(messages)-512+80}}}


async def main():
    configure_environment()
    output = RUN_ROOT/"offline-native01"
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"task_manifest": json.loads((HERE/"TASK_MANIFEST.json").read_text()),
                "budget": budget(), "memory_payload_tokens_max": 2048}
    est = MiniMaxTokenEstimator(RUN_ROOT/"assets/tokenizer.json", RUN_ROOT/"assets/chat_template.jinja")
    client = NativeFixtureClient(output/"fake-private-state")
    client.estimator = est
    transport = SharedNRPTransport(DeploymentProfile(), output/"transport",
        budget=TransportBudget(max_calls=16, max_input_tokens=16*15360, max_output_tokens=16*8192,
                               deadline=time.monotonic()+3600),
        tokenizer=est, synthetic_client=client)
    ctx = runtime.Context(output, manifest, transport, synthetic=True)
    runtime.CURRENT = ctx
    run = manifest["task_manifest"]["runs"][0]
    rid = run["run_id"]
    ctx.learning_started[rid] = time.monotonic()
    results = []

    async def one(key, fixture):
        config = TrialConfig(task=TaskConfig(path=RUN_ROOT.parent/"fixtures"/fixture),
            trial_name="cm-native-"+fixture, trials_dir=output/"trials",
            agent=AgentConfig(import_path="terminal_bench_continuous_memory_executor_v1.agent:ContinuousTerminus",
                              model_name="minimax", kwargs={"position_id": key},
                              override_timeout_sec=1800, override_setup_timeout_sec=120),
            environment=EnvironmentConfig(type="docker", delete=True),
            verifier=VerifierConfig())
        trial = await Trial.create(config)
        async def hook(event):
            if event.event == TrialEvent.AGENT_START:
                ctx.deadlines[key] = time.monotonic()+1800
            if event.event == TrialEvent.AGENT_END:
                ctx.actor_ended(key)
            if event.event == TrialEvent.VERIFICATION_START:
                claim(output/"score_claims"/key)
        for event in TrialEvent:
            trial.add_hook(event, hook)
        result = await asyncio.wait_for(trial.run(), timeout=300)
        # Synthetic fixture reward is engineering evidence, not a research score.
        reward = result.verifier_result.rewards if result.verifier_result else None
        results.append({"key": key, "exception": result.exception_info.exception_type if result.exception_info else None,
                        "synthetic_rewards": reward, "actor_calls": ctx.actor_counts.get(key, 0),
                        "raw_public_events": len(ctx.public.get(key, []))})
        archive(output/"trials"/config.trial_name, RUN_ROOT/"offline-native-archives"/f"{key}.zip")

    try:
        await asyncio.gather(
            one(run["practice_position_ids"][0], "smoke-log-summary-date-ranges"),
            one(run["practice_position_ids"][1], "smoke-build-cython-ext"))
        passed = (not ctx.fatal and len(results) == 2 and all(
            r["exception"] is None and r["synthetic_rewards"] == {"reward": 1.0}
            and r["actor_calls"] >= 2 and r["raw_public_events"] >= 3 for r in results))
        save(HERE/"NATIVE_ACCEPTANCE.json", {"passed": passed, "results": results,
              "synthetic": True, "actual_NRP_calls": 0, "actual_formal_tasks": 0,
              "raw_mock_requests": len(client.sent), "ledger": transport.snapshot()})
        print(json.dumps({"passed": passed, "results": results}))
        if not passed:
            raise RuntimeError("Native lifecycle acceptance failed")
    finally:
        await transport.drain(timeout=10)
        transport.close()


if __name__ == "__main__":
    asyncio.run(main())

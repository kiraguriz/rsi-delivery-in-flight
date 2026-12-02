"""Trial runners: Harbor (live) and a deterministic mock (offline tests).

A runner executes one position and calls `hook(phase)` at the Harbor lifecycle
points ("start", "environment-start", "agent-start", "agent-end",
"verification-start", "end"). It returns {"exception_type", "verifier_present",
"reward", "trial_dir"}. The coordinator passes the reward on only for practice
positions (the v2 learning signal); evaluation rewards are read by the report
after the public labels are locked.
"""
from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path


class HarborRunner:
    """Live runner: one fresh Harbor trial per position (adapted from v1 run.py)."""

    def __init__(self, output: Path, task_root: Path, *, extra_instructions: str):
        self.output, self.task_root, self.extra = Path(output), Path(task_root), extra_instructions

    def trial_name(self, key):
        return "cmv211-" + key.lower().replace("_", "-")

    async def run(self, ctx, key, position, hook):
        from harbor.models.trial.config import TrialConfig, TaskConfig, AgentConfig, EnvironmentConfig, VerifierConfig
        from harbor.trial.trial import Trial
        from harbor.trial.hooks import TrialEvent
        from .common import save
        name = self.trial_name(key)
        config = TrialConfig(
            task=TaskConfig(path=self.task_root / position["task_id"]),
            trial_name=name, trials_dir=self.output / "trials",
            agent=AgentConfig(import_path="continuous_memory_executor_v2_1_1.agent:ContinuousTerminus",
                              model_name="minimax", kwargs={"position_id": key},
                              override_timeout_sec=1800, override_setup_timeout_sec=300),
            environment=EnvironmentConfig(type="docker", delete=True),
            verifier=VerifierConfig(),            # each task keeps its pinned native verifier deadline
            extra_instructions=[self.extra])
        save(self.output / "configs" / f"{key}.json", config.model_dump(mode="json"))
        trial = await Trial.create(config)

        async def on_event(event):
            hook(event.event.value)

        for event in TrialEvent:
            trial.add_hook(event, on_event)
        result = await asyncio.wait_for(trial.run(), timeout=4200)
        # Evaluation rewards remain in Harbor's result file until public evidence is locked.
        rewards = ((result.verifier_result.rewards or {})
                   if position["phase"] == "practice" and result.verifier_result is not None else {})
        return {"exception_type": result.exception_info.exception_type if result.exception_info else None,
                "verifier_present": result.verifier_result is not None,
                "reward": rewards.get("reward"), "trial_dir": self.output / "trials" / name}


class MockRunner:
    """Offline stand-in for Harbor that drives the real runtime, memory and transport.

    profiles: {task_id: {"calls": int, "tool_s": float, "verify_s": float,
                         "pass_p": float, "hint": str}}
    If an actor request carried a memory entry that mentions the task's hint, the
    mock task stops early and passes: a synthetic effect that only exercises the
    pipeline. It is not evidence about real agents.
    """

    def __init__(self, output: Path, profiles: dict, *, seed: int = 0):
        self.output, self.profiles, self.seed = Path(output), profiles, seed
        self.helped = {}

    async def run(self, ctx, key, position, hook):
        task = position["task_id"]
        p = self.profiles[task]
        rng = random.Random(f"{self.seed}:{position['seed']}:{key}")
        trial_dir = self.output / "trials" / ("mock-" + key.lower().replace("_", "-"))
        trial_dir.mkdir(parents=True, exist_ok=True)
        for phase in ("start", "environment-start", "agent-start"):
            hook(phase)
        ctx.public_event(key, "instruction", f"Public task {task}: produce the requested output.")
        helped, history, calls = False, [], 0
        try:
            for step in range(p["calls"]):
                await ctx.actor_call(key, history, f"Step {step} of {task}.")
                calls += 1
                sent = ctx.last_context.get(key, [{}])[-1].get("content", "")
                if p["hint"] in sent and "Public practice memory" in sent:
                    helped = True
                ctx.public_event(key, "action", json.dumps([{"keystrokes": f"{task}-tool --step {step}\n"}]))
                ctx.public_event(key, "observation",
                                 f"{task} step {step} output: {p['hint']} works for family {position['family']}")
                if helped:
                    break
                await asyncio.sleep(p["tool_s"])
            ctx.actor_stop[key] = "actor_returned"
        except Exception as exc:                      # runtime.TaskStop and transport stops
            ctx.actor_stop[key] = str(exc) or type(exc).__name__
        ctx.events.event("actor_end", position=key, reason=ctx.actor_stop[key], calls=calls)
        hook("agent-end")
        hook("verification-start")
        await asyncio.sleep(p["verify_s"])
        reward = 1 if helped or rng.random() < p["pass_p"] else 0
        self.helped[key] = helped
        (trial_dir / "result.json").write_text(json.dumps({
            "task_name": task, "trial_name": trial_dir.name,
            "verifier_result": {"rewards": {"reward": reward}}}))
        hook("end")
        return {"exception_type": None, "verifier_present": True, "reward": reward, "trial_dir": trial_dir}


def mock_model(body, attempt):
    """Synthetic model replies for the mock: actor, reflection, verification, technical gate.

    Reflection proposes one operation citing the newest observation it was shown;
    verification accepts every proposed operation. Returns an HTTP-like response.
    """
    content = body["messages"][-1]["content"]
    if content.startswith("Return exactly this JSON object"):
        reply = {"analysis": "synthetic compatibility check", "plan": "", "commands": [], "task_complete": True}
    elif content.startswith("This is synthetic public evidence only"):
        reply = {"operations": [], "checks": []}
    elif content.startswith("Audit an empty synthetic proposal"):
        reply = {"accepted_operations": [], "accepted_checks": [], "rejections": []}
    elif content.startswith("Continue from your own actual task context"):
        template = json.loads(content[content.rindex("\n{") + 1:])
        observations = [e for e in template["public_evidence"] if e["kind"] == "observation"
                        and "output:" in e["text"]]
        if not observations:
            reply = {"operations": [], "checks": []}
        else:
            e = observations[-1]
            hint = e["text"].split("output: ", 1)[1].split(" works", 1)[0]
            reply = {"operations": [{
                "op": "add", "claim_key": "hint-" + hint, "claim": f"{hint} works for this task family",
                "procedure": f"use {hint} first", "check": "the step output names it",
                "scope": {"families": template["scope"]["families"]},
                "evidence_refs": [e["id"]], "evidence_quotes": {e["id"]: e["text"][:40]},
                "tags": [hint]}], "checks": []}
    elif content.startswith("Independently audit"):
        proposal = json.loads(content[content.rindex("\n{") + 1:])["proposal"]
        reply = {"accepted_operations": list(range(len(proposal.get("operations", [])))),
                 "accepted_checks": [], "rejections": []}
    else:
        reply = {"analysis": "mock step", "plan": "", "commands": [], "task_complete": False}
    text = json.dumps(reply)
    return {"status": 200, "headers": {}, "body": {
        "model": "minimax-m2", "id": f"mock-{time.monotonic_ns()}",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60}}}

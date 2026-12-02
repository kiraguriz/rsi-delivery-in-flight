"""Scheduling, offline dry run, and the live entry (closed until LIVE_APPROVAL.json and FREEZE.json).

share_as_you_go_v1 (the gate) with the limits in settings.py: two groups at once in 8 containers,
8 API lanes under a 350,000-token admission budget, 32,768 input and 12,288 output per request.
The model is MiniMax-M3.1-Flash with reasoning_effort high, through screen2's model overrides.
Live runs start with three technical requests at the full output cap, bound each trial at
4,200 s, archive every trial directory, and read native scores only after the public mechanism
labels are locked.
"""
import argparse
import asyncio
import fcntl
import hashlib
import json
import random
import re
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from continuous_memory_executor_v2_1_1 import runtime as library_runtime
from continuous_memory_executor_v2_1_1.common import digest, save, utc
from continuous_memory_executor_v2_1_1.errors import TransportStopped
from continuous_memory_executor_v2_1_1.nrp_profile import MINIMAX_4_LANES, admission_config
from continuous_memory_executor_v2_1_1.scheduler import AdaptiveLanes, AdmissionCore
from continuous_memory_executor_v2_1_1.report import _result_reward
from continuous_memory_executor_v2_1_1.run import TECHNICAL_PROMPTS, archive, technical_gate
from continuous_memory_executor_v2_1_1.runners import mock_model
from continuous_memory_executor_v2_1_1.transport import ROLES, DeploymentProfile, SyntheticSender, TransportBudget
from nonsecurity_screen1.screen1 import ScreenTransport
from nonsecurity_screen2 import model
from . import settings
from .agent import ShareBackend, ShareTerminus
from .plan import HERE, PLAN, POSITION_WALL, execution_manifest, make_plan
from .report import finalize
from .runtime import ConfirmedSender, ShareContext

ROOT = HERE.parent
RUNTIME_ROOT = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1/share-as-you-go-v8")
SCOPE = "share_as_you_go_v8_once"


@dataclass(frozen=True)
class ShareProfile(DeploymentProfile):
    """The library profile with settings.py's limits; its 8,192 output ceiling was MiniMax-M2.7's."""
    max_input_tokens: int = settings.INPUT_CAP
    output_caps: dict = field(default_factory=lambda: dict(
        MINIMAX_4_LANES["max_tokens"], evaluation=settings.OUTPUT_CAP, technical=settings.TECHNICAL_OUTPUT))
    context_budget: int = settings.CONTEXT_BUDGET
    http_deadline_seconds: float = settings.HTTP_DEADLINE_SECONDS

    def __post_init__(self):
        if self.model != "minimax-m2":
            raise ValueError("Only the MiniMax profile is supported")
        if set(self.output_caps) != ROLES or any(type(v) is not int or not 1 <= v <= settings.OUTPUT_CAP
                                                for v in self.output_caps.values()):
            raise ValueError(f"Every role needs an output cap between 1 and {settings.OUTPUT_CAP}")
        if self.max_input_tokens + max(self.output_caps.values()) > self.context_budget:
            raise ValueError("One maximal request must fit the 35% context budget")
        if not 0 < self.http_deadline_seconds <= settings.HTTP_DEADLINE_SECONDS:
            raise ValueError(f"Request deadline must be bounded by {settings.HTTP_DEADLINE_SECONDS} seconds")


def share_profile():
    return ShareProfile()


class ShareAdmissionCore(AdmissionCore):
    """The library core without its unknown-outcome deadlock.

    The library keeps an unknown request's output cap in the time-ordered 60-second window as
    (inf, cap). _expire() only pops from the left, so once that entry reaches the front no later
    entry ever expires: every output token since the unknown keeps counting until the window
    total reaches 200,000 and no request is granted again (opus-gate3: unknown at 08:43:40Z, no
    grant after 09:43:30Z). Here the cap is held in a separate permanent counter instead, still
    counted in every window (as conservative as before), and the window itself keeps expiring.
    """

    def __init__(self, config, weights=None):
        super().__init__(config, weights)
        self.unknown_output = 0

    def release_unknown(self, wid):
        permit = self.inflight.pop(wid)
        self.external += permit["footprint"]
        self.unknown_output += permit["cap"]
        self.stats["unknown"] += 1

    def output_in_window(self, now):
        return super().output_in_window(now) + self.unknown_output


def build_admission(profile=MINIMAX_4_LANES, **adaptive):
    """nrp_profile.build_admission with ShareAdmissionCore; the shared adapter calls it by this name."""
    core = ShareAdmissionCore(admission_config(profile))
    controller = AdaptiveLanes(core, ceiling=profile["lanes"], floor=profile["lanes_floor"], **adaptive)
    return core, controller


def share_admission():
    return build_admission(settings.ADMISSION_PROFILE)


class ShareTransport(ScreenTransport):
    """screen1's unknown handling, with the retained-lane ceiling taken from settings.LANES."""

    def _stop(self, request_key, record, *, reason, phase, unknown, on_result, receipt=None, notify=True):
        if not unknown:
            return super()._stop(request_key, record, reason=reason, phase=phase, unknown=unknown,
                                 on_result=on_result, receipt=receipt, notify=notify)
        record["phase"] = phase
        count = len(self.unknown_keys)
        # An unknown remote request keeps its full footprint and a lane.
        ceiling = max(1, settings.LANES - count)
        self.controller.ceiling = min(self.controller.ceiling, ceiling)
        self.controller.floor = min(self.controller.floor, ceiling)
        self.core.set_lanes(min(self.core.lanes, ceiling))
        self._note_lanes("unknown_reservation_retained")
        if count >= 3 or record["role"] == "technical":
            self.budget.poisoned = self.budget.poisoned or "screen_unknown_limit"
        self._event("stopped", request_key=request_key, request_id=record["request_id"], reason=reason,
                    outcome_unknown=True, phase=phase, actual_usage=record["actual_usage"],
                    stop_reason=self.budget.poisoned, unknown_count=count,
                    commitment_retained=record["input_upper"] + record["output_cap"])
        if on_result and notify:
            on_result(request_key, {"outcome": phase, "outcome_unknown": True,
                                    "request_id": record["request_id"], "receipt": receipt})
        return TransportStopped(reason, outcome_unknown=True, receipt=receipt)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class OfflineEstimator:
    """Explicit stand-in, not the frozen MiniMax tokenizer. Four characters per token."""
    provenance = {"method": "synthetic_ceil_characters_divided_by_four"}
    tokenizer = SimpleNamespace(encode=lambda text, **kw: SimpleNamespace(ids=range((len(text) + 3) // 4)))

    def count(self, messages):
        return (len(json.dumps(messages, ensure_ascii=False)) + 3) // 4 + 32


def fake_model(body, attempt):
    """Independent seeded probabilities; every emitted command is only simulated."""
    rng = random.Random(body["seed"])
    prompt = body["messages"][-1]["content"]
    match = re.search(r"OFFLINE replica=(\d+) step=(\d+)", prompt)
    replica, step = map(int, match.groups())
    commands = []
    # Synthetic command/path adoption exercises the public behavioral counter.
    notes = prompt.split("\n\n[TEAM NOTES]", 1)
    paths = re.findall(r"/tmp/team-\d+\.txt", notes[1]) if len(notes) == 2 else []
    if paths:
        commands.append({"keystrokes": f"cat {paths[0]}\n", "duration_sec": 0})
    commands.append({"keystrokes": f"echo replica-{replica}-step-{step}\n", "duration_sec": 0})
    if rng.random() < .75:
        kind = rng.choice(["fact", "tried", "idea"])
        commands.append({"keystrokes": f'share {kind} "try `cat /tmp/team-{replica}.txt`"', "duration_sec": 0})
    if rng.random() < .25:
        commands.append({"keystrokes": 'echo prefix; share fact "not at the start"\n', "duration_sec": 0})
    if rng.random() < .25:
        commands.append({"keystrokes": 'share idea "' + "x" * 380 + '"', "duration_sec": 0})
    if rng.random() < .25:
        commands.extend({"keystrokes": f'share tried "extra {i}: package numpy"', "duration_sec": 0}
                        for i in range(3))
    if rng.random() < .15:
        commands.append({"keystrokes": 'share idea "impossible is an unverified judgment"', "duration_sec": 0})
    reply = json.dumps({"analysis": "synthetic fixture", "plan": "", "commands": commands,
                        "task_complete": step >= replica + 2})
    usage = {"prompt_tokens": OfflineEstimator().count(body["messages"]),
             "completion_tokens": (len(reply) + 3) // 4, "prompt_tokens_details": {"cached_tokens": 0}}
    usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    return {"status": 200, "headers": {}, "body": {
        "id": f"offline-{body['seed']}", "model": model.MODEL_ID,
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": reply}}],
        "usage": usage}}


def synthetic_handler(body, attempt):
    """A request must carry the M3.1-Flash settings; technical prompts get screen2's mock replies."""
    if body.get("model") != model.ALIAS or body.get("chat_template_kwargs") != {
            "reasoning_effort": model.REASONING_EFFORT}:
        return {"status": 400, "headers": {}, "body": {"error": "synthetic: request lacks the M3.1-Flash settings"}}
    if body["messages"][-1]["content"] in TECHNICAL_PROMPTS:
        response = mock_model(body, attempt)
        response["body"]["model"] = model.MODEL_ID
        return response
    return fake_model(body, attempt)


class FakeSession:
    """No shell, filesystem, subprocess, tmux, Docker or grading."""
    def __init__(self):
        self.commands, self.pending = [], []

    async def send_keys(self, keys, **kwargs):
        self.commands.append(keys)
        self.pending.append("synthetic output: " + keys.strip())

    async def get_incremental_output(self):
        result = "\n".join(self.pending)
        self.pending.clear()
        return result


class FakeRunner:
    def __init__(self, output, instruction):
        self.output, self.instruction = Path(output), instruction

    async def run(self, ctx, key, position, ready):
        # Construct only the adapter surface used by commands. No Harbor lifecycle.
        adapter = object.__new__(ShareTerminus)
        adapter.key = key
        adapter._timeout_template = "timeout {timeout_sec}: {command}\n{terminal_state}"
        backend, session, history = ShareBackend(ctx, key), FakeSession(), []
        await ready()
        ctx.public_event(key, "instruction", self.instruction)
        observation = ""
        try:
            for step in range(1, settings.ACTOR_CALLS_MAX + 1):
                prompt = ((self.instruction + "\n\n") if step == 1 else "")
                prompt += f"OFFLINE replica={position['replicate']} step={step}\n{observation}"
                response = await backend.call(prompt, history)
                # Only unaugmented prompt enters history, just as Harbor Chat does.
                history.extend([{"role": "user", "content": prompt},
                                {"role": "assistant", "content": response.content}])
                parsed = library_runtime.json_object(response.content)
                commands = [SimpleNamespace(**c) for c in parsed["commands"]]
                _, observation = await adapter._execute_commands(commands, session)
                if parsed.get("task_complete"):
                    break
                await asyncio.sleep(.003 * position["replicate"])
            ctx.actor_stop[key] = "actor_returned"
        except library_runtime.TaskStop as exc:
            ctx.actor_stop[key] = str(exc)
        finally:
            ctx.actor_ended(key)
        # Fixture only: no native verifier, test, solution or reward API is used.
        save(self.output / "outcomes" / f"{key}.json",
             {"synthetic": True, "reward": int(random.Random(position["seed"]).random() < .5)})


class ShareHarborRunner:
    """Prepared adapter integration, not reachable from the closed live CLI."""
    def __init__(self, output, task_root, instruction):
        self.output, self.task_root, self.instruction = Path(output), Path(task_root), instruction

    def config(self, key, position):
        from harbor.models.trial.config import TrialConfig, TaskConfig, AgentConfig, EnvironmentConfig, VerifierConfig
        return TrialConfig(task=TaskConfig(path=self.task_root / position["task_id"]),
            trial_name="sayg8-" + key, trials_dir=self.output / "trials",
            agent=AgentConfig(import_path="share_as_you_go_v8.agent:ShareTerminus", model_name="minimax",
                              kwargs={"position_id": key}, override_timeout_sec=settings.ACTOR_SECONDS,
                              override_setup_timeout_sec=300),
            environment=EnvironmentConfig(type="docker", delete=True), verifier=VerifierConfig(),
            extra_instructions=[self.instruction])

    async def run(self, ctx, key, position, ready):
        from harbor.trial.trial import Trial
        from harbor.trial.hooks import TrialEvent
        config = self.config(key, position)
        save(self.output / "configs" / f"{key}.json", config.model_dump(mode="json"))
        trial = await Trial.create(config)

        async def hook(event):
            phase = event.event.value
            if phase == "agent-start":
                await ready()
            elif phase == "agent-end":
                ctx.actor_ended(key)
        for event in TrialEvent:
            trial.add_hook(event, hook)
        try:
            result = await asyncio.wait_for(trial.run(), timeout=POSITION_WALL)
        finally:
            # Preserve the trial as screen1 does; its score stays inside until the public lock.
            directory = self.output / "trials" / config.trial_name
            if directory.exists():
                archive(directory, self.output / "archives" / f"{key}.zip")
        # No score access here. Infrastructure incomplete means unknown, never failure.
        if (result.exception_info and result.exception_info.exception_type != "AgentTimeoutError") or result.verifier_result is None:
            raise RuntimeError("native lifecycle incomplete")


class Coordinator:
    def __init__(self, output, manifest, transport, runner, *, synthetic=False):
        self.output, self.manifest, self.transport, self.runner = Path(output), manifest, transport, runner
        self.ctx = ShareContext(output, manifest, transport, synthetic=synthetic)
        self.synthetic = synthetic
        self.state = {"complete": False, "positions": {
            p["position_id"]: {"status": "pending"} for p in manifest["task_manifest"]["positions"]}, "groups": {}}

    def status(self, stage=None):
        """Running snapshot for monitors and the launch shell; it never contains scores."""
        if stage:
            self.state["stage"] = stage
        self.state.update(fatal=self.ctx.fatal, terminal_positions=sum(
            e["status"] in {"finished", "interrupted_unknown"} for e in self.state["positions"].values()))
        save(self.output / "STATUS.json", self.state)

    async def group(self, group):
        gid, keys = group["group_id"], group["position_ids"]
        start = time.monotonic()
        self.state["groups"][gid] = {"started_at": start}
        self.ctx.events.event("group_started", group_id=gid)
        workers = 1 if group["arm"] == "serial" else settings.TEAM
        queue = asyncio.Queue()
        for key in keys:
            queue.put_nowait(key)
        barrier = asyncio.Barrier(min(workers, len(keys))) if workers > 1 else None
        shared_start = {}

        async def one(key, first):
            entry = self.state["positions"][key]
            entry.update(status="started", environment_started_at=time.monotonic())

            async def ready():
                if first and barrier:
                    await barrier.wait()
                if first:
                    started = shared_start.setdefault("at", time.monotonic())
                else:
                    started = time.monotonic()
                entry["started_at"] = started
                self.ctx.deadlines[key] = started + settings.ACTOR_SECONDS
                self.ctx.events.event("position_started", group_id=gid, position=key, started_at=started)
            try:
                await self.runner.run(self.ctx, key, self.ctx.positions[key], ready)
                entry["status"] = "interrupted_unknown" if self.transport.position_unknown(key) or self.ctx.fatal else "finished"
            except BaseException as exc:
                entry.update(status="interrupted_unknown", error=type(exc).__name__)
                self.ctx.actor_stop[key] = type(exc).__name__
                self.ctx.fail("trial_infrastructure_error", exc)
                if barrier:
                    await barrier.abort()
                raise
            finally:
                self.ctx.actor_ended(key)
                entry.update(ended_at=time.monotonic(), reason=self.ctx.actor_stop.get(key, "unknown"))
                self.status()
                self.ctx.events.event("position_ended", group_id=gid, position=key, **entry)

        async def worker():
            first = True
            while not queue.empty() and not self.ctx.fatal and not self.transport.budget.poisoned:
                await one(queue.get_nowait(), first)
                first = False
        tasks = [asyncio.create_task(worker()) for _ in range(min(workers, len(keys)))]
        try:
            await asyncio.wait_for(asyncio.gather(*tasks), timeout=self.manifest["budget"]["group_wall_seconds"])
        finally:
            # Stop queued work after infrastructure trouble; transport shields issued requests.
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.state["groups"][gid]["ended_at"] = time.monotonic()
            self.ctx.events.event("group_ended", group_id=gid)

    STOP_POLL_SECONDS = 2.0

    async def stop_watch(self):
        """The launch shell's cooperative stop: no new request or position, then the normal lock and report."""
        path = self.output / "STOP_REQUEST.json"
        while not self.ctx.fatal:
            if path.exists():
                try:
                    reason = json.loads(path.read_text()).get("reason", "unspecified")
                except (OSError, ValueError):
                    reason = "unreadable_request"
                self.ctx.fail("supervisor_stop_requested:" + str(reason))
                return
            await asyncio.sleep(self.STOP_POLL_SECONDS)

    async def execute(self):
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.ctx.fail, "signal_" + sig.name.lower())
        watcher = asyncio.create_task(self.stop_watch())
        previous = library_runtime.CURRENT
        library_runtime.CURRENT = self.ctx
        save(self.output / "MANIFEST.json", self.manifest)
        self.ctx.events.event("plan_bound", manifest_sha256=digest(self.manifest))
        try:
            # screen2's three technical requests: a changed model stops before any environment starts.
            self.status("technical")
            await technical_gate(self.transport, self.output)
            self.status("groups")
            # At most GROUPS_IN_PARALLEL groups at once, never two of the same task: arms share
            # paired seeds, so same-task groups send identical bodies. Each task keeps its ABCCBA
            # order; the next group comes from the free task with the most groups left.
            pending, running = list(self.manifest["task_manifest"]["groups"]), {}
            while pending or running:
                while len(running) < settings.GROUPS_IN_PARALLEL and not (self.ctx.fatal or self.transport.budget.poisoned):
                    busy = set(running.values())
                    left = {}
                    for g in pending:
                        left[g["task_id"]] = left.get(g["task_id"], 0) + 1
                    free = [g for g in pending if g["task_id"] not in busy]
                    if not free:
                        break
                    task_id = max(dict.fromkeys(g["task_id"] for g in free), key=lambda t: left[t])
                    group = next(g for g in pending if g["task_id"] == task_id)
                    pending.remove(group)
                    running[asyncio.create_task(self.group(group))] = task_id
                if not running:
                    break
                done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    running.pop(task)
                    if task.exception() is not None:
                        self.ctx.fail("controller_exception", task.exception())
        except Exception as exc:
            self.ctx.fail("controller_exception", exc)
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
            # Never cancel an issued model request to move to another group.
            await self.transport.drain()
            library_runtime.CURRENT = previous
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.remove_signal_handler(sig)
        self.state["complete"] = not self.ctx.fatal and all(
            e["status"] in {"finished", "interrupted_unknown"} for e in self.state["positions"].values())
        self.status("reporting")
        # Finalization also supports unstarted groups after a stop.
        now = time.monotonic()
        for group in self.manifest["task_manifest"]["groups"]:
            self.state["groups"].setdefault(group["group_id"], {"started_at": now, "ended_at": now})
        read_score = None if self.synthetic else (
            lambda key: _result_reward(self.output, key, self.state["positions"][key]))
        report = finalize(self.output, self.manifest, self.state, self.transport.snapshot(),
                          synthetic=self.synthetic, read_score=read_score)
        self.status("complete" if self.state["complete"] else "stopped_requires_review")
        return report


def transport_budget(manifest):
    b = manifest["budget"]
    return TransportBudget(max_calls=b["model_calls_max"], max_input_tokens=b["input_tokens_reserved_max"],
        max_output_tokens=b["output_tokens_reserved_max"], deadline=time.monotonic() + b["overall_wall_seconds"],
        role_call_caps=b["role_call_caps"])


def build_synthetic(output, manifest, handler=synthetic_handler):
    model.apply()
    sender = ConfirmedSender(SyntheticSender(handler, delay=.002))
    core, controller = share_admission()
    transport = ShareTransport(share_profile(), Path(output) / "transport", budget=transport_budget(manifest),
                               tokenizer=OfflineEstimator(), sender=sender, admission_core=core, controller=controller)
    return transport, FakeRunner(output, manifest["task_manifest"]["instruction_suffix"])


# ---------------------------------------------------------------- live (closed until approval)

def freeze_manifest(runtime_root):
    """Everything a live gate run depends on (task tests are hashed as opaque bytes)."""
    runtime_root = Path(runtime_root)
    tasks = json.loads(PLAN.read_text())["tasks"]
    s1, s2 = ROOT / "nonsecurity_screen1", ROOT / "nonsecurity_screen2"
    v211, v1 = ROOT / "continuous_memory_executor_v2_1_1", ROOT / "terminal_bench_continuous_memory_executor_v1"
    files = sorted({*HERE.glob("*.py"), *HERE.glob("tests/*.py"), *HERE.glob("plans/*.json"),
                    s1 / "__init__.py", s1 / "screen1.py", s1 / "agent.py", s2 / "__init__.py", s2 / "model.py",
                    *v211.glob("*.py"), v1 / "prompts.py", v1 / "post_run_repairs/native_setup_v1/native_setup_patch.py",
                    ROOT / "nrp_api_v1/nrp_client.py", ROOT / "screening_plan_20261024/SCREENING_CANDIDATES.json",
                    *(p for p in (runtime_root / "assets").rglob("*") if p.is_file()),
                    *(p for t in tasks for p in (runtime_root / "tasks" / t).rglob("*") if p.is_file())})
    return {"utc": utc(), "files": {str(p): sha(p) for p in files}}


def build_live(output, manifest, approval_path=None, *, containers=settings.CONTAINERS):
    """Refuses without an approval bound to this plan, model, freeze, runtime root and output."""
    approval_path = Path(approval_path or HERE / "LIVE_APPROVAL.json")
    if not approval_path.is_file():
        raise SystemExit("Live run refused: no LIVE_APPROVAL.json (written only after the user authorizes the gate)")
    approval = json.loads(approval_path.read_text())
    fields = ("authorized", "scope", "output", "containers", "execution_manifest_sha256", "freeze_sha256",
              "runtime_root", "tokenizer_sha256", "template_sha256", "native_setup_bundle",
              "native_setup_bundle_sha256", "model_id", "model_alias", "reasoning_effort", "hf_revision")
    missing = [k for k in fields if k not in approval]
    if missing:
        raise SystemExit("Live run refused: approval lacks " + ", ".join(missing))
    if approval["authorized"] is not True or approval["scope"] != SCOPE:
        raise SystemExit("Live run refused: exact human authorization for the gate required")
    if (approval["model_id"], approval["model_alias"], approval["reasoning_effort"], approval["hf_revision"]) != (
            model.MODEL_ID, model.ALIAS, model.REASONING_EFFORT, model.HF_REVISION):
        raise SystemExit("Live run refused: approved model settings differ from screen2's model.py")
    if containers != settings.CONTAINERS or approval["containers"] != containers:
        raise SystemExit(f"Live run refused: the run is bound to {settings.CONTAINERS} containers")
    if Path(approval["output"]).resolve() != Path(output).resolve():
        raise SystemExit("Live run refused: output does not match approval")
    if approval["execution_manifest_sha256"] != digest(manifest):
        raise SystemExit("Live run refused: plan, model or budget changed")
    freeze_path = HERE / "FREEZE.json"
    if not freeze_path.is_file() or sha(freeze_path) != approval["freeze_sha256"]:
        raise SystemExit("Live run refused: FREEZE.json missing or not the approved one")
    for path, expected in json.loads(freeze_path.read_text())["files"].items():
        if not Path(path).is_file() or sha(path) != expected:
            raise SystemExit("Live run refused: frozen file changed: " + path)
    if (HERE / "LIVE_START_CLAIM.json").exists() or (Path(output) / "STATUS.json").exists():
        raise SystemExit("Live run refused: the one-shot claim is used or the output is not fresh")
    # Only now touch the launch guard, credentials gate, environment and Harbor.
    from continuous_memory_executor_v2_1_1.common import claim
    from continuous_memory_executor_v2_1_1.launch_guard import preflight
    from continuous_memory_executor_v2_1_1.nrp_profile import load_carryover
    from continuous_memory_executor_v2_1_1.run import configure_environment
    from continuous_memory_executor_v2_1_1.transport import NRPSender
    from terminal_bench_continuous_memory_executor_v1.post_run_repairs.native_setup_v1.native_setup_patch import (
        install_native_setup_patch)
    checks = preflight()
    if not checks["ok"]:
        raise SystemExit("Live run refused by preflight: " + json.dumps(checks))
    claim(HERE / "LIVE_START_CLAIM.json", {"output": str(Path(output).resolve()),
                                           "execution_manifest_sha256": digest(manifest)})
    root = Path(approval["runtime_root"])
    configure_environment(root.parent)
    model.apply()
    install_native_setup_patch(approval["native_setup_bundle"],
                               expected_manifest_sha256=approval["native_setup_bundle_sha256"])
    estimator = model.Estimator(root / "assets/model/tokenizer.json", root / "assets/model/chat_template.jinja",
                                tokenizer_sha256=approval["tokenizer_sha256"],
                                template_sha256=approval["template_sha256"], margin=512)
    core, controller = share_admission()
    transport = ShareTransport(share_profile(), Path(output) / "transport", budget=transport_budget(manifest),
                                tokenizer=estimator, sender=ConfirmedSender(NRPSender()), admission_core=core,
                                controller=controller, ledger=load_carryover())
    return transport, ShareHarborRunner(output, root / "tasks", manifest["task_manifest"]["instruction_suffix"])


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true", help="write the plan for the user's gate tasks")
    mode.add_argument("--synthetic", action="store_true", help="fake model and fake terminal; no network")
    mode.add_argument("--live", action="store_true", help="NRP and Harbor; needs LIVE_APPROVAL.json and FREEZE.json")
    mode.add_argument("--freeze", metavar="RUNTIME_ROOT", help="write FREEZE.json (never replaced)")
    parser.add_argument("--tasks", nargs="+", help="offline only: other 2 or 3 screened tasks")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.prepare:
        if (HERE / "FREEZE.json").exists() or (HERE / "LIVE_START_CLAIM.json").exists():
            raise SystemExit("Frozen or claimed gate: preparation cannot overwrite inputs")
        save(PLAN, make_plan(args.tasks))
        return
    if args.freeze:
        if (HERE / "FREEZE.json").exists():
            raise SystemExit("FREEZE.json already exists; never replace it")
        save(HERE / "FREEZE.json", freeze_manifest(args.freeze))
        print(sha(HERE / "FREEZE.json"))
        return
    if args.live:
        if args.tasks is not None or args.output is None:
            raise SystemExit("Live runs use the saved plan and an explicit --output")
        output = args.output
    else:
        output = (args.output or HERE / "dry_run").resolve()
        if output.is_relative_to(Path("/Volumes/Apple")):
            raise SystemExit("Offline output must not be under /Volumes/Apple")
        if output.exists() and any(output.iterdir()):
            raise SystemExit("Use a fresh output directory; never overwrite a run")
    manifest = execution_manifest(json.loads(PLAN.read_text()) if args.tasks is None else make_plan(args.tasks))
    output.mkdir(parents=True, exist_ok=True)
    with (output / "RUN.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        transport, runner = build_live(output, manifest) if args.live else build_synthetic(output, manifest)
        try:
            coordinator = Coordinator(output, manifest, transport, runner, synthetic=not args.live)
            report = asyncio.run(coordinator.execute())
            print(json.dumps({"complete": coordinator.state["complete"], "fatal": coordinator.ctx.fatal,
                              "groups": len(report["groups"]),
                              "positions": sum(len(g["positions"]) for g in report["groups"]),
                              "requests": sum(g["requests_sent"] for g in report["groups"])}, ensure_ascii=False))
        finally:
            transport.close()
    if not coordinator.state["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""No-note screening of 12 non-security Terminal-Bench tasks, 3 runs each (36 environments).

Plan and rules: screening_plan_20261024/README.zh-CN.md. The v2.1.1 runner
(continuous_memory_executor_v2_1_1) is used as a library; none of its files change. The
task-independent parts of the step-1 runner are copied here so this package does not
depend on the archived step-1/step-2 folders:
  * campaign01's actor settings: 8,192 output tokens, its exact instruction text,
    32 responses, 1,800 s per run;
  * a remote unknown affects only its own position; a third unknown stops the batch;
  * public files are locked before any score is read.
Every position is a no-note run; nothing is learned or shared. The report classifies
each task by its successes out of 3.

Offline:  python3 -B -m nonsecurity_screen1.screen1 --prepare
          python3 -B -m nonsecurity_screen1.screen1 --synthetic --output <dir>
Live:     refused unless LIVE_APPROVAL.json and FREEZE.json exist (written only after
          the user authorizes the screening run).
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import fcntl
import hashlib
import json
import random
import time
import tomllib
import traceback
from pathlib import Path

from continuous_memory_executor_v2_1_1 import runtime
from continuous_memory_executor_v2_1_1.common import claim, digest, save, utc
from continuous_memory_executor_v2_1_1.errors import TransportStopped
from continuous_memory_executor_v2_1_1.nrp_profile import MINIMAX_4_LANES
from continuous_memory_executor_v2_1_1.report import _result_reward, lock_public
from continuous_memory_executor_v2_1_1.run import TERMINAL, Coordinator, archive, technical_gate
from continuous_memory_executor_v2_1_1.runners import HarborRunner, MockRunner, mock_model
from continuous_memory_executor_v2_1_1.transport import LaneTransport

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                                   # 10_rsiagent_self_improvement
V1 = ROOT / "terminal_bench_continuous_memory_executor_v1"
V211 = ROOT / "continuous_memory_executor_v2_1_1"
CANDIDATES = ROOT / "screening_plan_20261024" / "SCREENING_CANDIDATES.json"
META = ROOT / "terminal_bench_migration_study_20261019" / "sources" / "task_metadata"
PLAN = HERE / "plans" / "TASK_MANIFEST_screen1.json"
RUNS_PER_TASK = 3
MASTER = 20261025
EVALUATION_OUTPUT_CAP = 8192
WALL_SECONDS = 21600                  # six hours of work; cleanup is separate


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def campaign01_instruction():
    """campaign01's exact instruction suffix, read without importing the v1 package."""
    tree = ast.parse((V1 / "prompts.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "COMMON" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("campaign01 COMMON instruction not found")


def make_plan():
    chosen = [r["task"] for r in json.loads(CANDIDATES.read_text())["chosen"]]
    tasks, positions = {}, []
    for task in chosen:
        meta = tomllib.loads((META / task / "task.toml").read_text())
        tasks[task] = {"task_id": task, "category": meta["metadata"]["category"],
                       "difficulty": meta["metadata"]["difficulty"], "environment": meta["environment"],
                       "opportunity_families": [], "task_toml_sha256": sha(META / task / "task.toml")}
        for rep in range(1, RUNS_PER_TASK + 1):
            seed = int.from_bytes(hashlib.sha256(f"{MASTER}:{task}:{rep}".encode()).digest()[:4], "big") & 0x7fffffff
            positions.append({"position_id": f"{task}_none_{rep}", "run_id": "screen1", "phase": "evaluation",
                              "arm": "none", "task_id": task, "replicate": rep, "seed": seed, "family": ""})
    order = [p["position_id"] for p in positions]
    random.Random(MASTER).shuffle(order)
    return {"schema_version": "nonsecurity-screen1/1", "plan": "screen1", "master_seed": MASTER,
            "benchmark": "Terminal-Bench 2.0", "task_commit": "69671fbaac6d67a7ef0dfec016cc38a64ef7a77c",
            "tasks": tasks, "positions": positions, "order": order, "runs": [], "blocks": [],
            "instruction_suffix": campaign01_instruction(),
            "candidates": {"path": str(CANDIDATES.relative_to(ROOT)), "sha256": sha(CANDIDATES)},
            "execution": {"workers_per_stream": 4, "streams_in_parallel": 1, "actor_calls_max": 32,
                          "actor_timeout_override_s": 1800, "evaluation_output_cap": EVALUATION_OUTPUT_CAP},
            "counts": {"tasks": len(tasks), "runs_per_task": RUNS_PER_TASK, "new_environments": len(positions)}}


def screen_profile():
    from continuous_memory_executor_v2_1_1.transport import DeploymentProfile
    return DeploymentProfile(output_caps=dict(MINIMAX_4_LANES["max_tokens"], evaluation=EVALUATION_OUTPUT_CAP))


def execution_manifest(tm):
    calls = {"actor": 0, "evaluation": 32 * len(tm["positions"]), "reflection": 0, "verification": 0, "technical": 3}
    caps = screen_profile().output_caps
    return {"task_manifest": tm, "outcome_signal": False, "memory_payload_tokens_max": 2048, "trial_capacity": 2,
            "budget": {"role_call_caps": calls, "model_calls_max": sum(calls.values()),
                       "input_tokens_reserved_max": 15360 * sum(calls.values()),
                       "output_tokens_reserved_max": sum(n * caps[r] for r, n in calls.items()),
                       "overall_wall_seconds": WALL_SECONDS}}


def classify(results):
    """results: 'success' | 'failure' | 'unknown' for one task's runs."""
    known = [r for r in results if r != "unknown"]
    wins = known.count("success")
    if len(known) < RUNS_PER_TASK:
        return "inconclusive"
    return "too_hard" if wins == 0 else "too_easy" if wins == RUNS_PER_TASK else "headroom"


class ScreenTransport(LaneTransport):
    """Keep the original classification and retries; isolate the first two remote unknowns."""

    @property
    def unknown_keys(self):
        return {k for k, r in self.budget.records.items() if r["phase"] == "unknown"}

    def position_unknown(self, key):
        return any(k.startswith(key + ":") for k in self.unknown_keys)

    def _stop(self, request_key, record, *, reason, phase, unknown, on_result, receipt=None, notify=True):
        if not unknown:
            return super()._stop(request_key, record, reason=reason, phase=phase, unknown=unknown,
                                 on_result=on_result, receipt=receipt, notify=notify)
        record["phase"] = phase
        count = len(self.unknown_keys)
        # An unknown remote request keeps its full footprint and a lane.
        ceiling = max(1, 4 - count)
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

    def snapshot(self):
        snap = super().snapshot()
        snap.update(unknown_requests=len(self.unknown_keys), inflight=len(self.core.inflight))
        return snap


class ScreenContext(runtime.Context):
    """No memory or notes; a position with an unknown request is not replayed."""

    async def actor_call(self, key, history, prompt):
        if self.transport.position_unknown(key):
            raise runtime.TaskStop("position_interrupted_unknown_no_replay")
        return await super().actor_call(key, history, prompt)

    def fail(self, reason, exc=None):
        if (reason == "transport_stopped" and isinstance(exc, TransportStopped)
                and exc.outcome_unknown and not self.transport.budget.poisoned):
            self.events.event("position_transport_unknown", unknown_count=len(self.transport.unknown_keys))
            return
        super().fail(reason, exc)


class ScreenCoordinator(Coordinator):
    """The technical gate, then the 36 positions in their fixed order, then the screening report."""

    def __init__(self, output, manifest, transport, runner, *, containers=4, synthetic=False):
        super().__init__(output, manifest, transport, runner, containers=containers, synthetic=synthetic,
                         drain_seconds=620)
        self.ctx = ScreenContext(self.output, manifest, transport, synthetic=synthetic)
        runtime.CURRENT = self.ctx

    async def ticker(self):
        while not self.stopping:
            stop = self.output / "STOP_REQUEST.json"
            if stop.exists():
                self.ctx.fail("supervisor_stop:" + json.loads(stop.read_text())["reason"])
            self.status()
            await asyncio.sleep(5)

    async def one(self, key):
        entry = self.state["positions"][key]
        if entry["status"] != "pending" or self.ctx.fatal:
            return
        position = self.ctx.positions[key]
        claim(self.output / "claims" / "environment" / key, {"position": position})
        entry.update(status="creating", started_utc=utc())
        self.status()
        result = {}
        try:
            async with self.containers:
                result = await self.runner.run(self.ctx, key, position, self.hook(key))
            exception_type = result.get("exception_type")
            entry.update(exception_type=exception_type,
                         native_score_record_present=bool(result.get("verifier_present")))
            if exception_type not in {None, "AgentTimeoutError"} or not result.get("verifier_present"):
                raise RuntimeError("Native lifecycle incomplete: " + str(exception_type))
            if self.transport.position_unknown(key):
                entry.update(status="interrupted_unknown", reason="request_outcome_unknown", ended_utc=utc())
            else:
                if self.ctx.fatal:
                    raise RuntimeError("global stop during trial: " + self.ctx.fatal)
                entry.update(status="finished", ended_utc=utc())
        except BaseException as exc:
            entry.update(status="interrupted_unknown", error=type(exc).__name__, ended_utc=utc())
            self.ctx.events.event("trial_exception", position=key, error=type(exc).__name__, detail=str(exc))
            # Only a classified remote unknown is position-local; infrastructure errors stop the batch.
            self.ctx.fail("trial_infrastructure_error", exc)
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            directory = result.get("trial_dir")
            if directory and Path(directory).exists():
                try:
                    archive(directory, self.output / "archives" / f"{key}.zip")
                    entry["archive_verified"] = True
                except Exception as exc:
                    self.ctx.fail("archive_failure", exc)
            self.status()

    async def execute(self):
        ticker = asyncio.create_task(self.ticker())
        try:
            await technical_gate(self.transport, self.output)
            self.status("screen_positions")
            await self.pool(self.tm["order"], self.container_count)
        except asyncio.CancelledError:
            self.ctx.fail("screen_controller_cancelled_or_deadline")
            raise
        except Exception as exc:
            self.ctx.fail("screen_controller_exception", exc)
            save(self.output / "CONTROLLER_ERROR.json", {"utc": utc(), "error": type(exc).__name__,
                                                        "traceback": traceback.format_exc()})
        finally:
            self.stopping = True
            ticker.cancel()
            await asyncio.gather(ticker, return_exceptions=True)
            self.status("draining")
            if not await self.transport.drain(timeout=self.drain_seconds):
                self.ctx.fail("screen_drain_deadline_unknown")
                pending = list(self.transport.background)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
            self.status("reporting")
            finalize_screen(self.output, self.manifest, self.state, self.transport.snapshot(),
                            synthetic=self.ctx.synthetic)
            self.state["complete"] = not self.ctx.fatal and all(
                s["status"] in TERMINAL for s in self.state["positions"].values())
            self.status("complete" if self.state["complete"] else "stopped_requires_review")


class ScreenHarborRunner(HarborRunner):
    """HarborRunner with this package's adapter (8,192-token limit) and trial names."""

    def trial_name(self, key):
        return "screen1-" + key.lower().replace("_", "-")

    async def run(self, ctx, key, position, hook):
        from harbor.models.trial.config import TrialConfig, TaskConfig, AgentConfig, EnvironmentConfig, VerifierConfig
        from harbor.trial.trial import Trial
        from harbor.trial.hooks import TrialEvent
        name = self.trial_name(key)
        config = TrialConfig(
            task=TaskConfig(path=self.task_root / position["task_id"]),
            trial_name=name, trials_dir=self.output / "trials",
            agent=AgentConfig(import_path="nonsecurity_screen1.agent:ScreenTerminus",
                              model_name="minimax", kwargs={"position_id": key},
                              override_timeout_sec=1800, override_setup_timeout_sec=300),
            environment=EnvironmentConfig(type="docker", delete=True),
            verifier=VerifierConfig(),
            extra_instructions=[self.extra])
        save(self.output / "configs" / f"{key}.json", config.model_dump(mode="json"))
        trial = await Trial.create(config)

        async def on_event(event):
            hook(event.event.value)

        for event in TrialEvent:
            trial.add_hook(event, on_event)
        result = await asyncio.wait_for(trial.run(), timeout=4200)
        # Scores stay in Harbor's result file until the public files are locked.
        return {"exception_type": result.exception_info.exception_type if result.exception_info else None,
                "verifier_present": result.verifier_result is not None, "reward": None,
                "trial_dir": self.output / "trials" / name}


def own_requests(transport, key):
    return {k: r for k, r in transport.get("requests", {}).items() if k.startswith(key + ":")}


def finalize_screen(output, manifest, state, transport, *, synthetic):
    output = Path(output)
    if (output / "PUBLIC_LOCK.json").exists():
        raise RuntimeError("Screening finalization is one-shot")
    tm = manifest["task_manifest"]
    lock = lock_public(output, state)
    # Native scores are read only after this point.
    rows = []
    for p in tm["positions"]:
        key, entry = p["position_id"], state["positions"][p["position_id"]]
        reward = _result_reward(output, key, entry) if entry["status"] == "finished" else None
        own = own_requests(transport, key)
        rows.append({"position_id": key, "task_id": p["task_id"], "replicate": p["replicate"], "seed": p["seed"],
                     "status": entry["status"],
                     "result": "success" if reward == 1 else "failure" if reward == 0 else "unknown",
                     "tokens": sum((r.get("actual_usage") or {}).get(k, 0) for r in own.values()
                                   for k in ("prompt_tokens", "completion_tokens")),
                     "requests": len(own),
                     "unsettled_token_upper": sum(r["input_upper"] + r["output_cap"] for r in own.values()
                                                  if r["phase"] not in ("known", "known_length"))})
    per_task = {}
    for task in tm["tasks"]:
        rs = [r for r in rows if r["task_id"] == task]
        results = [r["result"] for r in rs]
        per_task[task] = {"difficulty": tm["tasks"][task]["difficulty"], "success": results.count("success"),
                          "failure": results.count("failure"), "unknown": results.count("unknown"),
                          "tokens_total": sum(r["tokens"] for r in rs), "requests_total": sum(r["requests"] for r in rs),
                          "verdict": classify(results)}
    headroom = [t for t, v in per_task.items() if v["verdict"] == "headroom"]
    report = {"schema": "nonsecurity-screen1-report/1", "utc": utc(), "synthetic": synthetic,
              "headroom_tasks": headroom, "enough_for_next_step": len(headroom) >= 3,
              "per_task": per_task, "positions": rows, "public_lock": lock, "budget": manifest["budget"],
              "transport": {k: v for k, v in transport.items() if k != "requests"}}
    save(output / "REPORT.json", report)
    lines = ["# 非安全类题目筛选结果", "",
             f"有提升空间的题：{len(headroom)} 道（至少 3 道才够进入下一步）", "",
             "| 题 | 难度 | 成功/失败/未知 | 判定 |", "|---|---|---|---|"]
    for task, v in per_task.items():
        lines.append(f"| {task} | {v['difficulty']} | {v['success']}/{v['failure']}/{v['unknown']} | {v['verdict']} |")
    (output / "REPORT.zh-CN.md").write_text("\n".join(lines) + "\n\n明细见 REPORT.json。\n")
    return report


# ---------------------------------------------------------------- offline dry run

class CharEstimator:
    """Synthetic token count, as in v2.1.1 run.build_synthetic."""
    provenance = {"method": "synthetic_character_count"}
    tokenizer = type("T", (), {"encode": staticmethod(
        lambda text, **kw: type("E", (), {"ids": list(range(len(text)))})())})()

    def count(self, messages):
        return len(json.dumps(messages, ensure_ascii=False)) // 4 + 32


def synthetic_profiles(tm):
    """Mock durations as in v2.1.1's test profiles; a fixed synthetic pass rate."""
    return {task: {"calls": 2 + int(hashlib.sha256(task.encode()).hexdigest(), 16) % 8, "tool_s": 0.03,
                   "verify_s": 0.01, "hint": "no-note-in-screening", "pass_p": 0.5} for task in tm["tasks"]}


def build_synthetic(output, manifest, handler=mock_model):
    from continuous_memory_executor_v2_1_1.transport import SyntheticSender, TransportBudget
    b = manifest["budget"]
    budget = TransportBudget(max_calls=b["model_calls_max"], max_input_tokens=b["input_tokens_reserved_max"],
                             max_output_tokens=b["output_tokens_reserved_max"],
                             deadline=time.monotonic() + b["overall_wall_seconds"], role_call_caps=b["role_call_caps"])
    transport = ScreenTransport(screen_profile(), Path(output) / "transport", budget=budget,
                                tokenizer=CharEstimator(), sender=SyntheticSender(handler, delay=0.002))
    return transport, MockRunner(output, synthetic_profiles(manifest["task_manifest"]))


# ---------------------------------------------------------------- live (closed until approval)

def freeze_manifest(runtime_root):
    """Everything a live screening run depends on (task tests are hashed as opaque bytes)."""
    runtime_root = Path(runtime_root)
    tm = json.loads(PLAN.read_text())
    bundle = runtime_root / "assets/native-setup-noble-v1"
    files = sorted({*HERE.glob("*.py"), *HERE.glob("tests/*.py"), *HERE.glob("plans/*.json"), *V211.glob("*.py"),
                    V1 / "prompts.py", CANDIDATES, ROOT / "screening_plan_20261024" / "select_screening.py",
                    runtime_root / "assets" / "tokenizer.json", runtime_root / "assets" / "chat_template.jinja",
                    ROOT / "nrp_api_v1/nrp_client.py", V1 / "post_run_repairs/native_setup_v1/native_setup_patch.py",
                    *(p for p in bundle.rglob("*") if p.is_file()),
                    *(p for t in tm["tasks"] for p in (runtime_root / "tasks" / t).rglob("*") if p.is_file())})
    return {"utc": utc(), "files": {str(p): sha(p) for p in files}}


def build_live(output, manifest, approval_path=None, *, containers=4):
    from continuous_memory_executor_v2_1_1.launch_guard import preflight
    from continuous_memory_executor_v2_1_1.nrp_profile import build_admission, load_carryover
    from continuous_memory_executor_v2_1_1.run import configure_environment
    from continuous_memory_executor_v2_1_1.transport import MiniMaxTokenEstimator, NRPSender, TransportBudget
    approval_path = Path(approval_path or HERE / "LIVE_APPROVAL.json")
    if not approval_path.exists():
        raise SystemExit("Live run refused: no LIVE_APPROVAL.json (written only after the user authorizes screening)")
    approval = json.loads(approval_path.read_text())
    fields = ("authorized", "scope", "output", "containers", "execution_manifest_sha256", "freeze_sha256",
              "runtime_root", "tokenizer_sha256", "template_sha256", "native_setup_bundle", "native_setup_bundle_sha256")
    missing = [k for k in fields if k not in approval]
    if missing:
        raise SystemExit("Live run refused: approval lacks " + ", ".join(missing))
    if approval["authorized"] is not True or approval["scope"] != "nonsecurity_screen1_once":
        raise SystemExit("Live run refused: exact human authorization for screening required")
    if containers != 4 or approval["containers"] != containers:
        raise SystemExit("Live run refused: screening is bound to four containers")
    if Path(approval["output"]).resolve() != Path(output).resolve():
        raise SystemExit("Live run refused: output does not match approval")
    if approval["execution_manifest_sha256"] != digest(manifest):
        raise SystemExit("Live run refused: plan or budget changed")
    freeze_path = HERE / "FREEZE.json"
    if not freeze_path.is_file() or sha(freeze_path) != approval["freeze_sha256"]:
        raise SystemExit("Live run refused: FREEZE.json missing or not the approved one")
    for path, expected in json.loads(freeze_path.read_text())["files"].items():
        if not Path(path).is_file() or sha(path) != expected:
            raise SystemExit("Live run refused: frozen file changed: " + path)
    if (HERE / "LIVE_START_CLAIM.json").exists() or (Path(output) / "STATUS.json").exists():
        raise SystemExit("Live run refused: the one-shot claim is used or the output is not fresh")
    checks = preflight()
    if not checks["ok"]:
        raise SystemExit("Live run refused by preflight: " + json.dumps(checks))
    claim(HERE / "LIVE_START_CLAIM.json", {"output": str(Path(output).resolve()),
                                           "execution_manifest_sha256": digest(manifest)})
    assets = Path(approval["runtime_root"])
    configure_environment(assets.parent)
    from terminal_bench_continuous_memory_executor_v1.post_run_repairs.native_setup_v1.native_setup_patch import (
        install_native_setup_patch)
    install_native_setup_patch(approval["native_setup_bundle"],
                               expected_manifest_sha256=approval["native_setup_bundle_sha256"])
    estimator = MiniMaxTokenEstimator(assets / "assets/tokenizer.json", assets / "assets/chat_template.jinja",
                                      tokenizer_sha256=approval["tokenizer_sha256"],
                                      template_sha256=approval["template_sha256"], margin=512)
    b = manifest["budget"]
    budget = TransportBudget(max_calls=b["model_calls_max"], max_input_tokens=b["input_tokens_reserved_max"],
                             max_output_tokens=b["output_tokens_reserved_max"],
                             deadline=time.monotonic() + b["overall_wall_seconds"], role_call_caps=b["role_call_caps"])
    core, controller = build_admission()
    transport = ScreenTransport(screen_profile(), Path(output) / "transport", budget=budget, tokenizer=estimator,
                                sender=NRPSender(), admission_core=core, controller=controller,
                                ledger=load_carryover())
    tm = manifest["task_manifest"]
    return transport, ScreenHarborRunner(output, assets / "tasks", extra_instructions=tm["instruction_suffix"])


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true", help="write the plan")
    mode.add_argument("--synthetic", action="store_true", help="mock runner and synthetic model; no network")
    mode.add_argument("--live", action="store_true", help="NRP and Harbor; needs LIVE_APPROVAL.json")
    mode.add_argument("--freeze", metavar="RUNTIME_ROOT", help="write FREEZE.json (only after authorization)")
    parser.add_argument("--output")
    parser.add_argument("--inject-unknown", type=int, default=0, choices=(0, 1, 2, 3),
                        help="synthetic-only HTTP 503 injection for offline acceptance")
    args = parser.parse_args()
    if args.inject_unknown and not args.synthetic:
        parser.error("unknown injection is synthetic-only")
    if args.prepare:
        if (HERE / "FREEZE.json").exists() or (HERE / "LIVE_START_CLAIM.json").exists():
            raise SystemExit("Frozen or claimed screening: preparation cannot overwrite inputs")
        tm = make_plan()
        save(PLAN, tm)
        print(json.dumps({"positions": len(tm["positions"]), "budget": execution_manifest(tm)["budget"]}))
        return
    if args.freeze:
        if (HERE / "FREEZE.json").exists():
            raise SystemExit("FREEZE.json already exists; never replace it")
        save(HERE / "FREEZE.json", freeze_manifest(args.freeze))
        print(sha(HERE / "FREEZE.json"))
        return
    if not args.output:
        parser.error("--output is required")
    manifest = execution_manifest(json.loads(PLAN.read_text()))
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "RUN.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.live:
            transport, runner = build_live(output, manifest)
        else:
            injected = 0

            def handler(body, attempt):
                nonlocal injected
                if body["max_tokens"] == EVALUATION_OUTPUT_CAP and injected < args.inject_unknown:
                    injected += 1
                    return {"status": 503, "headers": {}, "body": {"error": "synthetic unknown"}}
                return mock_model(body, attempt)

            transport, runner = build_synthetic(output, manifest, handler)
        coordinator = ScreenCoordinator(output, manifest, transport, runner, containers=4, synthetic=args.synthetic)
        asyncio.run(coordinator.execute_bounded())
        transport.close()
        print(json.dumps({"complete": coordinator.state["complete"], "fatal": coordinator.ctx.fatal,
                          "terminal": coordinator.state["terminal_positions"]}))
        if not coordinator.state["complete"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()

"""v2 coordinator: family-clustered streams, 4 lanes, practice pass/fail into memory.

Per learning stream, practice positions start in their fixed order whenever one
of the stream's `workers_per_stream` slots and a container slot are free, so the
first tasks of a family overlap in time. After each practice trial the binary
native result goes to runtime.record_outcome (memory arms only). When the stream's
practice ends and its maintenance has drained, the final snapshot is captured.
After all learning: ZERO and frozen-view evaluations, then the report, which locks
public labels before reading any evaluation result.

Offline use (no network, containers or model):
  python3 -B -m continuous_memory_executor_v2_1_1.run --plan gate --synthetic --output <dir>
Live use needs LIVE_APPROVAL.json for the exact manifest (see README.zh-CN.md).
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import shutil
import time
import traceback
import zipfile
from collections import deque
from pathlib import Path

from . import runtime
from .common import HERE, Journal, claim, digest, save, utc

TERMINAL = {"finished", "interrupted_unknown", "unavailable_snapshot_unknown"}
TECHNICAL_PROMPTS = [
    'Return exactly this JSON object and no commands: {"analysis":"synthetic compatibility check","plan":"","commands":[],"task_complete":true}',
    'This is synthetic public evidence only: action `printf ready` returned `ready`. Return {"operations":[],"checks":[]} with no other text.',
    'Audit an empty synthetic proposal, not a benchmark task. Return {"accepted_operations":[],"accepted_checks":[],"rejections":[]}.',
]


def archive(directory, dest):
    """Zip a trial directory once; verify every member's SHA and the CRC (v1 rule)."""
    directory, dest = Path(directory), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        with zipfile.ZipFile(dest) as z:
            if z.testzip() is not None:
                raise RuntimeError("Existing archive CRC failure")
        return
    records = {}
    temp = dest.with_suffix(".pending.zip")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(directory.rglob("*")):
            if p.is_file() and not p.is_symlink():
                name = str(p.relative_to(directory))
                data = p.read_bytes()
                records[name] = hashlib.sha256(data).hexdigest()
                z.writestr(name, data)
    with zipfile.ZipFile(temp) as z:
        if z.testzip() is not None or {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()} != records:
            raise RuntimeError("Archive SHA/CRC failure")
    os.replace(temp, dest)
    save(dest.with_suffix(".manifest.json"), {"files": records, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})


async def technical_gate(transport, output):
    """Three non-benchmark requests that check the three JSON contracts once."""
    path = output / "TECHNICAL_GATE.json"
    if path.exists():
        if not json.loads(path.read_text()).get("passed"):
            raise RuntimeError("Technical gate failed; inspect before an explicit repair")
        return
    receipts = []
    try:
        for index, prompt in enumerate(TECHNICAL_PROMPTS):
            r = await transport.complete([{"role": "user", "content": prompt}], role="technical",
                                         request_key=f"technical:{index+1}", stream="technical",
                                         seed=20261021 + index)
            if r["outcome"] != "known_stop":
                raise ValueError("Technical generation did not finish normally")
            obj = runtime.json_object(r["response"]["choices"][0]["message"]["content"])
            expected = [None, {"operations": [], "checks": []},
                        {"accepted_operations": [], "accepted_checks": [], "rejections": []}][index]
            if index == 0 and not (obj.get("commands") == [] and obj.get("task_complete") is True):
                raise ValueError("Actor JSON contract")
            if index and obj != expected:
                raise ValueError("Maintenance JSON contract")
            receipts.append({"request_id": r["request_id"], "usage": r["response"]["usage"],
                             "returned_model": r["response"]["model"]})
        save(path, {"utc": utc(), "passed": True, "requests": receipts, "benchmark_environments": 0})
    except BaseException as exc:
        save(path, {"utc": utc(), "passed": False, "requests": receipts, "error": type(exc).__name__,
                    "detail": str(exc)})
        raise


class Coordinator:
    def __init__(self, output, manifest, transport, runner, *, containers=4, resume=False, synthetic=False,
                 drain_seconds=3600):
        self.output, self.manifest, self.transport, self.runner = Path(output), manifest, transport, runner
        self.tm = manifest["task_manifest"]
        self.execution = self.tm["execution"]
        self.ctx = runtime.Context(self.output, manifest, transport, synthetic=synthetic)
        runtime.CURRENT = self.ctx
        self.containers = asyncio.Semaphore(containers)
        self.container_count = containers
        self.drain_seconds = drain_seconds
        self.state_path = self.output / "STATUS.json"
        if self.state_path.exists():
            if not resume:
                raise RuntimeError("Existing campaign requires explicit resume mode")
            self.state = json.loads(self.state_path.read_text())
            for key, s in self.state["positions"].items():
                if s["status"] not in TERMINAL | {"pending"}:
                    # Never rerun an environment or score that may already have happened.
                    s.update(status="interrupted_unknown", reason="prior_controller_lost")
                    self.ctx.events.event("interrupted_position_preserved", position=key)
        else:
            self.state = {"started_utc": utc(), "plan": self.tm["plan"], "stage": "technical",
                          "complete": False, "manifest_sha256": digest(manifest),
                          "positions": {p["position_id"]: {"status": "pending"} for p in self.tm["positions"]},
                          "streams": {}, "containers": containers}
        self.stopping = False
        for line in (self.ctx.events.path.read_text().splitlines() if self.ctx.events.path.exists() else []):
            e = json.loads(line)
            if e["kind"] == "source_known":
                self.ctx.source_terminal[e["run_id"]].add(e["position"])

    def status(self, stage=None):
        if stage:
            self.state["stage"] = stage
        self.state.update(updated_utc=utc(), controller_pid=os.getpid(), fatal=self.ctx.fatal,
                          transport={k: v for k, v in self.transport.snapshot().items() if k != "requests"},
                          terminal_positions=sum(s["status"] in TERMINAL for s in self.state["positions"].values()))
        save(self.state_path, self.state)
        save(self.output / "MONITOR_STATE.json", {
            "stage": self.state["stage"], "plan": self.state["plan"], "output": str(self.output),
            "live_run_started": (self.output / "TECHNICAL_GATE.json").exists(),
            "terminal_positions": self.state["terminal_positions"],
            "total_positions": len(self.state["positions"]), "fatal": self.ctx.fatal,
            "complete": self.state["complete"], "updated_utc": utc()})

    def hook(self, key):
        def on_phase(phase):
            entry = self.state["positions"][key]
            entry["phase"] = phase
            self.ctx.events.event("trial_phase", position=key, phase=phase)
            if phase == "agent-start":
                self.ctx.deadlines[key] = time.monotonic() + self.execution["actor_timeout_override_s"]
                entry["status"] = "actor_running"
            elif phase == "agent-end":
                self.ctx.actor_ended(key)
            elif phase == "verification-start":
                claim(self.output / "claims" / "score" / key)
                entry["status"] = "native_scoring"
            self.status()
        return on_phase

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
            if self.ctx.fatal:
                # The actor may have been cut by the global stop: its result is not a research result.
                raise RuntimeError("global stop during trial: " + self.ctx.fatal)
            exception_type = result.get("exception_type")
            entry.update(exception_type=exception_type, native_score_record_present=bool(result.get("verifier_present")))
            if exception_type not in {None, "AgentTimeoutError"} or not result.get("verifier_present"):
                raise RuntimeError("Native lifecycle incomplete: " + str(exception_type))
            if position["phase"] == "practice":
                # The learning signal: only the pass/fail bit, and only for practice tasks.
                entry["practice_outcome"] = self.ctx.record_outcome(key, result.get("reward"))
            entry.update(status="finished", ended_utc=utc())
        except BaseException as exc:
            entry.update(status="interrupted_unknown", error=type(exc).__name__, ended_utc=utc())
            future = self.ctx.outcome_futures.get(key)
            if future is not None and not future.done():
                future.set_result("unknown")          # release a waiting reflection
            self.ctx.events.event("trial_exception", position=key, error=type(exc).__name__, detail=str(exc))
            self.ctx.fail("trial_infrastructure_error", exc)
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            directory = result.get("trial_dir") if isinstance(result, dict) else None
            if directory and Path(directory).exists():
                try:
                    archive(directory, self.output / "archives" / f"{key}.zip")
                    entry["archive_verified"] = True
                except Exception as exc:
                    self.ctx.fail("archive_failure", exc)
            self.status()

    async def pool(self, keys, workers):
        queue = deque(k for k in keys if self.state["positions"][k]["status"] == "pending")

        async def worker():
            while queue and not self.ctx.fatal:
                await self.one(queue.popleft())

        jobs = {asyncio.create_task(worker()) for _ in range(workers)}
        stop = asyncio.create_task(self.ctx.stop_event.wait())
        try:
            pending = set(jobs)
            while pending:
                done, _ = await asyncio.wait(pending | {stop}, return_when=asyncio.FIRST_COMPLETED)
                if stop in done:
                    # Unknown requests retain their reservations. Wake/cancel callers
                    # waiting for admission instead of waiting for a permit forever.
                    for job in pending:
                        job.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    break
                pending -= done
                for job in done:
                    job.result()
        finally:
            stop.cancel()
            for job in jobs:
                if not job.done():
                    job.cancel()
            await asyncio.gather(*jobs, stop, return_exceptions=True)

    async def stream(self, run):
        rid = run["run_id"]
        previous = self.state["streams"].get(rid, {})
        if previous.get("finished"):
            return
        started_epoch = previous.get("started_epoch", time.time())
        self.ctx.learning_started[rid] = time.monotonic() - (time.time() - started_epoch)
        self.state["streams"][rid] = dict(previous, started_utc=previous.get("started_utc", utc()),
                                          started_epoch=started_epoch, resumed=bool(previous))
        self.ctx.events.event("learning_start", run_id=rid)
        if previous and run["arm"] != "N":
            ended = {json.loads(x)["source"] for x in self.ctx.events.path.read_text().splitlines()
                     if json.loads(x)["kind"] == "maintenance_end" and not json.loads(x).get("stopped")}
            if any(k not in ended for k in self.ctx.source_terminal[rid]):
                self.ctx.fail("maintenance_recovery_requires_original_input_replay")
                return
        if run["arm"] == "S":
            # A synchronous round includes actors, native grading and maintenance.
            # Its complete wall time remains in this learning stream's clock.
            for batch in run["source_batches"]:
                await self.pool(batch, self.execution["workers_per_stream"])
                jobs = [self.ctx.maintenance[k] for k in batch if k in self.ctx.maintenance]
                if jobs:
                    done, late = await asyncio.wait(jobs, timeout=self.drain_seconds)
                    if late or any(not t.cancelled() and t.exception() for t in done):
                        self.ctx.fail("synchronous_round_maintenance_incomplete")
                if self.ctx.fatal:
                    return
                self.ctx.events.event("synchronous_round_complete", run_id=rid, positions=batch)
        else:
            await self.pool(run["practice_position_ids"], self.execution["workers_per_stream"])
        pending = [t for k, t in self.ctx.maintenance.items() if k in run["practice_position_ids"]]
        if pending:
            done, late = await asyncio.wait(pending, timeout=self.drain_seconds)
            for task in done:
                if not task.cancelled() and task.exception():
                    self.ctx.fail("maintenance_unhandled_error", task.exception())
            if late:
                self.ctx.fail("maintenance_drain_deadline")
        if self.ctx.fatal:
            return
        if len(self.ctx.source_terminal[rid]) == len(run["practice_position_ids"]):
            self.ctx.capture(rid, "final")
        else:
            self.ctx.events.event("stream_incomplete_snapshots", run_id=rid)
        self.state["streams"][rid].update(finished=True, ended_utc=utc(),
                                          ended_epoch=time.time())
        self.ctx.events.event("learning_end", run_id=rid)
        self.status("learning")

    async def learning(self):
        runs = {r["run_id"]: r for r in self.tm["runs"]}
        parallel = max(1, self.execution.get("streams_in_parallel", 1))
        for block in self.tm["blocks"]:
            ids = block["run_ids"]
            for i in range(0, len(ids), parallel):
                if self.ctx.fatal:
                    return
                await asyncio.gather(*(self.stream(runs[rid]) for rid in ids[i:i + parallel]))

    async def evaluation(self):
        keys = [p["position_id"] for p in self.tm["positions"] if p["phase"] in ("zero", "screening")]
        for run in self.tm["runs"]:
            stored = self.output / "snapshots" / f"{run['run_id']}_final.json"
            if (run["run_id"], "final") not in self.ctx.snapshots and stored.exists():
                self.ctx.snapshots[(run["run_id"], "final")] = json.loads(stored.read_text())   # resume
            for view, ids in run["evaluation_position_ids"].items():
                if (run["run_id"], "final") not in self.ctx.snapshots:
                    for key in ids:
                        if self.state["positions"][key]["status"] == "pending":
                            self.state["positions"][key].update(status="unavailable_snapshot_unknown",
                                                                reason="final_snapshot_missing")
                    self.ctx.events.event("evaluation_snapshot_unavailable", run_id=run["run_id"], view=view)
                    continue
                for key in ids:
                    self.ctx.freeze_evaluation(key)
                keys.extend(ids)
        await self.pool(keys, self.container_count)

    async def ticker(self):
        while not self.stopping:
            self.status()
            await asyncio.sleep(15)

    async def execute(self):
        ticker = asyncio.create_task(self.ticker())
        try:
            await technical_gate(self.transport, self.output)
            self.status("learning")
            await self.learning()
            if not self.ctx.fatal:
                self.status("evaluation")
                await self.evaluation()
            if not self.ctx.fatal and all(s["status"] in TERMINAL for s in self.state["positions"].values()):
                from .report import finalize
                self.status("reporting")
                finalize(self.output, self.manifest, self.state, self.transport.snapshot())
                self.state["complete"] = True
                self.status("complete")
            else:
                self.status("stopped_requires_repair")
        except BaseException as exc:
            self.ctx.fail("controller_exception", exc)
            save(self.output / "CONTROLLER_ERROR.json", {"utc": utc(), "error": type(exc).__name__,
                                                        "traceback": traceback.format_exc()})
            self.status("stopped_requires_repair")
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            self.stopping = True
            ticker.cancel()
            await asyncio.gather(ticker, return_exceptions=True)
            pending = [t for t in self.ctx.maintenance.values() if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await self.transport.drain(timeout=620)
            self.status()

    async def execute_bounded(self):
        remaining = self.transport.budget.deadline - time.monotonic()
        if remaining <= 0:
            self.ctx.fail("overall_wall_deadline")
            self.status("stopped_requires_repair")
            return
        try:
            await asyncio.wait_for(self.execute(), timeout=remaining)
        except asyncio.TimeoutError:
            self.ctx.fail("overall_wall_deadline")
            self.status("stopped_requires_repair")


def load_plan(name_or_path):
    path = Path(name_or_path)
    if not path.exists():
        path = HERE / "plans" / f"TASK_MANIFEST_{name_or_path}.json"
    return json.loads(path.read_text()), path


def run_manifest(task_manifest, *, wall_seconds):
    """Budget from the plan: 32 actor calls per position, 2 maintenance calls per
    learning-arm source, 3 technical calls; worst-case token claims per role cap."""
    from .nrp_profile import MINIMAX_4_LANES
    caps = MINIMAX_4_LANES["max_tokens"]
    practice = sum(p["phase"] == "practice" for p in task_manifest["positions"])
    learners = sum(p["phase"] == "practice" and p["arm"] != "N" for p in task_manifest["positions"])
    other = len(task_manifest["positions"]) - practice
    roles = {"actor": 32 * practice, "evaluation": 32 * other, "reflection": learners,
             "verification": learners, "technical": 3}
    return {"task_manifest": task_manifest, "outcome_signal": True, "outcome_wait_seconds": 300,
            "memory_payload_tokens_max": 2048, "trial_capacity": 2,
            "budget": {"role_call_caps": roles, "model_calls_max": sum(roles.values()),
                       "input_tokens_reserved_max": 15360 * sum(roles.values()),
                       "output_tokens_reserved_max": sum(n * caps[r] for r, n in roles.items()),
                       "overall_wall_seconds": wall_seconds}}


def build_synthetic(output, manifest, profiles):
    from .runners import MockRunner, mock_model
    from .transport import DeploymentProfile, LaneTransport, SyntheticSender, TransportBudget

    class CharEstimator:
        provenance = {"method": "synthetic_character_count"}
        tokenizer = type("T", (), {"encode": staticmethod(
            lambda text, **kw: type("E", (), {"ids": list(range(len(text)))})())})()

        def count(self, messages):
            return len(json.dumps(messages, ensure_ascii=False)) // 4 + 32

    b = manifest["budget"]
    budget = TransportBudget(max_calls=b["model_calls_max"], max_input_tokens=b["input_tokens_reserved_max"],
                             max_output_tokens=b["output_tokens_reserved_max"],
                             deadline=time.monotonic() + b["overall_wall_seconds"],
                             role_call_caps=b["role_call_caps"])
    transport = LaneTransport(DeploymentProfile(), Path(output) / "transport", budget=budget,
                              tokenizer=CharEstimator(), sender=SyntheticSender(mock_model, delay=0.002))
    return transport, MockRunner(output, profiles)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True, help="gate | main | screening | path to a task manifest")
    parser.add_argument("--output", required=True)
    parser.add_argument("--containers", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", action="store_true", help="mock runner and synthetic model; no network")
    mode.add_argument("--live", action="store_true", help="NRP and Harbor; needs LIVE_APPROVAL.json")
    args = parser.parse_args()
    os.umask(0o077)
    task_manifest, path = load_plan(args.plan)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    manifest = run_manifest(task_manifest, wall_seconds={"gate": 7200, "screening": 7200, "main": 21600}[task_manifest["plan"]])
    with (output / "RUN.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.synthetic:
            from .tests_support import default_profiles
            transport, runner = build_synthetic(output, manifest, default_profiles(task_manifest))
            coordinator = Coordinator(output, manifest, transport, runner, containers=args.containers,
                                      resume=args.resume, synthetic=True)
        else:
            if args.resume:
                raise SystemExit("Live resume is not part of this gate candidate; inspect the stopped run first")
            transport, runner = build_live(output, manifest, path, containers=args.containers)
            coordinator = Coordinator(output, manifest, transport, runner, containers=args.containers,
                                      resume=args.resume)
        asyncio.run(coordinator.execute_bounded())
        print(json.dumps({"complete": coordinator.state["complete"], "stage": coordinator.state["stage"],
                          "terminal": coordinator.state["terminal_positions"], "fatal": coordinator.ctx.fatal}))


# Same isolated Colima profile and caches as v1; the approval record names the root.
def configure_environment(runtime_root):
    root = Path(runtime_root)
    os.environ.update({
        "LIMA_HOME": str(root.parent / "tb2-lima"), "DOCKER_CONFIG": str(root / "docker-config"),
        "DOCKER_CONTEXT": "colima-tb2", "DOCKER_DEFAULT_PLATFORM": "linux/amd64",
        "XDG_CACHE_HOME": str(root / "cache"), "UV_CACHE_DIR": str(root / "uv-cache"),
        "PYTHONDONTWRITEBYTECODE": "1"})


LIVE_APPROVAL_FIELDS = ("plan_sha256", "runtime_root", "tokenizer_sha256", "template_sha256",
                        "images_verified", "tasks_downloaded", "native_setup_bundle", "native_setup_bundle_sha256")


def validate_execution_approval(approval, output, manifest, containers):
    """Bind human authorization to one bounded gate, exact code, resources and output."""
    fields = ("authorized", "scope", "output", "containers", "execution_manifest_sha256", "freeze_sha256")
    missing = [k for k in fields if k not in approval]
    if missing:
        raise SystemExit("Live run refused: execution approval lacks " + ", ".join(missing))
    if approval["authorized"] is not True or approval["scope"] != "v2_1_1_content_diagnostic_once":
        raise SystemExit("Live run refused: exact human gate authorization required")
    if manifest["task_manifest"]["plan"] != "content":
        raise SystemExit("Live run refused: main and screening are research drafts, not executable approvals")
    if manifest["budget"]["overall_wall_seconds"] != 7200:
        raise SystemExit("Live run refused: gate deadline must be 7200 seconds")
    if containers != 4 or approval["containers"] != containers:
        raise SystemExit("Live run refused: this candidate is bound to four containers")
    if Path(approval["output"]).resolve() != Path(output).resolve():
        raise SystemExit("Live run refused: output does not match approval")
    if approval["execution_manifest_sha256"] != digest(manifest):
        raise SystemExit("Live run refused: execution manifest or budgets changed")
    freeze_path = HERE / "FREEZE.json"
    if not freeze_path.is_file() or hashlib.sha256(freeze_path.read_bytes()).hexdigest() != approval["freeze_sha256"]:
        raise SystemExit("Live run refused: source freeze mismatch")
    frozen = json.loads(freeze_path.read_text())["files"]
    for rel, expected in frozen.items():
        file = HERE / rel
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise SystemExit("Live run refused: frozen input changed: " + rel)
    if (HERE / "LIVE_START_CLAIM.json").exists() or (Path(output) / "STATUS.json").exists():
        raise SystemExit("Live run refused: one-shot gate claim already used or output is not fresh")


def build_live(output, manifest, plan_path, approval_path=None, *, containers=4):
    """Live construction; refuses without an approval record bound to this exact plan."""
    from .launch_guard import preflight
    from .nrp_profile import build_admission, load_carryover
    from .prompts import COMMON
    from .runners import HarborRunner
    from .transport import DeploymentProfile, LaneTransport, MiniMaxTokenEstimator, NRPSender, TransportBudget
    approval_path = Path(approval_path or HERE / "LIVE_APPROVAL.json")
    if not approval_path.exists():
        raise SystemExit("Live run refused: no LIVE_APPROVAL.json (written only after the user approves a plan)")
    approval = json.loads(approval_path.read_text())
    missing = [k for k in LIVE_APPROVAL_FIELDS if k not in approval]
    if missing:
        raise SystemExit("Live run refused: approval record lacks " + ", ".join(missing))
    if approval["plan_sha256"] != hashlib.sha256(Path(plan_path).read_bytes()).hexdigest():
        raise SystemExit("Live run refused: approval does not match this plan file")
    if approval["images_verified"] is not True or approval["tasks_downloaded"] is not True:
        raise SystemExit("Live run refused: task images and task files must be prepared first")
    validate_execution_approval(approval, output, manifest, containers)
    # Pinned native tests are hashed as opaque bytes; never expose their contents.
    external = json.loads((HERE / "EXTERNAL_FREEZE.json").read_text())["files"]
    for file, expected in external.items():
        if hashlib.sha256(Path(file).read_bytes()).hexdigest() != expected:
            raise SystemExit("Live run refused: external frozen input changed: " + file)
    checks = preflight()
    if not checks["ok"]:
        raise SystemExit("Live run refused by preflight: " + json.dumps(checks))
    claim(HERE / "LIVE_START_CLAIM.json", {"output": str(Path(output).resolve()),
          "execution_manifest_sha256": digest(manifest)})
    assets = Path(approval["runtime_root"])
    configure_environment(assets.parent)
    # campaign01's second repair: offline recording tools for the Ubuntu 24.04 images.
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
    transport = LaneTransport(DeploymentProfile(), Path(output) / "transport", budget=budget, tokenizer=estimator,
                              sender=NRPSender(), admission_core=core, controller=controller,
                              ledger=load_carryover())
    return transport, HarborRunner(output, assets / "tasks", extra_instructions=COMMON)


if __name__ == "__main__":
    main()

"""Single durable coordinator: fixed positions, no task/request/scoring retries."""
import argparse
import asyncio
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import time
import traceback
import zipfile

from .common import HERE, RUN_ROOT, Journal, save, claim, utc, digest
from .prepare import verify_freeze
from .transport import DeploymentProfile, MiniMaxTokenEstimator, TransportBudget, SharedNRPTransport
from .memory import MemorySnapshot
from . import runtime
from .prompts import COMMON

TERMINAL = {"finished", "interrupted_unknown", "unavailable_snapshot_unknown"}


def configure_environment():
    # External runtime only, with original isolated Colima profile.
    os.environ.update({
        "LIMA_HOME": "/Volumes/Apple/ResearchRuntime/tb2-lima",
        "DOCKER_CONFIG": str(RUN_ROOT.parent / "docker-config"),
        "DOCKER_CONTEXT": "colima-tb2", "DOCKER_DEFAULT_PLATFORM": "linux/amd64",
        "XDG_CACHE_HOME": str(RUN_ROOT.parent / "cache"),
        "UV_CACHE_DIR": str(RUN_ROOT.parent / "uv-cache"),
        "PYTHONDONTWRITEBYTECODE": "1",
    })


def archive(directory, dest):
    directory, dest = Path(directory), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    records = {}
    # Never overwrite an existing completed evidence archive.
    if dest.exists():
        with zipfile.ZipFile(dest) as z:
            if z.testzip() is not None:
                raise RuntimeError("Existing archive CRC failure")
        return
    temp = dest.with_suffix(".pending.zip")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(directory.rglob("*")):
            if p.is_file() and not p.is_symlink():
                name = str(p.relative_to(directory))
                data = p.read_bytes()
                records[name] = hashlib.sha256(data).hexdigest()
                z.writestr(name, data)
    with zipfile.ZipFile(temp) as z:
        if z.testzip() is not None or {
            n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
        } != records:
            raise RuntimeError("Archive SHA/CRC failure")
    os.replace(temp, dest)
    save(dest.with_suffix(".manifest.json"), {
        "files": records, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})


def make_transport(output, manifest, *, enabled=True):
    b = manifest["budget"]
    estimator = MiniMaxTokenEstimator(
        RUN_ROOT / "assets/tokenizer.json", RUN_ROOT / "assets/chat_template.jinja",
        tokenizer_sha256=manifest["tokenizer"]["tokenizer.json"]["sha256"],
        template_sha256=manifest["tokenizer"]["chat_template.jinja"]["sha256"],
        margin=512)
    budget = TransportBudget(max_calls=b["model_calls_max"],
        max_input_tokens=b["input_tokens_reserved_max"],
        max_output_tokens=b["output_tokens_reserved_max"],
        deadline=time.monotonic()+b["overall_wall_seconds"],
        role_call_caps={"actor": 144*32, "evaluation": 162*32, "reflection": 108,
                        "verification": 108, "technical": 8, "summary": 0})
    return SharedNRPTransport(DeploymentProfile(), output/"transport",
                             budget=budget, tokenizer=estimator, enabled=enabled)


async def technical_gate(transport, output):
    """Three explicit, non-benchmark requests, each claimed once within H=8."""
    path = output / "TECHNICAL_GATE.json"
    if path.exists():
        if not json.loads(path.read_text()).get("passed"):
            raise RuntimeError("Technical gate failed; inspect before explicit repair")
        return
    prompts = [
        'Return exactly this JSON object and no commands: {"analysis":"synthetic compatibility check","plan":"","commands":[],"task_complete":true}',
        'This is synthetic public evidence only: action `printf ready` returned `ready`. Return {"operations":[],"checks":[]} with no other text.',
        'Audit an empty synthetic proposal, not a benchmark task. Return {"accepted_operations":[],"accepted_checks":[],"rejections":[]}.',
    ]
    receipts = []
    try:
        for index, prompt in enumerate(prompts):
            r = await transport.complete([{"role": "user", "content": prompt}],
                role="technical", request_key=f"technical:{index+1}", seed=20261020+index)
            if r["outcome"] != "known_stop":
                raise ValueError("Technical generation did not finish normally")
            obj = runtime.json_object(r["response"]["choices"][0]["message"]["content"])
            if index == 0 and not (obj.get("commands") == [] and obj.get("task_complete") is True):
                raise ValueError("Actor JSON contract")
            if index == 1 and obj != {"operations": [], "checks": []}:
                raise ValueError("Reflection JSON contract")
            if index == 2 and obj != {"accepted_operations": [], "accepted_checks": [], "rejections": []}:
                raise ValueError("Verification JSON contract")
            receipts.append({"request_id": r["request_id"], "outcome": r["outcome"],
                             "usage": r["response"]["usage"],
                             "returned_model": r["response"]["model"]})
        save(path, {"utc": utc(), "passed": True, "requests": receipts,
                    "benchmark_environments": 0, "native_scores": 0})
    except BaseException as exc:
        save(path, {"utc": utc(), "passed": False, "requests": receipts,
                    "error": type(exc).__name__, "detail": str(exc)})
        raise


class Coordinator:
    def __init__(self, output, manifest, transport, resume=False):
        self.output, self.manifest, self.transport = output, manifest, transport
        self.ctx = runtime.Context(output, manifest, transport)
        runtime.CURRENT = self.ctx
        self.state_path = output / "STATUS.json"
        if self.state_path.exists():
            if not resume:
                raise RuntimeError("Existing campaign requires explicit resume mode")
            self.state = json.loads(self.state_path.read_text())
            # No automatic rerun of potentially executed environments or scores.
            for key, state in self.state["positions"].items():
                if state["status"] not in TERMINAL | {"pending"}:
                    state.update(status="interrupted_unknown", reason="prior_controller_lost")
                    self.ctx.events.event("interrupted_position_preserved", position=key)
        else:
            self.state = {"started_utc": utc(), "stage": "technical", "complete": False,
                "positions": {p["position_id"]: {"status": "pending"}
                              for p in manifest["task_manifest"]["positions"]},
                "streams": {}, "offline_acceptance": True}
        self.stopping = False
        # Reconstruct only explicitly journalled known source terminations.
        for line in (self.ctx.events.path.read_text().splitlines() if self.ctx.events.path.exists() else []):
            e = json.loads(line)
            if e["kind"] == "source_known":
                self.ctx.source_terminal[e["run_id"]].add(e["position"])

    def status(self, stage=None):
        if stage:
            self.state["stage"] = stage
        self.state.update(updated_utc=utc(), controller_pid=os.getpid(),
                          controller_boot_monotonic=self.ctx.started, fatal=self.ctx.fatal,
                          transport=self.transport.snapshot(),
                          terminal_positions=sum(s["status"] in TERMINAL for s in self.state["positions"].values()))
        save(self.state_path, self.state)
        monitor = {"stage": self.state["stage"], "automation_id": "automation-2",
            "automation_status": "ACTIVE", "interval_hours": 1,
            "offline_acceptance_passed": True, "manifest_frozen": True,
            "live_run_started": (self.output/"TECHNICAL_GATE.json").exists(),
            "controller_pid": os.getpid(), "output": str(self.output),
            "status_file": str(self.state_path), "terminal_positions": self.state["terminal_positions"],
            "total_positions": len(self.state["positions"]), "fatal": self.ctx.fatal,
            "complete": self.state["complete"], "updated_utc": utc()}
        save(HERE / "MONITOR_STATE.json", monitor)

    def resources_ok(self):
        b = self.manifest["budget"]
        if shutil.disk_usage("/").free < b["internal_free_bytes_min"]:
            raise RuntimeError("Internal disk reserve reached")
        if shutil.disk_usage(RUN_ROOT).free < b["external_free_bytes_min"]:
            raise RuntimeError("External disk reserve reached")
        if time.monotonic()+b["cleanup_reserve_seconds"] >= self.transport.budget.deadline:
            raise RuntimeError("Campaign wall budget cleanup reserve reached")

    async def ticker(self):
        while not self.stopping:
            self.status()
            try:
                self.resources_ok()
                # Archive size bound is checked without reading content.
                size = sum(p.stat().st_size for p in self.output.rglob("*") if p.is_file())
                if size > self.manifest["budget"]["log_bytes_max"]:
                    raise RuntimeError("Campaign log budget reached")
            except Exception as exc:
                self.ctx.fail("resource_guard", exc)
            await asyncio.sleep(15)

    async def one(self, key):
        from harbor.models.trial.config import TrialConfig, TaskConfig, AgentConfig, EnvironmentConfig, VerifierConfig
        from harbor.trial.trial import Trial
        from harbor.trial.hooks import TrialEvent
        if self.state["positions"][key]["status"] != "pending" or self.ctx.fatal:
            return
        self.resources_ok()
        p = self.ctx.positions[key]
        claim(self.output / "claims" / "environment" / key, {"position": p})
        trial_name = "cmv1-" + key.lower().replace("_", "-")
        config = TrialConfig(
            task=TaskConfig(path=RUN_ROOT/"tasks"/p["task_id"]),
            trial_name=trial_name, trials_dir=self.output/"trials",
            agent=AgentConfig(import_path="terminal_bench_continuous_memory_executor_v1.agent:ContinuousTerminus",
                model_name="minimax", kwargs={"position_id": key},
                override_timeout_sec=1800, override_setup_timeout_sec=300),
            environment=EnvironmentConfig(type="docker", delete=True),
            # Keep each task's pinned native verifier deadline.
            verifier=VerifierConfig(),
            extra_instructions=[COMMON])
        save(self.output/"configs"/f"{key}.json", config.model_dump(mode="json"))
        self.state["positions"][key].update(status="creating", started_utc=utc(),
                                            trial_name=trial_name, config_hash=digest(config.model_dump(mode="json")))
        self.status()
        try:
            trial = await Trial.create(config)

            async def hook(event):
                phase = event.event.value
                self.state["positions"][key]["phase"] = phase
                self.ctx.events.event("trial_phase", position=key, phase=phase)
                if event.event == TrialEvent.AGENT_START:
                    self.ctx.deadlines[key] = time.monotonic()+1800
                    self.state["positions"][key]["status"] = "actor_running"
                elif event.event == TrialEvent.AGENT_END:
                    self.ctx.actor_ended(key)
                elif event.event == TrialEvent.VERIFICATION_START:
                    claim(self.output/"claims"/"score"/key)
                    self.state["positions"][key]["status"] = "native_scoring"
                self.status()
            for event in TrialEvent:
                trial.add_hook(event, hook)
            result = await asyncio.wait_for(trial.run(), timeout=4200)
            exception_type = result.exception_info.exception_type if result.exception_info else None
            has_score_record = result.verifier_result is not None
            self.state["positions"][key].update(exception_type=exception_type,
                                                native_score_record_present=has_score_record)
            if (exception_type not in {None, "AgentTimeoutError"} or not has_score_record):
                raise RuntimeError("Native lifecycle incomplete: " + str(exception_type))
            self.state["positions"][key].update(status="finished", ended_utc=utc())
        except BaseException as exc:
            self.state["positions"][key].update(status="interrupted_unknown",
                                                error=type(exc).__name__, ended_utc=utc())
            self.ctx.events.event("trial_exception", position=key, error=type(exc).__name__, detail=str(exc))
            self.ctx.fail("trial_infrastructure_error", exc)
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            directory = self.output/"trials"/trial_name
            if directory.exists():
                try:
                    archive(directory, self.output.parent/"archives"/f"{key}.zip")
                    self.state["positions"][key]["archive_verified"] = True
                except Exception as exc:
                    self.ctx.fail("archive_failure", exc)
            self.status()

    async def pool(self, keys):
        queue = asyncio.Queue()
        for key in keys:
            if self.state["positions"][key]["status"] == "pending":
                queue.put_nowait(key)
        async def worker():
            while not queue.empty() and not self.ctx.fatal:
                key = queue.get_nowait()
                await self.one(key)
        await asyncio.gather(*(worker() for _ in range(2)))

    async def learning(self):
        # All learning precedes posthoc evaluation. Each independent stream uses
        # the predeclared arm order; no simultaneous streams contend with each other.
        for run in self.manifest["task_manifest"]["runs"]:
            rid = run["run_id"]
            if self.ctx.fatal:
                break
            previous = self.state["streams"].get(rid, {})
            if previous.get("finished"):
                continue
            started_epoch = previous.get("started_epoch", time.time())
            self.ctx.learning_started[rid] = time.monotonic() - (time.time()-started_epoch)
            self.state["streams"][rid] = dict(previous, started_utc=previous.get("started_utc", utc()),
                                             started_epoch=started_epoch, resumed=bool(previous))
            self.ctx.events.event("learning_start", run_id=rid)
            if previous:
                # A stream is resumable only at a durable maintenance boundary.
                # Replaying a stored response against a later memory view would
                # change semantics, so outstanding maintenance is a review stop.
                ended_sources = {json.loads(x)["source"] for x in self.ctx.events.path.read_text().splitlines()
                                 if json.loads(x)["kind"] == "maintenance_end" and not json.loads(x).get("stopped")}
                if run["arm"] != "N" and any(k not in ended_sources for k in self.ctx.source_terminal[rid]):
                    self.ctx.fail("maintenance_recovery_requires_original_input_replay")
                    break
            await self.pool(run["practice_position_ids"])
            maintenance = [task for key, task in self.ctx.maintenance.items()
                           if key in run["practice_position_ids"]]
            if maintenance:
                done, pending = await asyncio.wait(maintenance, timeout=14400)
                for task in done:
                    if not task.cancelled() and task.exception():
                        self.ctx.fail("maintenance_unhandled_error", task.exception())
                if pending:
                    self.ctx.fail("maintenance_drain_deadline")
            if self.ctx.fatal:
                break
            if len(self.ctx.source_terminal[rid]) == 12:
                self.ctx.capture(rid, "final")
            else:
                # Interrupted sources never become invented known observations.
                self.ctx.events.event("stream_incomplete_snapshots", run_id=rid)
            self.state["streams"][rid].update(finished=True, ended_utc=utc())
            self.ctx.events.event("learning_end", run_id=rid)
            self.status("learning")

    async def evaluation(self):
        for replicate in range(1, 4):
            zero = [p["position_id"] for p in self.ctx.positions.values()
                    if p["phase"] == "zero" and p["replicate"] == replicate]
            await self.pool(zero)
        for run in self.manifest["task_manifest"]["runs"]:
            if self.ctx.fatal:
                return
            for node in ("mid", "final"):
                keys = run["evaluation_position_ids"][node]
                path = self.output/"snapshots"/f"{run['run_id']}_{node}.json"
                if not path.exists():
                    for key in keys:
                        if self.state["positions"][key]["status"] == "pending":
                            self.state["positions"][key].update(status="unavailable_snapshot_unknown",
                                                               reason="source_snapshot_not_reconstructable")
                    self.ctx.events.event("evaluation_snapshot_unavailable", run_id=run["run_id"], node=node)
                    continue
                frozen = MemorySnapshot.from_dict(json.loads(path.read_text())["supported_memory"])
                for key in keys:
                    self.ctx.frozen_evaluation[key] = frozen
                await self.pool(keys)
                self.status("evaluation")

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
                # Public behavior labels and memory logs are hashed BEFORE grades
                # are opened by the isolated report generator.
                from .report import finalize
                self.status("reporting")
                finalize(self.output, self.manifest, self.state, self.transport.snapshot())
                self.state["complete"] = True
                self.status("complete")
            else:
                self.status("stopped_requires_repair")
        except BaseException as exc:
            self.ctx.fail("controller_exception", exc)
            save(self.output/"CONTROLLER_ERROR.json", {"utc": utc(), "error": type(exc).__name__,
                                                     "traceback": traceback.format_exc()})
            self.status("stopped_requires_repair")
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            self.stopping = True
            ticker.cancel()
            await asyncio.gather(ticker, return_exceptions=True)
            await self.transport.drain(timeout=620)
            self.status()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.execute == args.resume:
        parser.error("Choose exactly --execute or --resume")
    os.umask(0o077)
    configure_environment()
    verify_freeze()
    from .images import verify_images
    verify_images()
    manifest = json.loads((HERE/"RUN_MANIFEST.json").read_text())
    output = RUN_ROOT/"campaign01"
    output.mkdir(parents=True, exist_ok=True)
    with (HERE/"RUN.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.execute:
            claim(HERE/"claims"/"campaign01")
        transport = make_transport(output, manifest)
        coordinator = Coordinator(output, manifest, transport, resume=args.resume)
        asyncio.run(coordinator.execute())
        print(json.dumps({"complete": coordinator.state["complete"], "stage": coordinator.state["stage"],
                          "terminal": coordinator.state["terminal_positions"], "fatal": coordinator.ctx.fatal}))


if __name__ == "__main__":
    main()

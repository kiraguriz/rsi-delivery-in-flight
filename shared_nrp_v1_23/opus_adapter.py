"""Independent, default-closed Opus route adapter; old sources stay immutable.

Both v1 and v2 can supply their group/agent/board/report logic. We never invoke
either old build_live(), main() or supervisor. In particular v2's two-group
execute() must NOT run: this adapter schedules one four-copy group at a time.
The root manager owns the VM/global lock and supplies a registered SharedSender
and Resources. An Opus experiment needs its OWN new approval, output and budget.
No import or helper below starts a model, container, VM or root manager.
"""
from __future__ import annotations

import asyncio
import copy
from dataclasses import replace
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import time
import tomllib
from .common import HERE, ROOT
from .shutdown import StopControl, StopRequested, StopSender, guard_transport

SCOPE = "shared_opus_run_once"
ROUTE = "opus"
ROUTE_API_CAP = ROUTE_CONTAINER_CAP = 4
CONTAINER_MEMORY_MB = 2048
OLD_RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
OLD_OUTPUTS = (OLD_RUNTIME/"share-as-you-go-gate1",OLD_RUNTIME/"share-as-you-go-v2",OLD_RUNTIME/"share-as-you-go-v3",OLD_RUNTIME/"share-as-you-go-v4",OLD_RUNTIME/"share-as-you-go-v5",OLD_RUNTIME/"share-as-you-go-v6",OLD_RUNTIME/"share-as-you-go-v7",OLD_RUNTIME/"share-as-you-go-v8")


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def native_manifest_path(bundle_or_manifest):
    """Old approvals use a manifest file; shared v1 originally assumed a directory."""
    path=Path(bundle_or_manifest).resolve()
    if path.is_dir():
        path=path/"BUNDLE_MANIFEST.json"
    if path.name!="BUNDLE_MANIFEST.json" or not path.is_file():
        raise RuntimeError("Native setup requires a bundle directory or its BUNDLE_MANIFEST.json")
    return path


def preflight_install(approval, *, tmux_module=None):
    """Pure offline installation contract check, suitable before manager registration.

    Accept an approval dict or its JSON path. Actual Bundle loading verifies the
    pinned manifest, local Packages index and every listed package hash. Only
    TmuxSession methods are patched in memory; no session/environment starts.
    Manager should invoke --preflight in a fresh child to isolate that patch.
    """
    a=approval if isinstance(approval,dict) else _read(approval)
    manifest=native_manifest_path(a["native_setup_bundle"])
    expected=a["native_setup_bundle_sha256"]
    if sha(manifest)!=expected:
        raise RuntimeError("Native setup manifest hash mismatch")
    bound=dict(a.get("files",{}))
    if a.get("base_freeze_path"):
        base=Path(a["base_freeze_path"])
        if sha(base)!=a["base_freeze_sha256"]:
            raise RuntimeError("Base immutable freeze changed")
        bound.update(_read(base)["files"])
    normalized={str(Path(p).resolve()):h for p,h in bound.items()}
    if normalized.get(str(manifest))!=expected:
        raise RuntimeError("Native setup manifest is not freeze-bound")
    from terminal_bench_continuous_memory_executor_v1.post_run_repairs.native_setup_v1.native_setup_patch import install_native_setup_patch
    install_native_setup_patch(manifest,expected_manifest_sha256=expected,tmux_module=tmux_module)
    return {"native_manifest_path":str(manifest),"manifest_sha256":expected,
            "bundle_checked":True,"installed_in_memory":True,
            "model_requests":0,"environments_started":0}


def _run_id(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,15}",value):
        raise ValueError("A new 1-16 character lowercase run_id is required")
    return value


def trial_prefix(run_id):
    return "shared-opus-"+_run_id(run_id)+"-"


def container_names(manifest):
    meta=manifest["shared_adapter"]
    return [trial_prefix(meta["run_id"])+p["position_id"]+"__env" for p in manifest["task_manifest"]["positions"]]


def adapt_manifest(original, *, version, run_id, output, runtime_root):
    """Pure new-protocol draft; does not mutate or authorize the original plan.

    v2 retains its public 32768/12288 caps, but sequential groups double the old
    two-group worst-case work time. Token/request maxima are recomputed, not
    silently borrowed. Resource queueing consumes this bounded new work budget.
    """
    # v1.7: v6 is v5 with twice the task time and replies (3,600 s, 64); the adapter reads both from the
    # manifest (deadlines, budget) and the position wall from the runner module, so nothing else changes.
    # v1.9: v7 is v6 with the agent's turn limit fixed; v8 drops the reply cap and per-run budgets and
    # replies up to 32,768 tokens (user, 2026-10-26). Both read time and budgets from the manifest.
    if version not in ("v1","v2","v3","v4","v5","v6","v7","v8"):
        raise ValueError("Only explicitly reviewed v1/v2/v3/v4/v5/v6/v7/v8 interfaces are supported")
    _run_id(run_id)
    out,assets=Path(output).resolve(),Path(runtime_root).resolve()
    if any(out==p.resolve() or out.is_relative_to(p.resolve()) for p in OLD_OUTPUTS+(assets,)):
        raise ValueError("A new independent output outside old runtime trees is required")
    m=copy.deepcopy(original)
    plan=m["task_manifest"]
    expected_model={"model_id":"MiniMaxAI/MiniMax-M3.1-Flash","alias":"minimax","reasoning_effort":"high"}
    if any(m.get("model",{}).get(k)!=v for k,v in expected_model.items()):
        raise ValueError("Only the reviewed MiniMax-M3.1-Flash/high model is supported")
    execution=plan["execution"]
    expected_caps={"v1":(15360,8192),"v2":(32768,12288),"v3":(32768,10240),"v4":(32768,8192),"v5":(32768,8192),"v6":(32768,8192),"v7":(32768,8192),"v8":(32768,32768)}[version]
    if (execution["input_cap"],execution["output_cap"])!=expected_caps:
        raise ValueError("Unexpected base model caps; review as a separate protocol")
    positions=plan["positions"]
    ids=[p["position_id"] for p in positions]
    if len(set(ids))!=len(ids) or any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}",p) for p in ids):
        raise ValueError("Unique safe position IDs required")
    if any(len(trial_prefix(run_id)+p+"__env")>63 for p in ids):
        raise ValueError("Use a shorter run ID to preserve exact container ownership names")
    seen=[]
    for group in plan["groups"]:
        if len(group["position_ids"])!=4 or group.get("workers",4)!=4:
            raise ValueError("This adapter preserves four-copy groups, not a new team size")
        seen.extend(group["position_ids"])
    if sorted(seen)!=sorted(ids):
        raise ValueError("Each position must belong to one four-copy group")
    calls=len(positions)*execution["actor_calls_max"]
    technical=original["budget"]["technical_calls"]
    technical_output=1024 if version=="v1" else execution["output_cap"]
    budget=copy.deepcopy(original["budget"])
    budget.update(model_calls_max=calls+technical,
                  input_tokens_reserved_max=(calls+technical)*execution["input_cap"],
                  output_tokens_reserved_max=calls*execution["output_cap"]+technical*technical_output,
                  overall_wall_seconds=len(plan["groups"])*budget["group_wall_seconds"]+technical*600,
                  technical_wall_allowance_seconds=technical*600,
                  role_call_caps={"evaluation":calls,"technical":technical})
    budget["hard_token_reservation"]=budget["input_tokens_reserved_max"]+budget["output_tokens_reserved_max"]
    context=4*sum(expected_caps)
    execution.update(max_containers=4,max_api_lanes=4,groups_in_parallel=1)
    if "settings" in plan:
        plan["settings"].update(containers=4,lanes=4,groups_in_parallel=1,context_budget=context)
    plan["budget"]=copy.deepcopy(budget)
    plan["budget_reference"]={"notice":"Not valid for this adapter; only the explicit recomputed budget applies"}
    m["budget"]=budget
    m["shared_adapter"]={"schema":1,"scope":SCOPE,"route":ROUTE,"run_id":run_id,"base_version":version,
        "base_manifest_sha256":digest(original),"output":str(out),"runtime_root":str(assets),
        "groups_in_parallel":1,"api_cap":4,"container_cap":4,"container_memory_mb":2048,"cpu":1,
        "local_context_budget":context,"manager_owns_vm":True,"old_supervisor_allowed":False,
        "new_experiment_authorized":False,
        "timing_caveat":"Resource/API queue time is charged; no speedup claim from changed scheduling."}
    return m


def validate_approval(approval_path, *, coordinator_session, validate_registration):
    """Read-only guard before legacy imports, setup, leases or sender use.

    validate_registration(approval,manifest) is supplied by the sole root manager.
    It must verify its frozen allowlist/active session and return True, not merely
    trust fields in this file. This module never manufactures registration.
    """
    if not approval_path or not Path(approval_path).is_file():
        raise RuntimeError("New Opus experiment is NOT authorized: separate launch approval required")
    a=_read(approval_path)
    if a.get("authorized") is not True or a.get("scope")!=SCOPE or a.get("route")!=ROUTE:
        raise RuntimeError("Old route approval does not authorize a shared Opus experiment")
    _run_id(a.get("run_id"))
    if not a.get("confirmation",{}).get("user_message"):
        raise RuntimeError("Direct original user authorization must be recorded")
    session=a.get("coordinator_session",a.get("session_id"))
    if not coordinator_session or session!=coordinator_session or a.get("session_id",session)!=session:
        raise RuntimeError("Wrong root manager session")
    path=Path(a["experiment_manifest_path"]).resolve()
    if sha(path)!=a["experiment_manifest_sha256"]:
        raise RuntimeError("New experiment manifest changed")
    m=_read(path)
    meta=m.get("shared_adapter",{})
    if (meta.get("run_id"),meta.get("scope"),meta.get("route"),meta.get("output"))!=(a["run_id"],SCOPE,ROUTE,a["output"]):
        raise RuntimeError("New route identity/manifest/output mismatch")
    if (meta.get("groups_in_parallel"),meta.get("api_cap"),meta.get("container_cap"),meta.get("container_memory_mb"))!=(1,4,4,2048):
        raise RuntimeError("Opus shared route must stay one group/four API/four 2GiB containers")
    if m["task_manifest"]["execution"].get("max_api_lanes")!=4 or m["task_manifest"]["execution"].get("max_containers")!=4:
        raise RuntimeError("Legacy eight-lane/eight-container execution cannot join")
    b=m["budget"]
    expected={"requests":b["model_calls_max"],"input_tokens":b["input_tokens_reserved_max"],
              "output_tokens":b["output_tokens_reserved_max"],"wall_seconds":b["overall_wall_seconds"]}
    if a.get("budget")!=expected:
        raise RuntimeError("New bounded request/token/time budget must match approval")
    base=Path(a["base_freeze_path"]).resolve()
    if sha(base)!=a["base_freeze_sha256"]:
        raise RuntimeError("Base immutable freeze changed")
    frozen_files=_read(base)["files"]
    if not frozen_files:
        raise RuntimeError("Base immutable freeze must contain source files")
    for raw,expected_hash in frozen_files.items():
        if sha(raw)!=expected_hash:
            raise RuntimeError("Base frozen input changed: "+raw)
    if a.get("adapter_sha256")!=sha(__file__):
        raise RuntimeError("New adapter code must be separately bound, not covered by the old freeze")
    out=Path(a["output"]).resolve()
    if any(out==p.resolve() or out.is_relative_to(p.resolve()) for p in OLD_OUTPUTS+(Path(meta["runtime_root"]),)):
        raise RuntimeError("Cannot reuse old output or source runtime")
    if any((out/n).exists() for n in ("STATUS.json","MANIFEST.json","LIVE_START_CLAIM.json","SHARED_OPUS_START.json")):
        raise RuntimeError("New route output is already claimed; no replay")
    if not callable(validate_registration) or validate_registration(a,m) is not True:
        raise RuntimeError("Run not registered with the unique active root manager")
    return a,m


def validate_task_resources(manifest):
    """Read only public task.toml limits; preserve original limits, never lower Opus."""
    root=Path(manifest["shared_adapter"]["runtime_root"])/"tasks"
    for task_id in manifest["task_manifest"]["tasks"]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+",task_id):
            raise ValueError("Unsafe task ID")
        cfg=tomllib.loads((root/task_id/"task.toml").read_text())["environment"]
        memory=re.fullmatch(r"([0-9]+)([GM])",str(cfg["memory"]).upper())
        mb=int(memory[1])*(1024 if memory[2]=="G" else 1) if memory else 0
        if not 0<mb<=2048 or cfg.get("cpus",1)>1:
            raise RuntimeError("Task exceeds the preregistered 2GiB/1CPU Opus lease")


def preflight_opus(approval_path, *, tmux_module=None):
    """Check all offline Opus bindings before the parent consumes a run ID.

    Parent already checks its trusted enrollment registry/signature and generic
    route approval. This isolated check replaces only *operational* registration
    proof (active ledger, inherited lock and COORDINATED_START), never authorizes
    execution. The real child keeps those original checks in run().
    """
    preliminary=_read(approval_path)
    session=preliminary.get("coordinator_session",preliminary.get("session_id"))

    def validated_by_parent(approval,manifest):
        from .common import verify_files
        verify_files(approval["files"])
        execution=manifest["task_manifest"]["execution"]
        if (approval.get("input_cap"),approval.get("output_cap"))!=(execution["input_cap"],execution["output_cap"]):
            raise RuntimeError("Registered input/output caps differ from the Opus experiment")
        return True  # Offline proof substitution only; no session or registration is created.

    approval,manifest=validate_approval(approval_path,coordinator_session=session,validate_registration=validated_by_parent)
    validate_task_resources(manifest)
    root=Path(manifest["shared_adapter"]["runtime_root"])
    bound=dict(_read(approval["base_freeze_path"])["files"])
    bound.update(approval["files"])
    bound={str(Path(p).resolve()):h for p,h in bound.items()}
    assets=Path(approval.get("model_assets",root/"assets/model")).resolve()
    for required in (assets/"tokenizer.json",assets/"chat_template.jinja",assets.parent.parent/"ASSET_STAGING.json"):
        if bound.get(str(required.resolve()))!=sha(required):
            raise RuntimeError("Model assets/provenance are not freeze-bound")
    legacy=importlib.import_module("share_as_you_go_"+manifest["shared_adapter"]["base_version"]+".runner")
    base_bound={str(Path(p).resolve()):h for p,h in _read(approval["base_freeze_path"])["files"].items()}
    if base_bound.get(str(Path(legacy.__file__).resolve()))!=sha(legacy.__file__):
        raise RuntimeError("Imported legacy runner is not bound by the approved base freeze")
    result=preflight_install(approval,tmux_module=tmux_module)
    result.update(static_approval_checked=True,task_resources_checked=True,
                  model_assets_checked=True,legacy_binding_checked=True,
                  registration_performed=False,experiment_enabled=False)
    return result


def leased_runner_class(legacy_module):
    """Wrap Harbor trial lifecycle, using a root-owned resource pool, no old monitor."""
    class LeasedHarborRunner(legacy_module.ShareHarborRunner):
        def __init__(self,output,task_root,instruction,*,run_id,resources,timeout,stop_control=None):
            super().__init__(output,task_root,instruction)
            self.shared_run_id,self.shared_resources,self.lease_timeout=run_id,resources,timeout
            self.stop_control=stop_control
            self.verification_started=set()

        def config(self,key,position):
            cfg=super().config(key,position)
            cfg.trial_name=trial_prefix(self.shared_run_id)+key
            return cfg

        async def run(self,ctx,key,position,ready):
            if self.stop_control:
                self.stop_control.guard()
            name=trial_prefix(self.shared_run_id)+key+"__env"
            lease=await asyncio.to_thread(self.shared_resources.acquire,self.shared_run_id,name,2048,cpu=1,timeout=self.lease_timeout)
            lease_id=lease.get("lease_id") if isinstance(lease,dict) else getattr(lease,"lease_id",lease)
            if not isinstance(lease_id,str) or not lease_id:
                raise RuntimeError("Root Resources.acquire returned no lease ID")
            try:
                if self.stop_control and self.stop_control.poll():
                    await asyncio.to_thread(self.shared_resources.release,lease_id)
                    raise StopRequested("Coordinator stopped before environment creation")
                result=await (self._run_stop_aware(ctx,key,position,ready) if self.stop_control
                              else super().run(ctx,key,position,ready))
            except BaseException:
                # Native cleanup status is unproven. Root manager must reconcile
                # owned containers before releasing this durable memory lease.
                raise
            else:
                await asyncio.to_thread(self.shared_resources.release,lease_id)
                return result

        async def _run_stop_aware(self,ctx,key,position,ready):
            """Same Harbor lifecycle, with public hooks to skip interrupted grading."""
            from harbor.trial.trial import Trial
            from harbor.trial.hooks import TrialEvent
            config=self.config(key,position)
            legacy_module.save(self.output/"configs"/f"{key}.json",config.model_dump(mode="json"))
            trial=await Trial.create(config)
            async def hook(event):
                phase=event.event.value
                stopped=self.stop_control.poll()
                if phase=="agent-start":
                    self.stop_control.guard()
                    await ready()
                elif phase=="agent-end":
                    ctx.actor_ended(key)
                    if stopped:
                        # Harbor checks disable before starting its verifier.
                        trial.config.verifier.disable=True
                elif phase=="verification-start" and stopped:
                    # Closes the race between agent-end and verifier startup.
                    raise StopRequested("Interrupted trial must not start native verification")
                elif phase=="verification-start":
                    self.verification_started.add(key)
            for event in TrialEvent:
                trial.add_hook(event,hook)
            task=asyncio.create_task(trial.run())
            try:
                try:
                    result=await asyncio.wait_for(asyncio.shield(task),timeout=legacy_module.POSITION_WALL)
                except asyncio.TimeoutError:
                    ctx.fail("shared_opus_trial_soft_deadline")
                    result=await task  # Never cancel an issued HTTP request to enforce a deadline.
            finally:
                directory=self.output/"trials"/config.trial_name
                if directory.exists():
                    legacy_module.archive(directory,self.output/"archives"/f"{key}.zip")
            if self.stop_control.poll():
                ctx.actor_stop[key]="coordinator_stop_interrupted"
                return  # Native result may intentionally be absent; no score is read here.
            if (result.exception_info and result.exception_info.exception_type!="AgentTimeoutError") or result.verifier_result is None:
                raise RuntimeError("native lifecycle incomplete")
    return LeasedHarborRunner


def coordinator_class(legacy_module):
    """Preserve group logic; replace both legacy execute schedulers explicitly."""
    class SharedSequentialCoordinator(legacy_module.Coordinator):
        def status(self,stage=None):
            super().status(stage)
            if getattr(self,"stop_control",None) is not None:
                self.state["terminal_positions"]=sum(e["status"] in ("finished","interrupted_unknown","interrupted") for e in self.state["positions"].values())
                legacy_module.save(self.output/"STATUS.json",self.state)

        def _cooperative_stop(self,request):
            self._cooperative_positions.update(k for k,e in self.state["positions"].items() if e["status"]=="started")
            self.ctx.fail("coordinator_stop_requested")

        async def group(self,group):
            control=getattr(self,"stop_control",None)
            if control is None:
                return await super().group(group)
            control.guard()
            gid,keys=group["group_id"],group["position_ids"]
            self.state["groups"][gid]={"started_at":time.monotonic()}
            self.ctx.events.event("group_started",group_id=gid)
            queue=asyncio.Queue()
            for key in keys:
                queue.put_nowait(key)
            workers=1 if group["arm"]=="serial" else 4
            barrier=asyncio.Barrier(min(workers,len(keys))) if workers>1 else None
            shared_start={}
            async def one(key,first):
                entry=self.state["positions"][key]
                entry.update(status="started",environment_started_at=time.monotonic())
                async def ready():
                    control.guard()
                    if first and barrier:
                        await barrier.wait()
                    control.guard()
                    at=shared_start.setdefault("at",time.monotonic()) if first else time.monotonic()
                    entry["started_at"]=at
                    self.ctx.deadlines[key]=at+self.manifest["task_manifest"]["execution"]["actor_timeout_seconds"]
                    self.ctx.events.event("position_started",group_id=gid,position=key,started_at=at)
                try:
                    await self.runner.run(self.ctx,key,self.ctx.positions[key],ready)
                    if key in self._cooperative_positions or control.poll():
                        self._cooperative_positions.add(key)
                        entry["status"]="interrupted"
                    else:
                        entry["status"]="interrupted_unknown" if self.transport.position_unknown(key) or self.ctx.fatal else "finished"
                except StopRequested:
                    self._cooperative_positions.add(key)
                    entry["status"]="interrupted"
                    self.ctx.actor_stop[key]="coordinator_stop_interrupted"
                    if barrier:
                        await barrier.abort()
                except Exception as exc:
                    entry.update(status="interrupted" if control.poll() else "interrupted_unknown",error=type(exc).__name__)
                    if control.requested:
                        self._cooperative_positions.add(key)
                    else:
                        self.ctx.fail("trial_infrastructure_error",exc)
                    if barrier:
                        await barrier.abort()
                finally:
                    self.ctx.actor_ended(key)
                    entry.update(ended_at=time.monotonic(),reason=self.ctx.actor_stop.get(key,"unknown"))
                    self.status()
                    self.ctx.events.event("position_ended",group_id=gid,position=key,**entry)
            async def worker():
                first=True
                while not queue.empty() and not control.poll() and not self.ctx.fatal and not self.transport.budget.poisoned:
                    await one(queue.get_nowait(),first)
                    first=False
            tasks=[asyncio.create_task(worker()) for _ in range(min(workers,len(keys)))]
            joined=asyncio.gather(*tasks,return_exceptions=True)
            try:
                await asyncio.wait_for(asyncio.shield(joined),self.manifest["budget"]["group_wall_seconds"])
            except asyncio.TimeoutError:
                self.ctx.fail("shared_opus_group_soft_deadline")
                await joined  # Manager owns bounded escalation; do not cancel child HTTP.
            finally:
                await joined
                self.state["groups"][gid]["ended_at"]=time.monotonic()
                self.ctx.events.event("group_ended",group_id=gid)

        async def execute(self):
            control=getattr(self,"stop_control",None)
            self._cooperative_positions=set()
            if control:
                control.on_stop=self._cooperative_stop
                await control.start()
                control.ready(route="opus")
                guard_transport(self.transport,control)
            previous=legacy_module.library_runtime.CURRENT
            legacy_module.library_runtime.CURRENT=self.ctx
            legacy_module.save(self.output/"MANIFEST.json",self.manifest)
            self.ctx.events.event("plan_bound",manifest_sha256=legacy_module.digest(self.manifest))
            try:
                self.status("technical")
                if control is None or not control.poll():
                    await legacy_module.technical_gate(self.transport,self.output)
                self.status("groups")
                for group in self.manifest["task_manifest"]["groups"]:
                    if self.ctx.fatal or self.transport.budget.poisoned or (control and control.poll()):
                        break
                    await self.group(group)
            except Exception as exc:
                self.ctx.fail("shared_opus_controller_exception",exc)
            finally:
                try:
                    await self.transport.drain()
                finally:
                    legacy_module.library_runtime.CURRENT=previous
            self.state["complete"]=not self.ctx.fatal and all(e["status"] in ("finished","interrupted_unknown") for e in self.state["positions"].values())
            for key in self._cooperative_positions:
                self.state["positions"][key].update(status="interrupted",cooperative_stop=True)
            self.status("reporting")
            now=time.monotonic()
            for group in self.manifest["task_manifest"]["groups"]:
                self.state["groups"].setdefault(group["group_id"],{"started_at":now,"ended_at":now})
            read_score=None if self.synthetic else lambda key:legacy_module._result_reward(self.output,key,self.state["positions"][key])
            report=legacy_module.finalize(self.output,self.manifest,self.state,self.transport.snapshot(),synthetic=self.synthetic,read_score=read_score)
            if control and control.poll():
                finished=sum(e["status"]=="finished" for e in self.state["positions"].values())
                verification_started=getattr(self.runner,"verification_started",None)
                native_executed=True if finished else (False if verification_started==set() or not self._cooperative_positions else None)
                report["cooperative_stop"]={"requested":True,"interrupted_positions":sorted(self._cooperative_positions),
                    "model_request_outcomes":"Unchanged; use transport/broker ledger, not task interruption status."}
                report.setdefault("evaluation",{}).update(interrupted_positions_score_read=0,
                    native_grading_executed=False if self.synthetic else native_executed,
                    native_verification_started_positions=None if verification_started is None else sorted(verification_started),
                    native_execution_caveat="Verification entered before stop may finish; interrupted results are not read. Null means execution not established.")
                legacy_module.save(self.output/"REPORT.json",report)
            self.status("complete" if self.state["complete"] else "stopped_requires_review")
            if control and control.poll():
                control.ack(public_locks=[self.output/"PUBLIC_LOCK.json"],reports=[self.output/"REPORT.json"],drained=True,
                    score_policy="Only previously finished positions read after public lock; interrupted positions unscored.",
                    positions={k:e["status"] for k,e in self.state["positions"].items()})
            return report
    return SharedSequentialCoordinator


def build_components(approval_path, *, coordinator_session, validate_registration,
                     shared_sender, estimator, resources, setup_environment,stop_control=None):
    """Construct only under a validated new manager session. No VM ownership here.

    Caller constructs SharedSender(socket_path, run_id=..., connection_nonce=...)
    after broker preregistration. setup_environment(runtime_root) configures the
    child process and installs only frozen native setup assets; never starts VM.
    Run each route in its own child process (legacy CURRENT/model overrides are
    process globals). This function does not register or authorize a run.
    """
    a,m=validate_approval(approval_path,coordinator_session=coordinator_session,validate_registration=validate_registration)
    if getattr(shared_sender,"run_id",None)!=a["run_id"] or not callable(getattr(shared_sender,"send",None)):
        raise RuntimeError("A registered per-run SharedSender is required; no local NRPSender")
    if not callable(setup_environment):
        raise RuntimeError("Frozen native setup callback required")
    validate_task_resources(m)
    legacy=importlib.import_module("share_as_you_go_"+m["shared_adapter"]["base_version"]+".runner")
    if _read(a["base_freeze_path"])["files"].get(str(Path(legacy.__file__).resolve()))!=sha(legacy.__file__):
        raise RuntimeError("Imported legacy runner is not bound by the approved base freeze")
    root=Path(m["shared_adapter"]["runtime_root"])
    setup_environment(root)  # Offline install/source checks must not consume the one-shot claim.
    output=Path(a["output"])
    output.mkdir(parents=True,exist_ok=True)
    with (output/"SHARED_OPUS_START.json").open("x",encoding="utf-8") as start:
        json.dump({"scope":SCOPE,"run_id":a["run_id"],"coordinator_session":coordinator_session,
                   "approval_sha256":sha(approval_path),"manifest_sha256":digest(m)},start,sort_keys=True)
        start.flush()
        os.fsync(start.fileno())
    legacy.model.apply()
    context=m["shared_adapter"]["local_context_budget"]
    profile=replace(legacy.screen_profile() if m["shared_adapter"]["base_version"]=="v1" else legacy.share_profile(),context_budget=context)
    core,controller=legacy.build_admission({"lanes":4,"lanes_floor":1,"context_budget":context,
        "reservation":"prompt_plus_cap","output_tokens_per_window":200000,"min_gap_s":0.0})
    # ScreenTransport has four-lane unknown retention; v2.ShareTransport reads the
    # original settings.LANES=8 and must not be used for the four-lane adapter.
    from continuous_memory_executor_v2_1_1.nrp_profile import load_carryover
    transport=legacy.ScreenTransport(profile,Path(a["output"])/"transport",budget=legacy.transport_budget(m),
        tokenizer=estimator,sender=legacy.ConfirmedSender(shared_sender),admission_core=core,controller=controller,ledger=load_carryover())
    runner=leased_runner_class(legacy)(a["output"],root/"tasks",m["task_manifest"]["instruction_suffix"],
        run_id=a["run_id"],resources=resources,timeout=m["budget"]["group_wall_seconds"],stop_control=stop_control)
    return transport,runner,coordinator_class(legacy),m


async def run(approval_path):
    """Root-manager child entry, never a standalone VM/API owner.

    Future authorized Opus approvals additionally carry manager's generic fields:
    session_id/socket/resources_db/connection_nonce/files/input_cap/output_cap,
    model_assets and frozen native_setup_bundle + native_setup_bundle_sha256.
    Merely installing this CLI does not register or authorize any experiment.
    """
    if not approval_path or not Path(approval_path).is_file():
        raise RuntimeError("New Opus experiment is NOT authorized: separate launch approval required")
    approval_path=Path(approval_path).resolve()
    preliminary=_read(approval_path)
    if preliminary.get("authorized") is not True or preliminary.get("scope")!=SCOPE:
        raise RuntimeError("New Opus experiment is NOT authorized")
    expected_session=os.environ.get("SHARED_NRP_SESSION")

    def registered(approval,manifest):
        if os.environ.get("SHARED_NRP_RUN_ID")!=approval["run_id"] or not expected_session or approval.get("session_id")!=expected_session:
            return False
        from skill_sharing_v1.supervise import verify_inherited_lock
        from .common import verify_files
        verify_inherited_lock()  # Read-only descriptor proof; never run an old supervisor.
        verify_files(approval["files"])
        claim=_read(Path(approval["output"])/"COORDINATED_START.json")
        if (claim.get("run_id"),claim.get("session_id"),claim.get("approval_sha256"))!=(approval["run_id"],expected_session,sha(approval_path)):
            return False
        execution=manifest["task_manifest"]["execution"]
        if (approval.get("input_cap"),approval.get("output_cap"))!=(execution["input_cap"],execution["output_cap"]):
            return False
        return True

    approval,manifest=validate_approval(approval_path,coordinator_session=expected_session,validate_registration=registered)
    from .client import SharedSender
    from .resources import Resources
    from skill_sharing_v1.model_io import ModelIO
    control=StopControl(approval["output"],session_id=expected_session,run_id=approval["run_id"])
    sender=StopSender(SharedSender(approval["socket"],run_id=approval["run_id"],connection_nonce=approval["connection_nonce"],
        journal_path=Path(approval["output"])/"transport/shared_sender_requests.jsonl"),control)
    transport=None
    try:
        if not await sender.status():
            raise RuntimeError("Broker has not registered this Opus run")
        root=Path(manifest["shared_adapter"]["runtime_root"])
        assets=Path(approval.get("model_assets",root/"assets/model")).resolve()
        bound=dict(_read(approval["base_freeze_path"])["files"])
        bound.update(approval["files"])
        for required in (assets/"tokenizer.json",assets/"chat_template.jinja",assets.parent.parent/"ASSET_STAGING.json"):
            if bound.get(str(required.resolve()))!=sha(required):
                raise RuntimeError("Model assets/provenance are not freeze-bound")
        estimator=ModelIO.estimator(assets)
        resources=Resources(approval["resources_db"],expected_session)
        def setup(runtime):
            from continuous_memory_executor_v2_1_1.run import configure_environment
            configure_environment(runtime.parent)
            preflight_install(approval)

        transport,harbor,Coordinator,new_manifest=build_components(approval_path,
            coordinator_session=expected_session,validate_registration=registered,
            shared_sender=sender,estimator=estimator,resources=resources,setup_environment=setup,stop_control=control)
        coordinator=Coordinator(approval["output"],new_manifest,transport,harbor,synthetic=False)
        coordinator.stop_control=control
        await coordinator.execute()
        return 0 if coordinator.state["complete"] and not coordinator.ctx.fatal else 1
    finally:
        try:
            if transport is not None:
                await transport.drain()
                transport.close()
            else:
                sender.close()  # Only this client; never the broker's sole NRPSender.
        finally:
            await control.close()


# v1.19 (Claude, 2026-10-27; user: "他跑了吗，他要是没跑你可以先跑"): an approval that names an opus_runner runs
# the RSIAgent pilot through that package's own entry (rsi_share_v3/adapter.py), bound like a legacy run's base
# freeze: the approval names the package's FREEZE.json and lists its files, this adapter's hash and this
# coordinator. The entry gets the same SharedSender, leases and stop control as every route. An approval
# without opus_runner takes the legacy share_as_you_go path unchanged.
RSI_RUNNER = re.compile(r"rsi_share_v[0-9]{1,2}")
# v1.20 (Claude, 2026-10-29; user: "我们现在既然不用nrp就不要这个限制，但是你也保留一下"): a pilot approval may name
# model_route "direct_provider" (rsi_share_v7: GPT-6 Luna through model_providers_v1); the entry rechecks the route,
# the profile and this activation's direct_model_provider_allowed (model_route.check). The legacy share_as_you_go
# path sends through the NRP broker, so it stays an nrp run.


def rsi_runner(approval_path):
    """The pilot entry module an approval names, after its binding checks; None for a legacy approval."""
    from .model_route import check as check_model_route, model_route
    a=_read(approval_path)
    if "opus_runner" not in a:
        if model_route(a)!="nrp":
            raise RuntimeError("The share_as_you_go path sends through the NRP broker; a direct-provider run needs an opus_runner")
        return None
    name=a["opus_runner"]
    if not isinstance(name,str) or not RSI_RUNNER.fullmatch(name):
        raise RuntimeError("Unreviewed Opus runner")
    if a.get("authorized") is not True or a.get("scope")!=SCOPE or a.get("route")!=ROUTE:
        raise RuntimeError("Old route approval does not authorize a shared Opus experiment")
    _run_id(a.get("run_id"))
    if not a.get("confirmation",{}).get("user_message"):
        raise RuntimeError("Direct original user authorization must be recorded")
    freeze=ROOT/name/"FREEZE.json"
    entry=a.get("entrypoint",{})
    if (entry.get("module")!=name+".adapter" or entry.get("freeze_path")!=str(freeze)
            or not freeze.is_file() or entry.get("freeze_sha256")!=sha(freeze)
            or a.get("files",{}).get(str(freeze))!=entry["freeze_sha256"]):
        raise RuntimeError("Pilot freeze binding changed")
    if a.get("adapter_sha256")!=sha(__file__):
        raise RuntimeError("New adapter code must be separately bound, not covered by the old freeze")
    cfg=_read(HERE/"ACTIVATION.json")
    if ((a.get("session_id"),a.get("socket"),a.get("resources_db"),a.get("coordinator_freeze_sha256"))
            !=(cfg["session_id"],cfg["socket"],cfg["resources_db"],cfg["freeze_sha256"])):
        raise RuntimeError("Run not bound to this sole coordinator")
    check_model_route(a,cfg)
    import importlib.util
    spec=importlib.util.find_spec(name+".adapter")
    if spec is None or Path(spec.origin).resolve()!=(ROOT/name/"adapter.py").resolve():
        raise RuntimeError("Shadowed pilot entry")
    module=importlib.import_module(name+".adapter")
    module.preflight(a)
    return module


def main():
    import argparse
    parser=argparse.ArgumentParser(description="New registered Opus run only; never invoke old supervisor")
    parser.add_argument("--approval",required=True)
    parser.add_argument("--preflight",action="store_true",help="All offline Opus bindings plus native installation; no run registration or claim")
    args=parser.parse_args()
    try:
        runner=rsi_runner(args.approval)
        if runner is not None:
            if args.preflight:
                print(json.dumps(dict(passed=True,route=ROUTE,runner=runner.RUNNER,model_calls=0,container_calls=0),
                                 sort_keys=True))
                return 0
            return asyncio.run(runner.run(args.approval))
        if args.preflight:
            print(json.dumps(preflight_opus(args.approval),sort_keys=True))
            return 0
        return asyncio.run(run(args.approval))
    except RuntimeError as exc:
        parser.exit(1,"Opus adapter refused: "+str(exc)+"\n")


if __name__=="__main__":
    raise SystemExit(main())

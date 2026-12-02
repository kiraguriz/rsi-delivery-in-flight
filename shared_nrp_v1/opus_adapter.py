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

SCOPE = "shared_opus_run_once"
ROUTE = "opus"
ROUTE_API_CAP = ROUTE_CONTAINER_CAP = 4
CONTAINER_MEMORY_MB = 2048
OLD_RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
OLD_OUTPUTS = (OLD_RUNTIME/"share-as-you-go-gate1",OLD_RUNTIME/"share-as-you-go-v2")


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
    if version not in ("v1","v2"):
        raise ValueError("Only explicitly reviewed v1/v2 interfaces are supported")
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
    expected_caps=(15360,8192) if version=="v1" else (32768,12288)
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


def leased_runner_class(legacy_module):
    """Wrap Harbor trial lifecycle, using a root-owned resource pool, no old monitor."""
    class LeasedHarborRunner(legacy_module.ShareHarborRunner):
        def __init__(self,output,task_root,instruction,*,run_id,resources,timeout):
            super().__init__(output,task_root,instruction)
            self.shared_run_id,self.shared_resources,self.lease_timeout=run_id,resources,timeout

        def config(self,key,position):
            cfg=super().config(key,position)
            cfg.trial_name=trial_prefix(self.shared_run_id)+key
            return cfg

        async def run(self,ctx,key,position,ready):
            name=trial_prefix(self.shared_run_id)+key+"__env"
            lease=await asyncio.to_thread(self.shared_resources.acquire,self.shared_run_id,name,2048,cpu=1,timeout=self.lease_timeout)
            lease_id=lease.get("lease_id") if isinstance(lease,dict) else getattr(lease,"lease_id",lease)
            if not isinstance(lease_id,str) or not lease_id:
                raise RuntimeError("Root Resources.acquire returned no lease ID")
            try:
                result=await super().run(ctx,key,position,ready)
            except BaseException:
                # Native cleanup status is unproven. Root manager must reconcile
                # owned containers before releasing this durable memory lease.
                raise
            else:
                await asyncio.to_thread(self.shared_resources.release,lease_id)
                return result
    return LeasedHarborRunner


def coordinator_class(legacy_module):
    """Preserve group logic; replace both legacy execute schedulers explicitly."""
    class SharedSequentialCoordinator(legacy_module.Coordinator):
        async def execute(self):
            previous=legacy_module.library_runtime.CURRENT
            legacy_module.library_runtime.CURRENT=self.ctx
            legacy_module.save(self.output/"MANIFEST.json",self.manifest)
            self.ctx.events.event("plan_bound",manifest_sha256=legacy_module.digest(self.manifest))
            try:
                self.status("technical")
                await legacy_module.technical_gate(self.transport,self.output)
                self.status("groups")
                for group in self.manifest["task_manifest"]["groups"]:
                    if self.ctx.fatal or self.transport.budget.poisoned:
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
            self.status("reporting")
            now=time.monotonic()
            for group in self.manifest["task_manifest"]["groups"]:
                self.state["groups"].setdefault(group["group_id"],{"started_at":now,"ended_at":now})
            read_score=None if self.synthetic else lambda key:legacy_module._result_reward(self.output,key,self.state["positions"][key])
            report=legacy_module.finalize(self.output,self.manifest,self.state,self.transport.snapshot(),synthetic=self.synthetic,read_score=read_score)
            self.status("complete" if self.state["complete"] else "stopped_requires_review")
            return report
    return SharedSequentialCoordinator


def build_components(approval_path, *, coordinator_session, validate_registration,
                     shared_sender, estimator, resources, setup_environment):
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
    output=Path(a["output"])
    output.mkdir(parents=True,exist_ok=True)
    with (output/"SHARED_OPUS_START.json").open("x",encoding="utf-8") as start:
        json.dump({"scope":SCOPE,"run_id":a["run_id"],"coordinator_session":coordinator_session,
                   "approval_sha256":sha(approval_path),"manifest_sha256":digest(m)},start,sort_keys=True)
        start.flush()
        os.fsync(start.fileno())
    legacy=importlib.import_module("share_as_you_go_"+m["shared_adapter"]["base_version"]+".runner")
    if _read(a["base_freeze_path"])["files"].get(str(Path(legacy.__file__).resolve()))!=sha(legacy.__file__):
        raise RuntimeError("Imported legacy runner is not bound by the approved base freeze")
    root=Path(m["shared_adapter"]["runtime_root"])
    setup_environment(root)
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
        run_id=a["run_id"],resources=resources,timeout=m["budget"]["group_wall_seconds"])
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
    sender=SharedSender(approval["socket"],run_id=approval["run_id"],connection_nonce=approval["connection_nonce"],
        journal_path=Path(approval["output"])/"transport/shared_sender_requests.jsonl")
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
        bundle=Path(approval["native_setup_bundle"]).resolve()
        native_manifest=bundle/"BUNDLE_MANIFEST.json"
        if bound.get(str(native_manifest))!=sha(native_manifest) or sha(native_manifest)!=approval["native_setup_bundle_sha256"]:
            raise RuntimeError("Native setup bundle is not freeze-bound")

        def setup(runtime):
            from continuous_memory_executor_v2_1_1.run import configure_environment
            from terminal_bench_continuous_memory_executor_v1.post_run_repairs.native_setup_v1.native_setup_patch import install_native_setup_patch
            configure_environment(runtime.parent)
            install_native_setup_patch(bundle,expected_manifest_sha256=approval["native_setup_bundle_sha256"])

        transport,harbor,Coordinator,new_manifest=build_components(approval_path,
            coordinator_session=expected_session,validate_registration=registered,
            shared_sender=sender,estimator=estimator,resources=resources,setup_environment=setup)
        coordinator=Coordinator(approval["output"],new_manifest,transport,harbor,synthetic=False)
        await coordinator.execute()
        return 0 if coordinator.state["complete"] and not coordinator.ctx.fatal else 1
    finally:
        if transport is not None:
            await transport.drain()
            transport.close()
        else:
            sender.close()  # Closes only this client, never the broker's sole NRPSender.


def main():
    import argparse
    parser=argparse.ArgumentParser(description="New registered Opus run only; never invoke old supervisor")
    parser.add_argument("--approval",required=True)
    args=parser.parse_args()
    try:
        return asyncio.run(run(args.approval))
    except RuntimeError as exc:
        parser.exit(1,"Opus adapter refused: "+str(exc)+"\n")


if __name__=="__main__":
    raise SystemExit(main())

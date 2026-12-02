"""Screen2: the 12-task, 3-run no-note screening rerun on MiniMax-M3.1-Flash (reasoning_effort high).

screen1's first launch stopped on its first technical request: NRP now serves MiniMax-M3.1-Flash
and MiniMax-M2.7 is gone. This package reuses screen1's plan, transport (a remote unknown stays
local to its position), coordinator, adapter and report unchanged. It differs only in:
  * the model (model.py): alias, reasoning_effort, identity check, template-aware estimator;
  * its runtime root and pinned assets (stage_runtime.py), trial names, its own approval, freeze
    and one-shot claim files, and its launch shell (supervise.py).

Offline:  python -B -m nonsecurity_screen2.screen2 --prepare
          python -B -m nonsecurity_screen2.screen2 --synthetic --output <dir>
Live:     refused unless LIVE_APPROVAL.json and FREEZE.json exist here (written only after
          the user authorizes the rerun).
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import time
from pathlib import Path

from continuous_memory_executor_v2_1_1.common import claim, digest, save, utc
from continuous_memory_executor_v2_1_1.runners import mock_model
from nonsecurity_screen1 import screen1
from nonsecurity_screen1.screen1 import ScreenCoordinator, ScreenHarborRunner, ScreenTransport, screen_profile
from . import model

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = HERE / "plans" / "TASK_MANIFEST_screen2.json"
RUNTIME_ROOT = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1/nonsecurity-screen2")
SCOPE = "nonsecurity_screen2_once"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_plan():
    """screen1's 36 positions, seeds and order; only the labels and the model record change."""
    tm = screen1.make_plan()
    for p in tm["positions"]:
        p["run_id"] = "screen2"
    tm.update(schema_version="nonsecurity-screen2/1", plan="screen2", model=model.describe())
    return tm


def execution_manifest(tm):
    manifest = screen1.execution_manifest(tm)
    manifest["model"] = model.describe()
    return manifest


class Screen2HarborRunner(ScreenHarborRunner):
    def trial_name(self, key):
        return "screen2-" + key.lower().replace("_", "-")


def synthetic_handler(body, attempt):
    """mock_model, but a request must carry the new model settings and a reply names the new model."""
    if body.get("model") != model.ALIAS or body.get("chat_template_kwargs") != {
            "reasoning_effort": model.REASONING_EFFORT}:
        return {"status": 400, "headers": {}, "body": {"error": "synthetic: request lacks the screen2 model settings"}}
    response = mock_model(body, attempt)
    response["body"]["model"] = model.MODEL_ID
    return response


def build_synthetic(output, manifest):
    model.apply()
    return screen1.build_synthetic(output, manifest, synthetic_handler)


# ---------------------------------------------------------------- live (closed until approval)

def freeze_manifest(runtime_root):
    """Everything a live screen2 run depends on (task tests are hashed as opaque bytes)."""
    runtime_root = Path(runtime_root)
    tm = json.loads(PLAN.read_text())
    s1, v211, v1 = ROOT / "nonsecurity_screen1", ROOT / "continuous_memory_executor_v2_1_1", \
        ROOT / "terminal_bench_continuous_memory_executor_v1"
    files = sorted({*HERE.glob("*.py"), *HERE.glob("tests/*.py"), *HERE.glob("plans/*.json"),
                    s1 / "__init__.py", s1 / "screen1.py", s1 / "agent.py", *v211.glob("*.py"), v1 / "prompts.py",
                    screen1.CANDIDATES, ROOT / "screening_plan_20261024" / "select_screening.py",
                    ROOT / "nrp_api_v1/nrp_client.py", v1 / "post_run_repairs/native_setup_v1/native_setup_patch.py",
                    *(p for p in (runtime_root / "assets").rglob("*") if p.is_file()),
                    *(p for t in tm["tasks"] for p in (runtime_root / "tasks" / t).rglob("*") if p.is_file())})
    return {"utc": utc(), "files": {str(p): sha(p) for p in files}}


def build_live(output, manifest, approval_path=None, *, containers=4):
    from continuous_memory_executor_v2_1_1.launch_guard import preflight
    from continuous_memory_executor_v2_1_1.nrp_profile import build_admission, load_carryover
    from continuous_memory_executor_v2_1_1.run import configure_environment
    from continuous_memory_executor_v2_1_1.transport import NRPSender, TransportBudget
    approval_path = Path(approval_path or HERE / "LIVE_APPROVAL.json")
    if not approval_path.exists():
        raise SystemExit("Live run refused: no LIVE_APPROVAL.json (written only after the user authorizes screen2)")
    approval = json.loads(approval_path.read_text())
    fields = ("authorized", "scope", "output", "containers", "execution_manifest_sha256", "freeze_sha256",
              "runtime_root", "tokenizer_sha256", "template_sha256", "native_setup_bundle",
              "native_setup_bundle_sha256", "model_id", "model_alias", "reasoning_effort", "hf_revision")
    missing = [k for k in fields if k not in approval]
    if missing:
        raise SystemExit("Live run refused: approval lacks " + ", ".join(missing))
    if approval["authorized"] is not True or approval["scope"] != SCOPE:
        raise SystemExit("Live run refused: exact human authorization for screen2 required")
    if (approval["model_id"], approval["model_alias"], approval["reasoning_effort"], approval["hf_revision"]) != (
            model.MODEL_ID, model.ALIAS, model.REASONING_EFFORT, model.HF_REVISION):
        raise SystemExit("Live run refused: approved model settings differ from model.py")
    if containers != 4 or approval["containers"] != containers:
        raise SystemExit("Live run refused: screening is bound to four containers")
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
    checks = preflight()
    if not checks["ok"]:
        raise SystemExit("Live run refused by preflight: " + json.dumps(checks))
    claim(HERE / "LIVE_START_CLAIM.json", {"output": str(Path(output).resolve()),
                                           "execution_manifest_sha256": digest(manifest)})
    root = Path(approval["runtime_root"])
    configure_environment(root.parent)
    model.apply()
    from terminal_bench_continuous_memory_executor_v1.post_run_repairs.native_setup_v1.native_setup_patch import (
        install_native_setup_patch)
    install_native_setup_patch(approval["native_setup_bundle"],
                               expected_manifest_sha256=approval["native_setup_bundle_sha256"])
    estimator = model.Estimator(root / "assets/model/tokenizer.json", root / "assets/model/chat_template.jinja",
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
    return transport, Screen2HarborRunner(output, root / "tasks", extra_instructions=tm["instruction_suffix"])


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true", help="write the plan")
    mode.add_argument("--synthetic", action="store_true", help="mock runner and synthetic model; no network")
    mode.add_argument("--live", action="store_true", help="NRP and Harbor; needs LIVE_APPROVAL.json")
    mode.add_argument("--freeze", metavar="RUNTIME_ROOT", help="write FREEZE.json (only after authorization)")
    parser.add_argument("--output")
    args = parser.parse_args()
    if args.prepare:
        if (HERE / "FREEZE.json").exists() or (HERE / "LIVE_START_CLAIM.json").exists():
            raise SystemExit("Frozen or claimed screen2: preparation cannot overwrite inputs")
        tm = make_plan()
        save(PLAN, tm)
        print(json.dumps({"positions": len(tm["positions"]), "budget": execution_manifest(tm)["budget"],
                          "model": tm["model"]}))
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
            transport, runner = build_synthetic(output, manifest)
        coordinator = ScreenCoordinator(output, manifest, transport, runner, containers=4, synthetic=args.synthetic)
        asyncio.run(coordinator.execute_bounded())
        transport.close()
        print(json.dumps({"complete": coordinator.state["complete"], "fatal": coordinator.ctx.fatal,
                          "terminal": coordinator.state["terminal_positions"]}))
        if not coordinator.state["complete"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Stage the gate runtime root from screen2's: the three gate tasks, the offline setup bundle and the model assets.

Writes only a new runtime root (default terminal-bench-v1/share-as-you-go-v8) and the
ASSET_STAGING.json receipt here. Every copied file is checked byte for byte against screen2's
staging receipt, so the gate runs the exact task files, tokenizer and template screen2 used;
tests/ stays opaque. No download, model call, VM or container.

    python3 -I -B share_as_you_go_v8/stage_runtime.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
SOURCE = RUNTIME / "nonsecurity-screen2"
SCREEN2_RECEIPT = ROOT / "nonsecurity_screen2" / "ASSET_STAGING.json"
PLAN = HERE / "plans" / "TASK_MANIFEST_v8.json"
DEFAULT_ROOT = RUNTIME / "share-as-you-go-v8"


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def copy_checked(source, target, expected):
    if source.is_symlink() or sha(source) != expected:
        raise ValueError(f"{source} differs from screen2's staged file")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    args = parser.parse_args()
    root = Path(args.root)
    if root.exists():
        raise SystemExit("Runtime root already exists; never replace it: " + str(root))
    staging = root.with_name(root.name + ".staging")
    if staging.exists():
        raise SystemExit("A previous staging attempt is left at " + str(staging) + "; inspect it first")
    receipt2 = json.loads(SCREEN2_RECEIPT.read_text())
    tasks = list(json.loads(PLAN.read_text())["tasks"])
    staging.mkdir(parents=True)
    task_rows = {}
    for task in tasks:
        row = receipt2["tasks"][task]
        for f in row["files"]:
            copy_checked(SOURCE / "tasks" / task / f["path"], staging / "tasks" / task / f["path"], f["sha256"])
        task_rows[task] = row
    for rel, expected in receipt2["native_setup_bundle"]["files"].items():
        copy_checked(SOURCE / "assets/native-setup-noble-v1" / rel, staging / "assets/native-setup-noble-v1" / rel, expected)
    for name, row in receipt2["model_assets"].items():
        copy_checked(SOURCE / "assets/model" / name, staging / "assets/model" / name, row["sha256"])
    shutil.copy2(SOURCE / "assets/model/PROVENANCE.json", staging / "assets/model/PROVENANCE.json")
    os.replace(staging, root)
    receipt = {"utc": datetime.now(timezone.utc).isoformat(), "runtime_root": str(root), "copied_from": str(SOURCE),
               "commit": receipt2["commit"], "tasks": task_rows, "native_setup_bundle": receipt2["native_setup_bundle"],
               "model_assets": receipt2["model_assets"], "reference_solutions_extracted": False,
               "verifier_contents_inspected": False}
    for path in (HERE / "ASSET_STAGING.json", root / "ASSET_STAGING.json"):
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"runtime_root": str(root), "tasks": tasks,
                      "task_files": sum(len(r["files"]) for r in task_rows.values()),
                      "bundle_files": len(receipt2["native_setup_bundle"]["files"]),
                      "model_files": sorted(receipt2["model_assets"])}))


if __name__ == "__main__":
    main()

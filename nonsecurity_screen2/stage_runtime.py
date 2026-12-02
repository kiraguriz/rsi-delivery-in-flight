"""Stage the screen2 runtime root: screen1's 12 task folders and setup bundle, plus MiniMax-M3.1-Flash assets.

Writes only a new runtime root (default terminal-bench-v1/nonsecurity-screen2) and the
ASSET_STAGING.json receipt here. Task files and the offline setup bundle are copied from the
screen1 root and checked byte for byte against screen1's receipt; tests/ stays opaque. The new
model's tokenizer, tokenizer config and chat template come from Hugging Face at a pinned
revision (generation_config.json is kept for the record only).

    python3 -I -B nonsecurity_screen2/stage_runtime.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
SOURCE = RUNTIME / "nonsecurity-screen1"
SCREEN1_RECEIPT = ROOT / "nonsecurity_screen1" / "ASSET_STAGING.json"
DEFAULT_ROOT = RUNTIME / "nonsecurity-screen2"
REPO, REVISION = "MiniMaxAI/MiniMax-M3.1-Flash", "54e4e69dfc452b1e94a426c24a4fdeeaa8e3ad5e"
MODEL_FILES = ("tokenizer.json", "tokenizer_config.json", "chat_template.jinja", "generation_config.json")
FILE_CAP = 64 * 1024 ** 2


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def copy_tasks(dest):
    receipt = json.loads(SCREEN1_RECEIPT.read_text())
    rows = {}
    for task, row in receipt["tasks"].items():
        for f in row["files"]:
            source, target = SOURCE / "tasks" / task / f["path"], dest / task / f["path"]
            if source.is_symlink() or sha(source) != f["sha256"]:
                raise ValueError(f"{task}/{f['path']} differs from screen1's staged file")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        rows[task] = {"task_toml_sha256": row["task_toml_sha256"], "instruction_sha256": row["instruction_sha256"],
                      "files": row["files"]}
    return {"commit": receipt["commit"], "tasks": rows, "copied_from": str(SOURCE / "tasks")}


def copy_bundle(dest):
    source = SOURCE / "assets" / "native-setup-noble-v1"
    if any(p.is_symlink() for p in source.rglob("*")):
        raise ValueError("setup bundle contains a symlink")
    shutil.copytree(source, dest)
    return {"manifest_sha256": sha(dest / "BUNDLE_MANIFEST.json"),
            "files": {str(p.relative_to(dest)): sha(p) for p in sorted(dest.rglob("*")) if p.is_file()}}


def download_model_files(dest):
    dest.mkdir(parents=True)
    provenance = {}
    for name in MODEL_FILES:
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
        with urllib.request.urlopen(url, timeout=120) as response:
            blob = response.read(FILE_CAP + 1)
        if len(blob) > FILE_CAP:
            raise ValueError("model file cap: " + name)
        (dest / name).write_bytes(blob)
        provenance[name] = {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest(), "source": url,
                            "repo": REPO, "revision": REVISION}
    (dest / "PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n")
    return provenance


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
    staging.mkdir(parents=True)
    tasks = copy_tasks(staging / "tasks")
    bundle = copy_bundle(staging / "assets" / "native-setup-noble-v1")
    model = download_model_files(staging / "assets" / "model")
    os.replace(staging, root)
    receipt = {"utc": datetime.now(timezone.utc).isoformat(), "runtime_root": str(root), **tasks,
               "native_setup_bundle": bundle, "model_assets": model,
               "reference_solutions_extracted": False, "verifier_contents_inspected": False}
    for path in (HERE / "ASSET_STAGING.json", root / "ASSET_STAGING.json"):
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"runtime_root": str(root), "tasks": len(tasks["tasks"]),
                      "task_files": sum(len(r["files"]) for r in tasks["tasks"].values()),
                      "bundle_files": len(bundle["files"]),
                      "model_files": {k: v["bytes"] for k, v in model.items()}}))


if __name__ == "__main__":
    main()

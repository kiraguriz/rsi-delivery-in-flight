"""Stage the screening runtime root: the 12 pinned task folders and the MiniMax assets.

Writes only a new runtime root (default terminal-bench-v1/nonsecurity-screen1) and the
ASSET_STAGING.json receipt here. Task files come from laude-institute/terminal-bench-2 at the
plan's pinned commit; only instruction.md, task.toml, environment/ and tests/ are extracted
(no solution/). tests/ is stored as opaque bytes for the native verifier and never read.
Each task.toml must equal the metadata copy the selection used. Assets are copied from
campaign01's runtime and checked against its PROVENANCE.json.

Run (downloads the pinned archive once):
    python3 -I -B nonsecurity_screen1/stage_runtime.py
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import tarfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = HERE / "plans" / "TASK_MANIFEST_screen1.json"
META = ROOT / "terminal_bench_migration_study_20261019" / "sources" / "task_metadata"
RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
SOURCE_ASSETS = RUNTIME / "continuous-memory-v1" / "assets"
DEFAULT_ROOT = RUNTIME / "nonsecurity-screen1"
KEEP = {"instruction.md", "task.toml", "environment", "tests"}
ARCHIVE_CAP = 512 * 1024 ** 2
FILE_CAP, TOTAL_CAP = 128 * 1024 ** 2, 1024 ** 3


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def copy_assets(dest):
    provenance = json.loads((SOURCE_ASSETS / "PROVENANCE.json").read_text())
    for name, row in provenance.items():
        if sha(SOURCE_ASSETS / name) != row["sha256"]:
            raise ValueError("asset differs from its provenance: " + name)
    if any(p.is_symlink() for p in SOURCE_ASSETS.rglob("*")):
        raise ValueError("asset tree contains a symlink")
    shutil.copytree(SOURCE_ASSETS, dest)
    return {str(p.relative_to(dest)): sha(p) for p in sorted(dest.rglob("*")) if p.is_file()}


def stage_tasks(dest, plan):
    tasks, commit = set(plan["tasks"]), plan["task_commit"]
    url = f"https://codeload.github.com/laude-institute/terminal-bench-2/tar.gz/{commit}"
    with urllib.request.urlopen(url, timeout=120) as response:
        blob = response.read(ARCHIVE_CAP + 1)
    if len(blob) > ARCHIVE_CAP:
        raise ValueError("archive cap")
    total = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        for member in archive:
            parts = Path(member.name).parts[1:]
            if len(parts) < 2 or parts[0] not in tasks or parts[1] not in KEEP:
                continue
            if ".." in parts or member.issym() or member.islnk():
                raise ValueError("unsafe archive member: " + member.name)
            if not member.isfile():
                continue
            total += member.size
            if member.size > FILE_CAP or total > TOTAL_CAP:
                raise ValueError("extraction cap")
            target = dest / Path(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
    rows = {}
    for task in sorted(tasks):
        folder = dest / task
        for required in ("instruction.md", "task.toml", "tests/test.sh"):
            if not (folder / required).is_file():
                raise ValueError(f"{task}: missing {required}")
        toml = sha(folder / "task.toml")
        if toml != sha(META / task / "task.toml") or toml != plan["tasks"][task]["task_toml_sha256"]:
            raise ValueError(f"{task}: task.toml differs from the metadata the selection used")
        rows[task] = {"task_toml_sha256": toml, "instruction_sha256": sha(folder / "instruction.md"),
                      "files": [{"path": str(p.relative_to(folder)), "sha256": sha(p), "bytes": p.stat().st_size,
                                 "visibility": "native_verifier_only" if p.relative_to(folder).parts[0] == "tests"
                                 else "public"} for p in sorted(folder.rglob("*")) if p.is_file()]}
    return {"commit": commit, "download_url": url, "download_bytes": len(blob),
            "download_archive_sha256": hashlib.sha256(blob).hexdigest(), "tasks": rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    args = parser.parse_args()
    root = Path(args.root)
    if root.exists():
        raise SystemExit("Runtime root already exists; never replace it: " + str(root))
    plan = json.loads(PLAN.read_text())
    staging = root.with_name(root.name + ".staging")
    if staging.exists():
        raise SystemExit("A previous staging attempt is left at " + str(staging) + "; inspect it first")
    staging.mkdir(parents=True)
    assets = copy_assets(staging / "assets")
    tasks = stage_tasks(staging / "tasks", plan)
    os.replace(staging, root)
    receipt = {"utc": datetime.now(timezone.utc).isoformat(), "runtime_root": str(root),
               "asset_source": str(SOURCE_ASSETS), "assets": assets, **tasks,
               "reference_solutions_extracted": False, "verifier_contents_inspected": False}
    for path in (HERE / "ASSET_STAGING.json", root / "ASSET_STAGING.json"):
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"runtime_root": str(root), "tasks": len(tasks["tasks"]),
                      "task_files": sum(len(r["files"]) for r in tasks["tasks"].values()),
                      "download_bytes": tasks["download_bytes"], "assets": len(assets)}))


if __name__ == "__main__":
    main()

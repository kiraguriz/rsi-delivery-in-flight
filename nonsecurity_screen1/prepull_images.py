"""Pull the 12 screening images into the tb2 VM, record them, and stop the VM again.

Takes the shared global lock without waiting (another holder means: try later, never steal),
starts the tb2 profile only if it is stopped, requires an empty container inventory, pulls
each task's prebuilt image (linux/amd64) and records its id, digest and size under
<runtime root>/image-preflight, then stops the VM and releases the lock. No model call, no
task container and no scoring.

    python3 -I -B nonsecurity_screen1/prepull_images.py
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = HERE / "plans" / "TASK_MANIFEST_screen1.json"
RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
DEFAULT_ROOT = RUNTIME / "nonsecurity-screen1"
COLIMA, DOCKER = "/opt/homebrew/bin/colima", "/opt/homebrew/bin/docker"
ENV = {"LIMA_HOME": str(RUNTIME.parent / "tb2-lima"), "DOCKER_CONFIG": str(RUNTIME / "docker-config"),
       "DOCKER_CONTEXT": "colima-tb2", "DOCKER_DEFAULT_PLATFORM": "linux/amd64",
       "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}


def utc():
    return datetime.now(timezone.utc).isoformat()


def run(argv, timeout, log=None):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env={**os.environ, **ENV})
    if log:
        Path(log).write_text(p.stdout + p.stderr)
    return {"argv": argv, "returncode": p.returncode, "stdout": p.stdout[-4000:], "stderr": p.stderr[-4000:]}


def save(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    args = parser.parse_args()
    root = Path(args.root)
    out = root / "image-preflight"
    if not (root / "tasks").is_dir():
        raise SystemExit("Stage the runtime root first (stage_runtime.py)")
    if out.exists():
        raise SystemExit("image-preflight already exists; never replace it")
    plan = json.loads(PLAN.read_text())
    lock = (RUNTIME / "DUAL_APPROACH.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Global lock is held by another run; not waiting and not stealing it")
    receipt = {"started_utc": utc(), "runtime_root": str(root), "images": {}, "failures": []}
    started_vm = False
    try:
        if run([COLIMA, "status", "--profile", "tb2"], 60)["returncode"] == 0:
            raise RuntimeError("tb2 VM is already running without the lock holder; left untouched")
        receipt["vm_start"] = run([COLIMA, "start", "--profile", "tb2"], 900)
        if receipt["vm_start"]["returncode"]:
            raise RuntimeError("colima start failed")
        started_vm = True
        before = run([DOCKER, "ps", "-aq"], 60)
        receipt["containers_before"] = before["stdout"].split()
        if before["returncode"] or receipt["containers_before"]:
            raise RuntimeError("Container inventory unavailable or not empty; preserved")
        receipt["disk_before"] = run([COLIMA, "ssh", "--profile", "tb2", "--", "df", "-B1", "/var/lib/docker"], 60)
        out.mkdir(parents=True)
        for task, row in plan["tasks"].items():
            image = row["environment"]["docker_image"]
            pull = run([DOCKER, "pull", "--platform", "linux/amd64", image], 3600, log=out / f"{task}.log")
            info = run([DOCKER, "image", "inspect", image], 60)
            if pull["returncode"] or info["returncode"]:
                receipt["failures"].append({"task": task, "image": image, "pull": pull["returncode"],
                                            "inspect": info["returncode"]})
                continue
            x = json.loads(info["stdout"])[0]
            record = {"task": task, "requested": image, "id": x["Id"], "repo_digests": x.get("RepoDigests", []),
                      "size": x["Size"], "os": x["Os"], "architecture": x["Architecture"]}
            save(out / f"{task}.json", record)
            receipt["images"][task] = record
            if record["architecture"] != "amd64":
                receipt["failures"].append({"task": task, "image": image, "architecture": record["architecture"]})
        receipt["containers_after"] = run([DOCKER, "ps", "-aq"], 60)["stdout"].split()
        receipt["disk_after"] = run([COLIMA, "ssh", "--profile", "tb2", "--", "df", "-B1", "/var/lib/docker"], 60)
    except Exception as exc:
        receipt["error"] = type(exc).__name__ + ": " + str(exc)
    finally:
        if started_vm:
            receipt["vm_stop"] = run([COLIMA, "stop", "--profile", "tb2"], 300)
        receipt["finished_utc"] = utc()
        for path in (HERE / "IMAGE_PREPULL.json", root / "IMAGE_PREPULL.json"):
            save(path, receipt)
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    ok = not receipt.get("error") and not receipt["failures"] and len(receipt["images"]) == len(plan["tasks"])
    print(json.dumps({"ok": ok, "images": len(receipt["images"]), "failures": receipt["failures"],
                      "error": receipt.get("error"), "vm_stopped": receipt.get("vm_stop", {}).get("returncode") == 0}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

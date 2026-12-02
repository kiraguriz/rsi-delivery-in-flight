"""Read-only probe of the 12 pulled screening images: OS, and whether tmux/asciinema exist.

Uses campaign01's image-save probe (no container is created or started), under the shared
global lock taken without waiting; starts the stopped tb2 VM and stops it again. Results go
to <runtime root>/image-probe/ and IMAGE_PROBE.json here. Harbor's terminal session needs
tmux and asciinema: images that already have both need no installer; Ubuntu 24.04/amd64
images without them could use the offline package bundle; other images would fall back to
Harbor's network installer, whose failure stops the whole screening batch.

    /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m nonsecurity_screen1.probe_images
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from terminal_bench_continuous_memory_executor_v1.post_run_repairs.native_setup_v1.image_package_probe import probe

from .prepull_images import COLIMA, DEFAULT_ROOT, ENV, PLAN, RUNTIME

HERE = Path(__file__).resolve().parent


def utc():
    return datetime.now(timezone.utc).isoformat()


def colima(*args, timeout=900):
    p = subprocess.run([COLIMA, *args, "--profile", "tb2"], capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, **ENV})
    return {"returncode": p.returncode, "stderr": p.stderr[-2000:]}


def os_release(files):
    text = (files.get("usr/lib/os-release") or files.get("etc/os-release") or {}).get("text", "")
    fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    return fields.get("ID", "").strip('"'), fields.get("VERSION_ID", "").strip('"')


def main():
    root, plan = DEFAULT_ROOT, json.loads(PLAN.read_text())
    out = root / "image-probe"
    if out.exists():
        raise SystemExit("image-probe already exists; never replace it")
    os.environ.update(ENV)
    lock = (RUNTIME / "DUAL_APPROACH.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Global lock is held by another run; not waiting and not stealing it")
    receipt = {"started_utc": utc(), "images": {}}
    started_vm = False
    try:
        if colima("status", timeout=60)["returncode"] == 0:
            raise RuntimeError("tb2 VM is already running without the lock holder; left untouched")
        receipt["vm_start"] = colima("start")
        if receipt["vm_start"]["returncode"]:
            raise RuntimeError("colima start failed")
        started_vm = True
        out.mkdir(parents=True)
        for task, row in plan["tasks"].items():
            result = probe(row["environment"]["docker_image"])
            (out / f"{task}.json").write_text(json.dumps(result, indent=2) + "\n")
            files = result["files"]
            os_id, version = os_release(files)
            receipt["images"][task] = {
                "image": result["image"], "os": os_id, "version": version,
                "tmux": any(k in files for k in ("usr/bin/tmux", "usr/local/bin/tmux")),
                "asciinema": any(k in files for k in ("usr/bin/asciinema", "usr/local/bin/asciinema")),
                "dpkg_packages": len(result["installed_packages"])}
    except Exception as exc:
        receipt["error"] = type(exc).__name__ + ": " + str(exc)
    finally:
        if started_vm:
            receipt["vm_stop"] = colima("stop", timeout=300)
        receipt["finished_utc"] = utc()
        (HERE / "IMAGE_PROBE.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    for task, r in receipt["images"].items():
        print(f"{task:34s} {r['os']:>8s} {r['version']:>6s} tmux={r['tmux']!s:5s} asciinema={r['asciinema']}")
    print(json.dumps({"error": receipt.get("error"), "vm_stopped": receipt.get("vm_stop", {}).get("returncode") == 0}))
    return 1 if receipt.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())

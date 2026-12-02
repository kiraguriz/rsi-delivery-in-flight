"""Time Harbor's own tmux/asciinema install command once per screening image that lacks them.

Harbor runs `apt-get update && apt-get install -y tmux asciinema` with a 120 s command
timeout (240 s for the whole tool step); a missing tmux fails the trial, and screen1 stops
the batch on any infrastructure error. This check runs that exact command in a throwaway
container per image (no task files, no agent, no model, no scoring), four at a time like the
screening's first wave, under the shared global lock taken without waiting, then removes the
containers and stops the VM. Results: IMAGE_INSTALL_CHECK.json here.

    /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m nonsecurity_screen1.install_check
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .prepull_images import COLIMA, DOCKER, ENV, PLAN, RUNTIME

HERE = Path(__file__).resolve().parent
HARBOR_COMMAND = ("DEBIAN_FRONTEND=noninteractive apt-get update && "
                  "DEBIAN_FRONTEND=noninteractive apt-get install -y tmux asciinema")
CHECK = HARBOR_COMMAND + " >/tmp/install.log 2>&1; rc=$?; tail -n 5 /tmp/install.log; echo RC=$rc; tmux -V; asciinema --version"


def utc():
    return datetime.now(timezone.utc).isoformat()


def run(argv, timeout):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env={**os.environ, **ENV})
    return {"returncode": p.returncode, "stdout": p.stdout[-3000:], "stderr": p.stderr[-2000:]}


def check(task, image):
    name = "screen1-installcheck-" + task
    started = time.monotonic()
    try:
        r = run([DOCKER, "run", "--rm", "--name", name, "--platform", "linux/amd64", "--entrypoint", "/bin/sh",
                 image, "-c", CHECK], timeout=600)
    except subprocess.TimeoutExpired:
        run([DOCKER, "rm", "-f", name], 60)
        r = {"returncode": None, "stdout": "", "stderr": "check timeout 600 s"}
    elapsed = time.monotonic() - started
    rc_line = [line for line in r["stdout"].splitlines() if line.startswith("RC=")]
    return task, {"image": image, "elapsed_seconds": round(elapsed, 1),
                  "install_rc": int(rc_line[-1][3:]) if rc_line else None,
                  "tmux": next((line for line in r["stdout"].splitlines() if line.startswith("tmux ")), None),
                  "asciinema": next((line for line in r["stdout"].splitlines() if line.startswith("asciinema ")), None),
                  "within_harbor_120s": elapsed < 120, "output_tail": r["stdout"][-1500:], "stderr": r["stderr"][-500:]}


def main():
    plan = json.loads(PLAN.read_text())
    probe = json.loads((HERE / "IMAGE_PROBE.json").read_text())["images"]
    targets = [(t, plan["tasks"][t]["environment"]["docker_image"]) for t in plan["tasks"]
               if not (probe[t]["tmux"] and probe[t]["asciinema"])]
    os.environ.update(ENV)
    lock = (RUNTIME / "DUAL_APPROACH.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Global lock is held by another run; not waiting and not stealing it")
    receipt = {"started_utc": utc(), "command": HARBOR_COMMAND, "parallel": 4, "images": {}}
    started_vm = False
    try:
        if run([COLIMA, "status", "--profile", "tb2"], 60)["returncode"] == 0:
            raise RuntimeError("tb2 VM is already running without the lock holder; left untouched")
        receipt["vm_start"] = run([COLIMA, "start", "--profile", "tb2"], 900)
        if receipt["vm_start"]["returncode"]:
            raise RuntimeError("colima start failed")
        started_vm = True
        if run([DOCKER, "ps", "-aq"], 60)["stdout"].split():
            raise RuntimeError("Container inventory not empty; preserved")
        with ThreadPoolExecutor(4) as pool:
            for task, result in pool.map(lambda x: check(*x), targets):
                receipt["images"][task] = result
        receipt["containers_after"] = run([DOCKER, "ps", "-aq"], 60)["stdout"].split()
    except Exception as exc:
        receipt["error"] = type(exc).__name__ + ": " + str(exc)
    finally:
        if started_vm and not receipt.get("containers_after"):
            receipt["vm_stop"] = run([COLIMA, "stop", "--profile", "tb2"], 300)
        receipt["finished_utc"] = utc()
        (HERE / "IMAGE_INSTALL_CHECK.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    for task, r in receipt["images"].items():
        print(f"{task:34s} {r['elapsed_seconds']:7.1f}s rc={r['install_rc']} {r['tmux']} | {r['asciinema']}")
    print(json.dumps({"error": receipt.get("error"), "containers_after": receipt.get("containers_after"),
                      "vm_stopped": receipt.get("vm_stop", {}).get("returncode") == 0}))
    return 1 if receipt.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())

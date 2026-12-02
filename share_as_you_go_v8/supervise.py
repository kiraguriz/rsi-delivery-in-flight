"""Launch shell for one authorized share-as-you-go v3 run (settings.CONTAINERS containers).

Copied from share_as_you_go_v2/supervise.py. v3 stops cooperatively: it first writes the run's
STOP_REQUEST.json, which the controller turns into "no new request, no new position", waits up to
STOP_GRACE_SECONDS for the controller to lock its public records and write its report, and only
then terminates the process group. A failing container inventory stops the run only after
MONITOR_FAILURE_SECONDS of consecutive failures; every failure is kept with its detail.
The container cap and the hard deadline come from settings.py and the saved plan. After starting the VM it checks that the plan's tasks'
images recorded in screen1's IMAGE_PREPULL.json are still present with the same IDs before
the controller starts. It takes the
shared global lock without waiting, starts the stopped tb2 VM, requires an empty container
inventory, runs `share_as_you_go_v8.runner --live` under a hard deadline, stops the run if a container it does
not own appears (that container is preserved) or more than settings.CONTAINERS of its own run, removes its own
containers, stops the VM, archives the output and releases the lock. No retry, scoring step or
automatic next run; the runner locks the public mechanism labels before any score is read.
The tasks use prebuilt images, so no build-step containers are tolerated.

    python3 -I -B share_as_you_go_v8/supervise.py --config share_as_you_go_v8/SUPERVISOR_CONFIG.json
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from share_as_you_go_v8 import settings  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = HERE / "plans" / "TASK_MANIFEST_v8.json"
IMAGES = ROOT / "nonsecurity_screen1" / "IMAGE_PREPULL.json"
RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
OUTPUT = RUNTIME / "share-as-you-go-v8" / "run01"
DOCKER, COLIMA = "/opt/homebrew/bin/docker", "/opt/homebrew/bin/colima"
SCOPE, CONTAINERS = "share_as_you_go_v8_once", settings.CONTAINERS


def hard_deadline():
    """The plan's overall work limit plus the controller's finalization."""
    return json.loads(PLAN.read_text())["budget"]["overall_wall_seconds"] + 1800
ENV = {"LIMA_HOME": str(RUNTIME.parent / "tb2-lima"), "DOCKER_CONFIG": str(RUNTIME / "docker-config"),
       "DOCKER_CONTEXT": "colima-tb2", "DOCKER_DEFAULT_PLATFORM": "linux/amd64",
       "XDG_CACHE_HOME": str(RUNTIME / "cache"), "UV_CACHE_DIR": str(RUNTIME / "uv-cache"),
       "PYTHONDONTWRITEBYTECODE": "1", "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def save(path, obj):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, path)


def command(argv, timeout=30):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return {"returncode": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


def expected_trials():
    plan = json.loads(PLAN.read_text())
    return sorted("sayg8-" + p["position_id"] for p in plan["positions"])


def expected_command():
    return [str(RUNTIME / "venv/bin/python"), "-B", "-m", "share_as_you_go_v8.runner", "--live",
            "--output", str(OUTPUT)]


def containers():
    p = command([DOCKER, "ps", "-aq"])
    if p["returncode"]:
        raise RuntimeError(f"Container inventory unavailable (exit {p['returncode']}): " + p["stderr"])
    ids = p["stdout"].split()
    if not ids:
        return []
    p = command([DOCKER, "inspect", *ids])
    if p["returncode"]:
        # A container removed between `ps` and `inspect` also lands here; the stop waits MONITOR_FAILURE_SECONDS.
        raise RuntimeError(f"Container inspection unavailable (exit {p['returncode']}): " + p["stderr"])
    return [{"id": x["Id"], "name": x["Name"], "running": x["State"]["Running"], "status": x["State"]["Status"],
             "image": x["Config"].get("Image"), "labels": x["Config"].get("Labels") or {},
             "memory_bytes": x["HostConfig"]["Memory"], "nano_cpus": x["HostConfig"]["NanoCpus"]}
            for x in json.loads(p["stdout"] or "[]")]


def owned(row, names):
    name = row["name"].lstrip("/")
    project = row["labels"].get("com.docker.compose.project", "")
    return any(project == n + "__env" or name == n + "__env" or name.startswith((n + "__env-", n + "__env_"))
               for n in names)


def classify(current, names):
    view = {"owned_running": 0, "owned": [], "unknown": []}
    for r in current:
        if owned(r, names):
            view["owned"].append(r["id"])
            view["owned_running"] += bool(r["running"])
        else:
            view["unknown"].append(r["id"])
    return view


def monitor_step(names, output, elapsed=0.0):
    """One inventory poll; returns the stop reason or None."""
    current = containers()
    view = classify(current, names)
    save(output / "RESOURCE_STATUS.json", {"utc": utc(), "containers": current, "owned_running": view["owned_running"],
                                           "elapsed_seconds": elapsed})
    if view["unknown"]:
        return "unowned_container_appeared_preserved"
    if view["owned_running"] > CONTAINERS:
        return "container_cap_violation"
    return None


def cleanup(names, receipt, started_vm):
    view = classify(containers(), names)
    for cid in view["owned"]:
        receipt["cleanup"].append(command([DOCKER, "rm", "-f", cid], timeout=60))
    remaining = containers()
    receipt["containers_after_cleanup"] = remaining
    if remaining:
        receipt["vm_stop"] = {"skipped": "Unowned containers remain; preserved"}
    elif started_vm:
        receipt["vm_stop"] = command([COLIMA, "stop", "--profile", "tb2"], timeout=300)


STOP_GRACE_SECONDS = 2700       # one in-flight request (v8: up to 2,400 s) plus finalization
MONITOR_FAILURE_SECONDS = 60     # consecutive inventory failures tolerated before stopping


def cooperative_stop(controller, output, reason, receipt, *, grace=STOP_GRACE_SECONDS, poll=5.0):
    """Ask the controller to finish its public lock and report; escalate only after the grace."""
    request = output / "STOP_REQUEST.json"
    if not request.exists():
        save(request, {"utc": utc(), "reason": reason, "grace_seconds": grace})
    receipt.setdefault("cooperative_stop", {"requested_utc": utc(), "reason": reason, "grace_seconds": grace})
    began = time.monotonic()
    while controller.poll() is None and time.monotonic() - began < grace:
        time.sleep(poll)
    receipt["cooperative_stop"].update(exited_within_grace=controller.poll() is not None,
                                       waited_seconds=round(time.monotonic() - began, 1))
    if controller.poll() is None:
        receipt["cooperative_stop"]["escalated_utc"] = utc()
        terminate_group(controller)


def terminate_group(controller):
    try:
        os.killpg(controller.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        controller.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(controller.pid, signal.SIGKILL)
        controller.wait(timeout=10)


def archive(directory, dest):
    if dest.exists():
        raise RuntimeError("Final archive already exists; never replace it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    pending = dest.with_suffix(".pending.zip")
    hashes = {}
    with zipfile.ZipFile(pending, "x", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(directory.rglob("*")):
            if p.is_file() and not p.is_symlink() and p.suffix != ".lock":
                name = str(p.relative_to(directory))
                hashes[name] = sha(p)
                z.write(p, name)
    with zipfile.ZipFile(pending) as z:
        if z.testzip() is not None or len(z.namelist()) != len(hashes):
            raise RuntimeError("Archive CRC/member count mismatch")
        for name, expected in hashes.items():
            h = hashlib.sha256()
            with z.open(name) as f:
                for b in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(b)
            if h.hexdigest() != expected:
                raise RuntimeError("Archive SHA mismatch: " + name)
    os.replace(pending, dest)
    manifest = {"path": str(dest), "sha256": sha(dest), "files": hashes, "verified_sha_crc": True}
    save(dest.with_suffix(".manifest.json"), manifest)
    return {"path": str(dest), "sha256": manifest["sha256"], "members": len(hashes), "verified_sha_crc": True}


def gate_tasks():
    return list(json.loads(PLAN.read_text())["tasks"])


def verify_images():
    """Each gate task's pre-pulled image must still be present with its recorded ID (no pull here)."""
    seen = {}
    records = json.loads(IMAGES.read_text())["images"]
    for task in gate_tasks():
        record = records[task]
        p = command([DOCKER, "image", "inspect", "--format", "{{.Id}}", record["requested"]], timeout=60)
        seen[task] = p["stdout"].strip()
        if p["returncode"] or seen[task] != record["id"]:
            raise RuntimeError("Pre-pulled image missing or changed: " + record["requested"])
    return seen


def validate(config):
    if config.get("authorized") is not True or config.get("scope") != SCOPE:
        raise RuntimeError("Exact screening authorization required")
    if config.get("launch_confirmed_by_user") is not True or not config.get("confirmation", {}).get("user_message"):
        raise RuntimeError("Recorded user launch confirmation required")
    if config.get("containers") != CONTAINERS or config.get("hard_deadline_seconds") != hard_deadline():
        raise RuntimeError("Screening limits")
    if Path(config["output"]).resolve() != OUTPUT:
        raise RuntimeError("Screening output")
    if sorted(config.get("trial_names", [])) != expected_trials():
        raise RuntimeError("Trial names must be the plan's positions")
    if config.get("command") != expected_command() or Path(config.get("cwd", "")).resolve() != ROOT:
        raise RuntimeError("Wrong controller command")
    if len(config.get("bindings", {})) < 10:
        raise RuntimeError("Bindings missing")
    for p, h in config["bindings"].items():
        if sha(p) != h:
            raise RuntimeError("Frozen input changed: " + p)
    prepull = json.loads(IMAGES.read_text())
    if prepull.get("error") or prepull.get("failures") or not set(gate_tasks()) <= set(prepull.get("images", {})):
        raise RuntimeError("Gate images are not all pre-pulled and verified")
    if (OUTPUT / "SUPERVISOR_START_CLAIM.json").exists() or (OUTPUT / "STATUS.json").exists():
        raise RuntimeError("Already claimed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    config_path = Path(args.config).resolve()
    config = json.loads(config_path.read_text())
    validate(config)
    os.environ.update(ENV)
    names = config["trial_names"]
    global_lock = (RUNTIME / "DUAL_APPROACH.lock").open("a")
    fcntl.flock(global_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    receipt = {"started_utc": utc(), "supervisor_pid": os.getpid(), "config_sha256": sha(config_path),
               "command": config["command"], "hard_deadline_seconds": config["hard_deadline_seconds"],
               "cleanup": [], "monitor_errors": [], "automations_resumed": False, "automatic_followup": False}
    output, controller, started_vm = OUTPUT, None, False
    started = time.monotonic()
    try:
        if command([COLIMA, "status", "--profile", "tb2"], timeout=60)["returncode"] == 0:
            raise RuntimeError("tb2 VM is already running; it is not this run's")
        receipt["vm_start"] = command([COLIMA, "start", "--profile", "tb2"], timeout=900)
        if receipt["vm_start"]["returncode"]:
            raise RuntimeError("colima start failed")
        started_vm = True
        if containers():
            raise RuntimeError("Dedicated VM must be empty before this run")
        receipt["images_verified"] = verify_images()
        output.mkdir(parents=True, exist_ok=True)
        with (output / "SUPERVISOR_START_CLAIM.json").open("x") as f:
            json.dump({"utc": utc(), "config": str(config_path), "config_sha256": sha(config_path)}, f)
        started = time.monotonic()
        with (output / "controller.log").open("a") as log:
            controller = subprocess.Popen(config["command"], cwd=config["cwd"], stdout=log, stderr=subprocess.STDOUT,
                                          stdin=subprocess.DEVNULL, start_new_session=True)
        helper = subprocess.Popen(["/usr/bin/caffeinate", "-s", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        receipt.update(controller_pid=controller.pid, caffeinate_pid=helper.pid)
        save(output / "LAUNCH.json", receipt)
        consecutive_errors, failing_since = 0, None
        while controller.poll() is None:
            if time.monotonic() - started >= config["hard_deadline_seconds"]:
                receipt["stop_reason"] = "hard_process_deadline"
                cooperative_stop(controller, output, receipt["stop_reason"], receipt)
                break
            try:
                stop = monitor_step(names, output, time.monotonic() - started)
                consecutive_errors, failing_since = 0, None
                if stop:
                    receipt["stop_reason"] = stop
                    cooperative_stop(controller, output, stop, receipt)
                    break
            except Exception as exc:
                consecutive_errors += 1
                failing_since = failing_since or time.monotonic()
                receipt["monitor_errors"].append({"utc": utc(), "error": type(exc).__name__, "detail": str(exc)})
                save(output / "MONITOR_ERRORS.json", receipt["monitor_errors"])
                if consecutive_errors >= 3 and time.monotonic() - failing_since >= MONITOR_FAILURE_SECONDS:
                    receipt["stop_reason"] = "resource_monitor_unavailable"
                    cooperative_stop(controller, output, receipt["stop_reason"], receipt)
                    break
            time.sleep(5)
        receipt["controller_exit_code"] = controller.returncode
    except BaseException as exc:
        receipt["supervisor_error"] = type(exc).__name__ + ": " + str(exc)
        if controller is not None and controller.poll() is None:
            try:
                cooperative_stop(controller, output, "supervisor_error", receipt)
            except BaseException:
                terminate_group(controller)
    finally:
        try:
            if started_vm:
                cleanup(names, receipt, started_vm)
        except Exception as exc:
            receipt["cleanup_error"] = type(exc).__name__ + ": " + str(exc)
        if (output / "STATUS.json").is_file():
            status = json.loads((output / "STATUS.json").read_text())
            receipt.update({k: status.get(k) for k in ("complete", "stage", "terminal_positions", "fatal")})
        receipt.update(finished_utc=utc(), elapsed_seconds=time.monotonic() - started)
        if output.is_dir():
            save(output / "EXIT_RECEIPT.json", receipt)
            try:
                receipt["archive"] = archive(output, output.parent / "archives/run01_FINAL.zip")
            except Exception as exc:
                receipt["archive_error"] = type(exc).__name__ + ": " + str(exc)
            save(output.parent / "COMPLETION_RECEIPT.json", receipt)
        fcntl.flock(global_lock, fcntl.LOCK_UN)
        global_lock.close()
    return 0 if receipt.get("complete") is True and not receipt.get("fatal") and receipt.get("archive", {}).get(
        "verified_sha_crc") else 1


if __name__ == "__main__":
    sys.exit(main())

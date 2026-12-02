"""Detach one user-authorized controller; credentials are never exported."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

from .common import HERE, RUN_ROOT, save, utc
from .prepare import verify_freeze
from .run import configure_environment


def main():
    configure_environment()
    verify_freeze()
    if (HERE/"claims"/"campaign01").exists():
        raise RuntimeError("Initial campaign start already claimed")
    with (HERE/"LAUNCH.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (HERE/"RUN.lock").open("a") as run_lock:
            fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = subprocess.check_output(["/opt/homebrew/bin/docker", "ps", "-q"], text=True).strip()
        if active:
            raise RuntimeError("Active containers require ownership review before launch")
        RUN_ROOT.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(HERE.parent)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with (RUN_ROOT/"controller.log").open("ab", buffering=0) as log:
            proc = subprocess.Popen([sys.executable, "-m",
                "terminal_bench_continuous_memory_executor_v1.run", "--execute"],
                cwd=str(HERE.parents[1]), env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        # AC-only sleep protection follows this exact controller PID.
        awake = subprocess.Popen(["/usr/bin/caffeinate", "-s", "-w", str(proc.pid)],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        receipt = {"utc": utc(), "controller_pid": proc.pid, "ac_only_caffeinate_pid": awake.pid,
                   "command": [sys.executable, "-m", "terminal_bench_continuous_memory_executor_v1.run", "--execute"],
                   "stdout": str(RUN_ROOT/"controller.log"),
                   "status": str(RUN_ROOT/"campaign01/STATUS.json"),
                   "actual_technical_gate_passed": False, "actual_formal_started": False}
        save(HERE/"LAUNCH_RECEIPT.json", receipt)
        print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()

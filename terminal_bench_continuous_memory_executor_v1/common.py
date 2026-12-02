"""Durable, append-only evidence and atomic status helpers."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent
RUNTIME = Path("/Volumes/Apple/ResearchRuntime/terminal-bench-v1")
RUN_ROOT = RUNTIME / "continuous-memory-v1"


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with temp.open("w") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def claim(path, value=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"utc": utc(), "pid": os.getpid(), **(value or {})}, f)
        f.flush()
        os.fsync(f.fileno())


class Journal:
    """Single event-loop writer; fsync before returning to a caller."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.last_hash = "0" * 64
        self.count = 0
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                e = json.loads(line)
                h = e.pop("hash")
                if e["prev"] != self.last_hash or digest(e) != h:
                    raise ValueError("Journal chain corrupted")
                self.last_hash = h
                self.count += 1

    def event(self, kind, **fields):
        event = {"seq": self.count, "utc": utc(), "monotonic": time.monotonic(),
                 "kind": kind, "prev": self.last_hash, **fields}
        event["hash"] = digest(event)
        with self.path.open("ab") as f:
            f.write(encoded(event) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        self.last_hash = event["hash"]
        self.count += 1
        return event

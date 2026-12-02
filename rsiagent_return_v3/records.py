"""Append-only evidence and exclusive claims, outside all model containers."""
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_mutex = threading.RLock()

def utc():
    return datetime.now(timezone.utc).isoformat()

def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n').encode()

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda: f.read(1048576), b''):
            h.update(part)
    return h.hexdigest()

def claim(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(encoded(value)); f.flush(); os.fsync(f.fileno())

def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _mutex:
        tmp = path.with_name('.' + path.name + '.tmp')
        with tmp.open('wb') as f:
            f.write(encoded(value)); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)

def event(path, kind, **fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _mutex, path.open('ab') as f:
        f.write(encoded(dict(utc=utc(), kind=kind, **fields)))
        f.flush(); os.fsync(f.fileno())

def tree(root):
    root = Path(root)
    return {str(p.relative_to(root)): sha(p) for p in sorted(root.rglob('*'))
            if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}

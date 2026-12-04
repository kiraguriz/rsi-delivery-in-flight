"""Freeze protocol inputs against HEAD, and publish records atomically without replacement."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def read(path):
    return json.loads(Path(path).read_bytes())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def committed(path):
    path = Path(path).resolve()
    content = subprocess.check_output(['git', '-C', str(path.parent), 'show', 'HEAD:./' + path.name])
    if content != path.read_bytes():
        raise ValueError(f'File differs from HEAD: {path}')
    return json.loads(content)


def once(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write((json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode())
            f.flush()
            os.fsync(f.fileno())
            os.link(temp, path)
        finally:
            temp.unlink()
    return path


@contextmanager
def exclusive(folder):
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)

def verify_sources():
    """The upcoming VM checks must use the committed package sources."""
    from . import plan
    dirty = subprocess.check_output(['git', '-C', str(plan.HERE), 'status', '--porcelain', '--',
                                     '*.py', '*.toml'], text=True)
    if dirty.strip():
        raise ValueError('H-line source files differ from HEAD')

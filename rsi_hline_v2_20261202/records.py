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
    return once_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode())


def once_bytes(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(content)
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


def value_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def source_sha256(folder=None):
    from . import plan
    folder = Path(folder or plan.HERE)
    names = subprocess.check_output(['git', '-C', str(folder), 'ls-files', '-z', '--', '*.py', '*.toml'])
    paths = sorted(os.fsdecode(name) for name in names.split(b'\0') if name)
    if not paths:
        raise ValueError('No tracked package sources')
    return value_digest([(name, digest(folder / name)) for name in paths])


def approval_fields(cell, lock, limits=None):
    from . import budget
    fields = dict(lock_sha256=digest(lock), source_sha256=source_sha256())
    if cell == 'screen':
        fields.update(screen_caps=budget.SCREEN_CAPS, round_caps=budget.ROUND_CAPS)
    else:
        fields['cell_limits'] = limits
    return fields


def check_binding(auth, cell, lock, limits=None):
    fields = approval_fields(cell, lock, limits)
    if (auth.get('cell_id') != cell or auth.get('approved_by_user') is not True or not auth.get('user_approval_text')
            or any(auth.get(k) != value for k, value in fields.items())):
        raise ValueError('Approval differs from the lock, sources or authorized limits')

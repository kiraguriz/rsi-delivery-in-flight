"""Manage pinned candidate images while holding the shared VM lock."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
import shutil

from rsi_bline_v1_20261114 import tasks
from . import budget, plan, records, screen_clock

COLIMA = '/opt/homebrew/bin/colima'
DOCKER = '/opt/homebrew/bin/docker'
ENV = {'LIMA_HOME': '/Volumes/Apple/ResearchRuntime/tb2-lima', 'DOCKER_CONFIG': str(tasks.BASE / 'docker-config'),
       'DOCKER_CONTEXT': 'colima-tb2'}
LOCK = tasks.BASE / 'DUAL_APPROACH.lock'
RECEIPT = plan.HERE / 'IMAGE_PULL.json'
DISK = [COLIMA, 'ssh', '--profile', 'tb2', '--', 'df', '-B1', '--output=avail', '/var/lib/docker']
MIN_FREE = 40 * 1024**3


class InfrastructureError(RuntimeError):
    pass


INFRA_ERRORS = ('cannot connect to the docker daemon', 'daemon is not running', 'connection refused',
                'unexpected eof', 'docker daemon unavailable', 'input/output error')


def storage_state(path):
    free = shutil.disk_usage(path).free
    try:
        guest = subprocess.run(DISK, capture_output=True, text=True, env=dict(os.environ, **ENV),
                               timeout=screen_clock.timeout(10))
    except (OSError, subprocess.TimeoutExpired):
        return dict(host_free_bytes=free, vm_free_bytes=None)
    fields = guest.stdout.split()
    return dict(host_free_bytes=free, vm_free_bytes=int(fields[-1]) if not guest.returncode and fields
                and fields[-1].isdigit() else None)


def storage_full(state):
    return any(state.get(k) == 0 for k in ('host_free_bytes', 'vm_free_bytes'))


def record_host_enospc(root, error, step):
    # This is a host Python filesystem exception. Keep the observation local;
    # collecting it must not require a healthy VM or mask the original failure.
    path = Path(error.filename or root)
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        state = dict(host_free_bytes=shutil.disk_usage(path).free)
    except OSError:
        state = dict(host_free_bytes=None)
    try:
        records.once(root/'STORAGE_FAULT.json', dict(step=step, detail=str(error)[:1000], **state))
    except OSError:
        pass
    error.add_note(f'{step}: {state}')
    return storage_full(state)


def call(*args, timeout=60):
    try:
        r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, **ENV), timeout=screen_clock.timeout(timeout))
    except (OSError, subprocess.TimeoutExpired) as exc:
        screen_clock.timeout(timeout)  # A screen cutoff must reach the screen driver.
        raise InfrastructureError(f'{Path(args[0]).name} {args[1]}: {exc}') from exc
    if r.returncode:
        detail = f'{Path(args[0]).name} {args[1]}: {r.stderr[-1000:]}'
        if any(marker in r.stderr.lower() for marker in INFRA_ERRORS):
            raise InfrastructureError(detail)
        if 'no space left on device' in r.stderr.lower():
            state = storage_state(budget.OUT_ROOT)
            if storage_full(state):
                raise InfrastructureError(f'{detail} {state}')
    return r


def checked(*args, timeout=60):
    result = call(*args, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f'{Path(args[0]).name} {args[1]} failed ({result.returncode}): {result.stderr[-1000:]}')
    return result.stdout.strip()


@contextmanager
def vm():
    with LOCK.open('r+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            checked(COLIMA, 'start', '--profile', 'tb2', '--cpu', '8', '--memory', '8', timeout=600)
            yield
        finally:
            checked(COLIMA, 'stop', '--profile', 'tb2', timeout=600)


def disk():
    free = int(checked(*DISK).split()[-1])
    if free < MIN_FREE:
        raise InfrastructureError(f'VM Docker disk below 40 GiB: {free} bytes available')
    return free


def inspect(ref):
    value, = json.loads(checked(DOCKER, 'image', 'inspect', ref))
    return dict(ref=ref, id=value['Id'], digests=value['RepoDigests'], bytes=value['Size'])


def host_room(path, minimum=100 * 2**30):
    path = Path(path)
    while not path.exists():
        path = path.parent
    free = shutil.disk_usage(path).free
    if free < minimum:
        raise RuntimeError(f'Host disk below {minimum / 2**30:.0f} GiB: {free / 2**30:.1f} GiB free')
    return free


def directory(short):
    return plan.HERE / 'results' / 'environment' / short


def pin(row):
    """Called under VM ownership. The first successful pull fixes both digest and local image ID."""
    path = directory(row['short']) / 'IMAGE.json'
    ref = row['image']
    if path.exists():
        saved = records.read(path)
        if saved['task'] != row['task'] or saved['ref'] != ref:
            raise ValueError('Image lock identity changed')
        if not checked(DOCKER, 'image', 'ls', '--quiet', ref):
            checked(DOCKER, 'pull', '--platform', 'linux/amd64', saved['digests'][0], timeout=1800)
            checked(DOCKER, 'tag', saved['id'], ref)
        check_pin(saved)
        return saved
    start = time.monotonic()
    checked(DOCKER, 'pull', '--platform', 'linux/amd64', ref, timeout=1800)
    saved = dict(task=row['task'], **inspect(ref), seconds=time.monotonic()-start)
    if not saved['digests'] or not saved['id']:
        raise RuntimeError('Missing image digest')
    records.once(path, saved)
    return saved


def check_pin(row):
    current = inspect(row['ref'])
    if current['id'] != row['id'] or not set(row['digests']).intersection(current['digests']):
        raise ValueError('Candidate image changed')


def cleanup(short, protected=()):
    folder = directory(short)
    path = folder / 'IMAGE_CLEANUP.json'
    if path.exists():
        return records.read(path)
    row = records.read(folder / 'IMAGE.json')
    from opus_live_round_v1_20261109.protocol import IMAGE as TECHNICAL  # the technical gate pins this ID every leg
    # Compare IDs too: two names can share one image, and removing the last name deletes it (gitweb, 12/03).
    shared = row['id'] == TECHNICAL or any(item['ref'] == row['ref'] or item['id'] == row['id'] for item in protected)
    removed = []
    with vm():
        refs = checked(DOCKER, 'image', 'ls', '--quiet', '--no-trunc', row['ref']).splitlines()
        if refs and refs != [row['id']]:
            raise RuntimeError('Candidate image changed before cleanup')
        if refs:
            check_pin(row)
            if not shared:
                checked(DOCKER, 'image', 'rm', row['ref'], timeout=300)
        if not shared:
            removed.append(dict(ref=row['ref'], id=row['id'], task=row['task'], already_absent=not refs))
    value = dict(task=row['task'], removed=removed, retained_shared_ref=shared)
    records.once(path, value)
    return value

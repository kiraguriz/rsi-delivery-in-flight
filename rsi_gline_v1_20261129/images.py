"""Manage pinned candidate images while holding the shared VM lock."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time

from rsi_bline_v1_20261114 import tasks
from . import plan, records

COLIMA = '/opt/homebrew/bin/colima'
DOCKER = '/opt/homebrew/bin/docker'
ENV = {'LIMA_HOME': '/Volumes/Apple/ResearchRuntime/tb2-lima', 'DOCKER_CONFIG': str(tasks.BASE / 'docker-config'),
       'DOCKER_CONTEXT': 'colima-tb2'}
LOCK = tasks.BASE / 'DUAL_APPROACH.lock'
RECEIPT = plan.HERE / 'IMAGE_PULL.json'
DISK = [COLIMA, 'ssh', '--profile', 'tb2', '--', 'df', '-B1', '--output=avail', '/var/lib/docker']
MIN_FREE = 40 * 1024**3


def call(*args, timeout=60):
    return subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, **ENV), timeout=timeout)


def checked(*args, timeout=60):
    result = call(*args, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f'{Path(args[0]).name} {args[1]} failed ({result.returncode})')
    return result.stdout.strip()


@contextmanager
def vm():
    with LOCK.open('r+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        checked(COLIMA, 'start', '--profile', 'tb2', '--cpu', '8', '--memory', '8', timeout=600)
        try:
            yield
        finally:
            checked(COLIMA, 'stop', '--profile', 'tb2', timeout=600)


def disk():
    free = int(checked(*DISK).split()[-1])
    if free < MIN_FREE:
        raise RuntimeError('VM Docker disk below 40 GiB; preserve completed rows')
    return free


def inspect(ref):
    value, = json.loads(checked(DOCKER, 'image', 'inspect', ref))
    return dict(ref=ref, id=value['Id'], digests=value['RepoDigests'], bytes=value['Size'])


def main():
    from .budget import OUT_ROOT
    rows = []
    with vm():
        for task, short, _ in plan.CANDIDATES:
            ref = plan.task_spec(task)['image']
            path = OUT_ROOT / 'image-pulls' / (short + '.json')
            if path.exists():
                row = records.read(path)
                if inspect(ref)['id'] != row['id']:
                    raise ValueError('Previously pulled image changed')
            else:
                start = time.monotonic()
                checked(DOCKER, 'pull', '--platform', 'linux/amd64', ref, timeout=1800)
                row = dict(task=task, **inspect(ref), seconds=time.monotonic()-start)
                row['free_bytes'] = disk()
                records.once(path, row)
            rows.append(row)
    value = dict(schema='rsi-gline/1-image-pull', images=rows)
    if RECEIPT.exists():
        if records.read(RECEIPT) != value:
            raise ValueError('Image receipt differs')
    else:
        records.once(RECEIPT, value)
    print(len(rows), 'verified images')


def cleanup(selection):
    path = plan.HERE / 'IMAGE_CLEANUP.json'
    if path.exists():
        return records.read(path)
    rows = records.read(RECEIPT)['images']
    keep = {r['task'] for r in selection['selected']}
    protected = {r['id'] for r in rows if r['task'] in keep}
    removed = []
    with vm():
        for row in rows:
            if row['id'] in protected or row['bytes'] <= 10**9:
                continue
            if row['ref'] in {r['ref'] for r in removed}:
                continue
            refs = checked(DOCKER, 'image', 'ls', '--quiet', '--no-trunc', row['ref']).splitlines()
            if refs and refs != [row['id']]:
                raise RuntimeError('Candidate image changed before cleanup')
            if refs:
                checked(DOCKER, 'image', 'rm', row['ref'], timeout=300)
            removed.append(dict(ref=row['ref'], id=row['id'], task=row['task'], already_absent=not refs))
    value = dict(removed=removed)
    records.once(path, value)
    return value


if __name__ == '__main__':
    plan.check_environment()
    main()

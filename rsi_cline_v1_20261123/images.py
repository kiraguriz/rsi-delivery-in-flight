"""Pull the Docker images of the fetched candidates into the tb2 VM; the runner only checks that an image is there.

Holds the shared VM lock, starts and stops the VM the way the runner does, and reports image ids and sizes only.
The runner's own preflight still checks each image for tests, solution and a Docker socket before any attempt.
"""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from rsi_bline_v1_20261114 import tasks
from . import fetch, plan

COLIMA = '/opt/homebrew/bin/colima'
DOCKER = '/opt/homebrew/bin/docker'
ENV = {'LIMA_HOME': '/Volumes/Apple/ResearchRuntime/tb2-lima', 'DOCKER_CONFIG': str(tasks.BASE / 'docker-config'),
       'DOCKER_CONTEXT': 'colima-tb2'}
LOCK = tasks.BASE / 'DUAL_APPROACH.lock'
RECEIPT = Path(__file__).resolve().parent / 'IMAGE_PULL.json'
PULL_SECONDS = 1800


def call(*argv, timeout):
    done = subprocess.run(argv, env=dict(os.environ, **ENV), capture_output=True, text=True, timeout=timeout)
    return done.returncode, done.stdout.strip(), done.stderr.strip()[-400:]


def pull(name):
    for candidate, short, folder in plan.CANDIDATES:
        if candidate == name:
            tasks.TASKS.setdefault(name, (folder, short, {}))
    ref = tasks.task(name)['image']
    started = time.monotonic()
    code, _, error = call(DOCKER, 'pull', '--platform', 'linux/amd64', ref, timeout=PULL_SECONDS)
    found, out, _ = call(DOCKER, 'image', 'inspect', ref, '--format', '{{.Id}} {{.Size}}', timeout=60)
    parts = out.split()
    if code or found or len(parts) != 2 or not parts[0].startswith('sha256:'):
        return dict(task=name, ref=ref, pulled=False, error=error)
    return dict(task=name, ref=ref, pulled=True, id=parts[0], bytes=int(parts[1]),
                seconds=round(time.monotonic() - started, 1))


def main():
    names = [name for name, _, folder in plan.CANDIDATES if folder and folder.startswith(fetch.FOLDER + '/')]
    with LOCK.open('r+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, _, error = call(COLIMA, 'start', '--profile', 'tb2', '--cpu', '8', '--memory', '8', timeout=600)
        if code:
            raise RuntimeError('VM did not start: ' + error)
        try:
            rows = [pull(name) for name in names]
        finally:
            stopped = call(COLIMA, 'stop', '--profile', 'tb2', timeout=600)[0] == 0
    result = dict(schema='rsi-cline/1-image-pull', utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  platform='linux/amd64', vm_stopped=stopped, images=rows)
    RECEIPT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    return 0 if stopped and all(r['pulled'] for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main())

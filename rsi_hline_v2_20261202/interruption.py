"""Record a dead controller from public machine and run evidence after the operator secures its VM."""
import argparse
from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import time

from . import budget, images, plan, records


def record(cell, leg):
    run = plan.run_id(cell, leg)
    root = budget.OUT_ROOT/run
    target = root/'ABANDONED.json'
    with ExitStack() as stack:
        for lock in (images.LOCK, Path.home()/'.config/research-nrp/request.lock'):
            handle = stack.enter_context(lock.open('r+'))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (root/'TERMINAL.json').exists() or target.exists():
            raise ValueError('Leg already closed')
        start = records.read(root/'WORK_START.json')
        try:
            os.kill(start['pid'], 0)
        except ProcessLookupError:
            pass
        else:
            raise RuntimeError('Controller PID is still present')
        status = images.call(images.COLIMA, 'status', '--profile', 'tb2')
        if status.returncode == 0 or 'not running' not in (status.stdout+status.stderr).lower():
            raise RuntimeError('VM must already be confirmed stopped')
        # Use the last observed activity, excluding time spent waiting for recovery.
        public = [root/name for name in ('WORK_START.json', 'STATUS.json', 'PRESSURE_EVENTS.jsonl',
                  'SCHEDULE.jsonl', 'DOCKER_EVENTS.jsonl', 'CLEANUP.json', 'FAILURE.json') if (root/name).exists()]
        last = max(p.stat().st_mtime for p in public)
        cleanup = root/'CLEANUP.json'
        seconds = records.read(cleanup)['elapsed_seconds'] if cleanup.exists() else max(0., last - start['epoch'])
        rows = [p.parent for p in sorted((root/'positions').glob('*/START.json'))]
        return records.once(target, dict(run=run, epoch=time.time(), elapsed_seconds=seconds,
                   reason='Controller absent; VM observed stopped at recovery; cause undetermined',
                   pid=start['pid'], vm_stopped_at_recovery=True,
                   last_observed_epoch=last, files={p.name:records.digest(p) for p in public},
                   positions=[dict(id=p.name, ended=(p/'PUBLIC_LOCK.json').exists(),
                                   grading_marker=(p/'RESULT.json').exists()) for p in rows]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('cell')
    parser.add_argument('leg', type=int)
    args = parser.parse_args()
    print(record(args.cell, args.leg))

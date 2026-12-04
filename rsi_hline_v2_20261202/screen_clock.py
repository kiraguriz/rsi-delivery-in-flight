"""Account for active environment work outside the runner's own WORK_START clock."""
from contextlib import contextmanager
from pathlib import Path
import os
import signal
import threading
import time
import uuid

from . import plan, records


def union_seconds(intervals):
    end = float('-inf')
    elapsed = 0.
    for start, stop in sorted(intervals):
        elapsed += max(0., stop - max(start, end))
        end = max(end, stop)
    return elapsed


def seconds(root, now, covered=()):
    intervals = list(covered)
    for path in (Path(root) / 'screen-clock').glob('*/START.json'):
        start = records.read(path)['epoch']
        end = path.with_name('END.json')
        # A killed driver cannot charge the time spent offline. Its last heartbeat
        # bounds the unobserved active tail to one second while the machine runs.
        beat = path.with_name('ACTIVE')
        stop = (start + records.read(end)['seconds'] if end.exists()
                else min(now, beat.stat().st_mtime if beat.exists() else start))
        intervals.append((start, stop))
    return union_seconds(intervals) - union_seconds(covered)


class Expired(BaseException):
    pass


DEADLINE_ENV = 'HLINE_SCREEN_DEADLINE'
LEVEL_ENV = 'HLINE_SCREEN_DEADLINE_LEVEL'


def bind_deadline(deadline, level='screen'):
    if DEADLINE_ENV in os.environ and float(os.environ[DEADLINE_ENV]) <= deadline:
        return float(os.environ[DEADLINE_ENV])
    os.environ[DEADLINE_ENV] = str(deadline)
    os.environ[LEVEL_ENV] = level
    return deadline


def deadline_level():
    return os.environ.get(LEVEL_ENV, 'screen')


def work_deadline(run_id, deadline):
    from rsi_ladder_v1_20261109 import protocol as pilot
    screening = run_id.startswith(plan.PREFIX + 'hs-')
    level = getattr(pilot, 'HLINE_CLOCK_LEVEL', 'group') if screening else 'process'
    if DEADLINE_ENV in os.environ:
        absolute = float(os.environ[DEADLINE_ENV])
        if time.time() >= absolute:
            raise Expired('Screen deadline reached')
        if absolute - pilot.CLEANUP_SECONDS < deadline:
            return absolute - pilot.CLEANUP_SECONDS, deadline_level()
    return deadline, level


def timeout(seconds):
    value = os.environ.get(DEADLINE_ENV)
    if value is None:
        return seconds
    left = float(value) - time.time()
    if left <= 0:
        raise Expired('Screen deadline reached')
    return min(seconds, left)


@contextmanager
def deadline_scope(deadline, level='screen'):
    previous = {key: os.environ.get(key) for key in (DEADLINE_ENV, LEVEL_ENV)}
    try:
        yield bind_deadline(deadline, level)
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def measure(root, operation, allowance=None):
    start = time.monotonic()
    if operation != 'screen driver' and DEADLINE_ENV in os.environ:
        allowance = timeout(float('inf') if allowance is None else allowance)
    folder = Path(root) / 'screen-clock' / uuid.uuid4().hex
    records.once(folder / 'START.json', dict(epoch=time.time(), operation=operation))
    beat = folder / 'ACTIVE'
    beat.touch()
    done = threading.Event()

    def tick():
        while True:
            wait = 0.5 if allowance is None else min(0.5, max(0, allowance - (time.monotonic()-start)))
            if done.wait(wait):
                return
            beat.touch()
            if allowance is not None and time.monotonic() - start >= allowance:
                os.kill(os.getpid(), signal.SIGUSR1)
                return

    def expired(*_):
        raise Expired()
    if allowance is not None:
        old = signal.signal(signal.SIGUSR1, expired)
    worker = threading.Thread(target=tick, daemon=True)
    worker.start()
    try:
        yield
    finally:
        done.set()
        worker.join()
        if allowance is not None:
            signal.signal(signal.SIGUSR1, old)
        records.once(folder / 'END.json', dict(seconds=time.monotonic()-start))

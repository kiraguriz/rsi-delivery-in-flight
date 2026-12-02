"""Bounded, diagnosed Docker inventory retries; never equate failure with empty."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import time
import uuid

DOCKER = '/opt/homebrew/bin/docker'
# v1.4: --size=false. With '{{json .}}' Docker otherwise measures every container's disk use, which races
# with containers being removed or installing packages ("rw layer snapshot not found", "snapshotter.Usage
# failed"): all 6 v1.2 inventory failures on 2026-10-25 were these. ID/Names/Labels are unchanged.
INVENTORY_COMMAND = (DOCKER, '--context', 'colima-tb2', 'ps', '-a', '--size=false', '--format', '{{json .}}')


class InventoryUnavailable(RuntimeError):
    def __init__(self, phase, attempts, event_path, *, detail='consecutive_inventory_failures'):
        self.phase = phase
        self.attempts = attempts
        self.event_path = Path(event_path)
        self.detail = detail
        super().__init__(f'Inventory unavailable after {attempts} failed attempts during {phase}; '
                         f'{detail}; diagnostics: {self.event_path}')


def _text(value):
    if value is None:
        return ''
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    if isinstance(value, str):
        return value
    raise TypeError('Docker command stdout/stderr must be text or bytes')


def _output_fields(stdout, stderr):
    result = {'stdout': _text(stdout), 'stderr': _text(stderr)}
    for name, value in [('stdout', stdout), ('stderr', stderr)]:
        if isinstance(value, bytes):
            result[name + '_base64'] = base64.b64encode(value).decode('ascii')
    return result


class InventoryProbe:
    def __init__(self, command, event_path, *, attempts=3, retry_delay=2,
                 timeout=10, sleep=time.sleep):
        if type(attempts) is not int or not 1 <= attempts <= 5:
            raise ValueError('Inventory attempts must be between one and five')
        # v1.4: one delay for every retry, or one delay per retry (a growing schedule).
        delays = tuple(retry_delay) if isinstance(retry_delay, (tuple, list)) else (retry_delay,) * (attempts - 1)
        if len(delays) != attempts - 1 or any(
                type(d) not in (int, float) or not math.isfinite(d) or d < 0 for d in delays):
            raise ValueError('Inventory retry delays must be finite, nonnegative and one per retry')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('Inventory command timeout must be finite and positive')
        if not callable(command) or not callable(sleep):
            raise TypeError('Inject command and sleep callables')
        self.command = command
        self.event_path = Path(event_path)
        self.attempts, self.retry_delay, self.timeout, self.sleep = attempts, delays, timeout, sleep

    def _record(self, event, phase, query_id, attempt, **fields):
        record = {'event': event, 'utc': datetime.now(timezone.utc).isoformat(),
                  'monotonic': time.monotonic(), 'phase': phase, 'query_id': query_id,
                  'attempt': attempt, **fields}
        try:
            self.event_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.event_path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    raise OSError('Inventory diagnostics must be an owned regular file')
                os.fchmod(stream.fileno(), 0o600)
                fcntl.flock(stream, fcntl.LOCK_EX)
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
        except (OSError, ValueError) as exc:
            raise InventoryUnavailable(phase, attempt, self.event_path,
                                       detail='diagnostic_log_write_failed') from exc

    @staticmethod
    def _parse(output):
        rows = []
        for line in output.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or any(
                    not isinstance(row.get(key), str) or not row[key].strip() for key in ('ID', 'Names')):
                raise ValueError('Inventory row must contain nonempty string ID and Names')
            rows.append(row)
        return rows

    def query(self, phase='monitor'):
        if not isinstance(phase, str) or not phase.strip():
            raise ValueError('A concrete inventory phase is required')
        query_id = uuid.uuid4().hex
        for attempt in range(1, self.attempts + 1):
            stdout, stderr, returncode = '', '', None
            try:
                result = self.command(list(INVENTORY_COMMAND), timeout=self.timeout)
                if not isinstance(result, dict):
                    raise TypeError('Docker command must return a result object')
                stdout, stderr = result.get('stdout', ''), result.get('stderr', '')
                returncode = result.get('returncode')
                outputs = _output_fields(stdout, stderr)
                if type(returncode) is not int:
                    raise ValueError('Docker result must contain an integer returncode')
                if returncode != 0:
                    raise RuntimeError(f'Docker inventory exited with status {returncode}')
                rows = self._parse(outputs['stdout'])
            except Exception as exc:
                if isinstance(exc, subprocess.TimeoutExpired):
                    stdout, stderr = exc.stdout, exc.stderr
                # Do not truncate provider diagnostics or timeout partial output.
                try:
                    outputs = _output_fields(stdout, stderr)
                except TypeError:
                    outputs = {'stdout': repr(stdout), 'stderr': repr(stderr)}
                self._record('failure', phase, query_id, attempt, returncode=returncode,
                             **outputs, exception_type=type(exc).__name__, exception=str(exc),
                             exception_repr=repr(exc), timed_out=isinstance(exc, subprocess.TimeoutExpired))
                if attempt == self.attempts:
                    raise InventoryUnavailable(phase, attempt, self.event_path) from exc
                self.sleep(self.retry_delay[attempt - 1])
                continue
            if attempt > 1:
                self._record('recovered', phase, query_id, attempt, failures=attempt - 1,
                             returncode=returncode, **outputs, exception=None, row_count=len(rows))
            return rows
        raise AssertionError('Unreachable inventory retry state')

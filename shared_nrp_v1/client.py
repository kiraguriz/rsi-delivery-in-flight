"""LaneTransport sender backed by the local authenticated broker only."""
from __future__ import annotations

import asyncio
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

from continuous_memory_executor_v2_1_1.transport import SenderError
from .broker import canonical, read_frame, write_frame


class SharedSender:
    synthetic = False

    def __init__(self, socket_path, *, run_id, connection_nonce, journal_path=None):
        self.socket_path = str(socket_path)
        self.run_id, self._nonce = run_id, connection_nonce
        self.requests = []
        self._closed = False
        self.journal_path = Path(journal_path) if journal_path is not None else None

    def _journal_before_send(self, request_id, body):
        """Persist only reconciliation metadata before any socket write."""
        if self.journal_path is None:
            return
        row = {'run_id': self.run_id, 'request_id': request_id,
               'body_sha256': hashlib.sha256(canonical(body)).hexdigest()}
        path = self.journal_path
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError('Sender journal must be an owned regular file')
            os.fchmod(stream.fileno(), 0o600)
            fcntl.flock(stream, fcntl.LOCK_EX)
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())

    def journal_records(self):
        """Read metadata only; this never resubmits a request."""
        if self.journal_path is None or not self.journal_path.exists():
            return []
        if self.journal_path.is_symlink() or self.journal_path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError('Unsafe or oversized sender journal')
        keys = {'run_id', 'request_id', 'body_sha256'}
        rows = []
        with self.journal_path.open() as stream:
            for line in stream:
                row = json.loads(line)
                if not isinstance(row, dict) or set(row) != keys:
                    raise ValueError('Sender journal contains unexpected fields')
                if row['run_id'] == self.run_id:
                    rows.append(row)
        return rows

    async def lookup_journal(self):
        """Resolve unique locally journaled IDs using only get_receipt RPCs."""
        ids = dict.fromkeys(row['request_id'] for row in self.journal_records())
        return {request_id: await self.get_receipt(request_id) for request_id in ids}

    def _frame(self, op, **values):
        return dict(op=op, run_id=self.run_id, connection_nonce=self._nonce, **values)

    async def send(self, body, timeout):
        return await self.send_request(body, timeout, request_id=uuid.uuid4().hex)

    async def send_request(self, body, timeout, *, request_id):
        """Explicit id supports receipt lookup, never resending an accepted id.

        A failed connection before writing is proven not accepted. Once writing
        begins, disconnect/timeout is unknown unless the broker returns durable
        proof of rejection or a queued cancellation.
        """
        if self._closed:
            raise SenderError('Shared sender closed', sent=False)
        row = {'request_id': request_id, 'phase': 'connecting'}
        self.requests.append(row)
        writer = None
        started_write = False
        async def exchange():
            nonlocal writer, started_write
            reader, writer = await asyncio.open_unix_connection(self.socket_path)
            started_write = True
            await write_frame(writer, self._frame('send', request_id=request_id, body=body, timeout=timeout))
            ack = await read_frame(reader)
            if ack.get('ok') is not True or ack.get('accepted') is not True:
                row['phase'] = 'rejected'
                raise SenderError('Broker rejected request', sent=bool(ack.get('sent', False)))
            row['phase'] = 'accepted'
            result = await read_frame(reader)
            if result.get('ok') is not True:
                row['phase'] = 'unknown' if result.get('sent', True) else 'not_sent'
                raise SenderError('Broker stopped request: ' + str(result.get('error', 'unknown')),
                                  sent=bool(result.get('sent', True)))
            response = result.get('response')
            if not isinstance(response, dict) or type(response.get('status')) is not int:
                raise SenderError('Invalid broker receipt', sent=True)
            row['phase'] = 'receipt'
            return copy.deepcopy(response)
        try:
            self._journal_before_send(request_id, body)
            return await asyncio.wait_for(exchange(), timeout=float(timeout) + 2)
        except SenderError:
            raise
        except asyncio.CancelledError:
            row['phase'] = 'unknown' if started_write else 'not_sent'
            raise
        except Exception as exc:
            row['phase'] = 'unknown' if started_write else 'not_sent'
            raise SenderError('Broker connection failed', sent=started_write,
                              timed_out=isinstance(exc, asyncio.TimeoutError)) from None
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except (ConnectionError, OSError):
                    pass

    async def _read_only(self, op, **values):
        reader, writer = await asyncio.open_unix_connection(self.socket_path)
        try:
            await write_frame(writer, self._frame(op, **values))
            result = await asyncio.wait_for(read_frame(reader), timeout=10)
            if result.get('ok') is not True:
                raise SenderError('Broker authentication/read rejected', sent=False)
            return result['result']
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    async def status(self):
        return await self._read_only('status')

    async def get_receipt(self, request_id):
        return await self._read_only('get_receipt', request_id=request_id)

    def close(self):
        self._closed = True

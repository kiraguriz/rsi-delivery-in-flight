"""Authenticated local request broker; no automatic live sender or Docker work.

Activation owns DUAL_APPROACH.lock and performs its legacy-owner checks BEFORE
constructing the sole NRPSender and injecting it here. Run registration and
activation are trusted local Ledger operations, never socket RPCs.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import struct
import time

from continuous_memory_executor_v2_1_1.transport import SenderError, MiniMaxTokenEstimator

MAX_FRAME = 4 * 1024 * 1024
MODEL_ALIAS = 'minimax'
MODEL_ID = 'MiniMaxAI/MiniMax-M3.1-Flash'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


async def read_frame(reader):
    size = struct.unpack('!I', await reader.readexactly(4))[0]
    if size == 0 or size > MAX_FRAME:
        raise ValueError('Frame size outside protocol bounds')
    obj = json.loads(await reader.readexactly(size))
    if not isinstance(obj, dict):
        raise ValueError('Protocol frame must be an object')
    return obj


async def write_frame(writer, obj):
    raw = canonical(obj)
    if len(raw) > MAX_FRAME:
        raise ValueError('Frame size outside protocol bounds')
    writer.write(struct.pack('!I', len(raw)) + raw)
    await writer.drain()


def _metadata(value):
    """Defense in depth: status can never expose receipts, bodies or credentials."""
    if isinstance(value, dict):
        return {k: _metadata(v) for k, v in value.items()
                if k not in {'receipt', 'body', 'response', 'messages'} and 'nonce' not in k.lower()}
    if isinstance(value, list):
        return [_metadata(v) for v in value]
    return value


class BrokerServer:
    def __init__(self, socket_path, *, sender, estimator, ledger, poll_seconds=.025):
        if sender is None or estimator is None or ledger is None:
            raise ValueError('Explicit sender, estimator and ledger injection required')
        if not getattr(sender, 'synthetic', False) and (
                not isinstance(estimator, MiniMaxTokenEstimator)
                or not getattr(estimator, 'provenance', {}).get('hashes_checked')):
            raise ValueError('Live broker requires a hash-verified real tokenizer')
        self.socket_path = Path(socket_path)
        self.sender, self.estimator, self.ledger = sender, estimator, ledger
        self.poll_seconds = poll_seconds
        self.server = None
        self._background = set()
        self._closing = False
        self._fault = False
        self._socket_inode = None

    async def start(self):
        parent = self.socket_path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Broker directory must be owned by this user with mode 0700')
        if self.socket_path.exists() or self.socket_path.is_symlink():
            raise FileExistsError('Refusing to replace an existing broker socket/path')
        # Explicit crash recovery never frees a possibly dispatched request.
        self.ledger.recover()
        self._fault = any(r.get('usage_exceeded_reservation') or r.get('reason') == 'invalid_model_or_usage_receipt'
                          for r in self.ledger.snapshot().get('requests', []))
        self.server = await asyncio.start_unix_server(self._connection, path=str(self.socket_path))
        os.chmod(self.socket_path, 0o600)
        self._socket_inode = self.socket_path.stat().st_ino
        return self

    async def serve_forever(self):
        if self.server is None:
            raise RuntimeError('Start broker before serving')
        await self.server.serve_forever()

    async def close(self, *, drain=True):
        if not drain and self._background:
            raise RuntimeError('Cannot release the live request gate with accepted requests active')
        self._closing = True
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
        if self._background:
            await asyncio.gather(*tuple(self._background), return_exceptions=True)
        self.sender.close()
        if self._socket_inode is not None and self.socket_path.exists():
            if self.socket_path.lstat().st_ino == self._socket_inode:
                self.socket_path.unlink()
        self.server = None

    def _authenticate(self, frame):
        run_id, nonce = frame.get('run_id'), frame.get('connection_nonce')
        return (isinstance(run_id, str) and isinstance(nonce, str)
                and self.ledger.authenticate_run(run_id, nonce))

    def _request(self, frame):
        request_id = frame.get('request_id')
        if not isinstance(request_id, str) or not request_id or len(request_id) > 160:
            raise ValueError('Invalid request id')
        return request_id

    def _body(self, frame):
        body = frame.get('body')
        timeout = frame.get('timeout')
        if (not isinstance(body, dict) or type(timeout) not in (int, float)
                or not math.isfinite(timeout) or not 0 < timeout <= 600):
            raise ValueError('Invalid body or bounded timeout')
        if (body.get('model') != MODEL_ALIAS or body.get('chat_template_kwargs') != {'reasoning_effort': 'high'}
                or body.get('stream') is not False or body.get('n', 1) != 1):
            raise ValueError('Model alias, high effort, nonstreaming single completion required')
        if not isinstance(body.get('messages'), list) or not body['messages']:
            raise ValueError('Nonempty messages required')
        cap = body.get('max_tokens')
        if type(cap) is not int or cap < 1:
            raise ValueError('Positive integer output cap required')
        raw = canonical(body)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError('Body exceeds route transport byte ceiling')
        count = self.estimator.count(body['messages'], tools=body.get('tools'))
        if type(count) is not int or count < 1:
            raise ValueError('Invalid tokenizer bound')
        return body, count, cap, float(timeout), hashlib.sha256(raw).hexdigest()

    def _status(self, run_id):
        snapshot = copy.deepcopy(self.ledger.snapshot())
        # Every row is metadata; exclude other runs' item-level history anyway.
        for key in ('runs', 'requests'):
            rows = snapshot.get(key)
            if isinstance(rows, list):
                snapshot[key] = [r for r in rows if r.get('run_id') == run_id]
            elif isinstance(rows, dict):
                snapshot[key] = {k: v for k, v in rows.items()
                                 if k == run_id or (isinstance(v, dict) and v.get('run_id') == run_id)}
        return _metadata(snapshot)

    async def _connection(self, reader, writer):
        accepted, request_id = False, None
        try:
            frame = await asyncio.wait_for(read_frame(reader), timeout=10)
            if not self._authenticate(frame):
                await write_frame(writer, {'ok': False, 'accepted': False, 'sent': False, 'error': 'unauthorized'})
                return
            run_id = frame['run_id']
            op = frame.get('op')
            if op == 'status':
                await write_frame(writer, {'ok': True, 'result': self._status(run_id)})
                return
            if op == 'get_receipt':
                request_id = self._request(frame)
                row = self.ledger.request(request_id)
                if row is not None and row.get('run_id') != run_id:
                    row = None
                await write_frame(writer, {'ok': True, 'result': row})
                return
            if op != 'send' or self._closing or self._fault:
                raise ValueError('Unsupported operation or closing broker')
            request_id = self._request(frame)
            body, count, cap, timeout, body_hash = self._body(frame)
            self.ledger.enqueue(run_id, request_id, count, cap, body_sha256=body_hash)
            accepted = True
            # Detached work survives reader EOF, writer failure and client timeout.
            work = asyncio.create_task(self._process(request_id, body, timeout))
            self._background.add(work)
            work.add_done_callback(self._background.discard)
            await write_frame(writer, {'ok': True, 'accepted': True, 'request_id': request_id})
            result = await asyncio.shield(work)
            await write_frame(writer, result)
        except (BrokenPipeError, ConnectionResetError, asyncio.IncompleteReadError):
            pass
        except Exception:
            # No exception text: provider/user material or a nonce can be echoed.
            try:
                await write_frame(writer, {'ok': False, 'accepted': accepted, 'sent': accepted,
                                           'request_id': request_id, 'error': 'request_rejected' if not accepted else 'broker_error'})
            except (ConnectionError, OSError):
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    async def _process(self, request_id, body, timeout):
        deadline = time.monotonic() + timeout
        dispatched = False
        try:
            while True:
                if self._fault:
                    self.ledger.cancel_queued(request_id, reason='broker_model_or_usage_fault')
                    return {'ok': False, 'accepted': True, 'sent': False, 'request_id': request_id,
                            'error': 'admission_stopped'}
                admitted = self.ledger.admit(request_id)
                if admitted.get('admitted'):
                    break
                reason = str(admitted.get('reason', ''))
                # Admission budget/state failures are terminal, resource waits are not.
                terminal = self._fault or any(word in reason.lower() for word in ('unknown', 'budget', 'not_active', 'inactive', 'finished', 'stopped'))
                if terminal or time.monotonic() >= deadline:
                    self.ledger.cancel_queued(request_id, reason='admission_stopped' if terminal else 'queue_timeout')
                    return {'ok': False, 'accepted': True, 'sent': False, 'request_id': request_id,
                            'error': 'admission_stopped' if terminal else 'queue_timeout'}
                await asyncio.sleep(min(self.poll_seconds, max(0, deadline - time.monotonic())))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.ledger.mark_not_sent(request_id, reason='deadline_before_dispatch')
                return {'ok': False, 'accepted': True, 'sent': False, 'request_id': request_id, 'error': 'queue_timeout'}
            self.ledger.mark_dispatched(request_id)
            dispatched = True
            response = await self.sender.send(body, remaining)
            status = response.get('status')
            if status == 200:
                data = response.get('body')
                usage = data.get('usage') if isinstance(data, dict) else None
                valid = (isinstance(data, dict) and data.get('model') == MODEL_ID
                         and isinstance(usage, dict)
                         and all(type(usage.get(k)) is int and usage[k] >= 0
                                 for k in ('prompt_tokens', 'completion_tokens'))
                         and ('total_tokens' not in usage
                              or (type(usage['total_tokens']) is int
                                  and usage['total_tokens'] == usage['prompt_tokens'] + usage['completion_tokens'])))
                if not valid:
                    self._fault = True
                    self.ledger.mark_unknown(request_id, reason='invalid_model_or_usage_receipt', receipt=response)
                else:
                    settled = self.ledger.settle_known(request_id, usage['prompt_tokens'], usage['completion_tokens'], receipt=response)
                    self._fault = self._fault or bool(settled.get('usage_exceeded_reservation'))
            elif type(status) is int and 400 <= status < 500 and status != 408:
                # HTTP occurred; generation is rejected but absent usage is not zero cost.
                self.ledger.settle_rejected(request_id, reason='http_rejection_' + str(status), receipt=response)
            else:
                self.ledger.mark_unknown(request_id, reason='upstream_outcome_unknown', receipt=response)
            return {'ok': True, 'accepted': True, 'request_id': request_id, 'response': response}
        except SenderError as exc:
            if exc.sent:
                self.ledger.mark_unknown(request_id, reason='sender_outcome_unknown')
            else:
                self.ledger.mark_not_sent(request_id, reason='sender_proven_not_sent')
            return {'ok': False, 'accepted': True, 'sent': exc.sent,
                    'request_id': request_id, 'error': 'sender_outcome_unknown' if exc.sent else 'sender_proven_not_sent'}
        except BaseException:
            # Record before propagating cancellation or a ledger/sender failure.
            try:
                if dispatched:
                    self.ledger.mark_unknown(request_id, reason='broker_interrupted_after_dispatch')
                else:
                    row = self.ledger.request(request_id)
                    if row and row.get('phase') == 'queued':
                        self.ledger.cancel_queued(request_id, reason='broker_error_before_admission')
                    else:
                        self.ledger.mark_not_sent(request_id, reason='broker_error_before_dispatch')
            except Exception:
                pass  # crash recovery will conservatively retain dispatched rows
            return {'ok': False, 'accepted': True, 'sent': dispatched, 'request_id': request_id,
                    'error': 'broker_interrupted_after_dispatch' if dispatched else 'broker_error_before_dispatch'}

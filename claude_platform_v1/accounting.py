"""Atomic reservations shared by processes; unknown costs remain held, never called actual spend."""
import json
import math
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


class BudgetError(RuntimeError):
    pass


def usage_cost(raw, prices):
    """Claude input_tokens EXCLUDES cache reads/writes; output_tokens INCLUDES thinking.

    A missing cache field is unknown, rather than zero. Mixed 5m/1h writes use
    cache_creation's breakdown. The receipt always retains the original usage.
    """
    fields = ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
    if not isinstance(raw, dict) or any(type(raw.get(k)) is not int or raw[k] < 0 for k in fields):
        return None
    uncached, output, cached, written = (raw[k] for k in fields)
    total_input = uncached + cached + written
    tier = 'long' if total_input > prices['long_context_above'] else 'short'
    rates = prices[tier]
    by_ttl = raw.get('cache_creation') or {}
    five = by_ttl.get('ephemeral_5m_input_tokens')
    hour = by_ttl.get('ephemeral_1h_input_tokens')
    if written == 0:
        five, hour = 0, 0
    if (type(five) is not int or type(hour) is not int or min(five, hour) < 0
            or five + hour != written):
        return None
    cash = (uncached * rates['input'] + output * rates['output'] + cached * rates['cache_read']
            + five * rates['cache_write_5m'] + hour * rates['cache_write_1h']) / prices['per_tokens']
    return dict(input_tokens=total_input, output_tokens=output, total_tokens=total_input + output,
                estimated_usd=round(cash, 9), tier=tier)


class Ledger:
    def __init__(self, path, budget, *, clock=time.time):
        self.path, self.budget, self.clock = Path(path).expanduser(), budget, clock
        if str(self.path).startswith('/Volumes/Apple/') and not Path('/Volumes/Apple').is_mount():
            raise BudgetError('Research runtime volume is not mounted')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with self._transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, line TEXT NOT NULL, '
                       'cash_limit REAL NOT NULL, request_limit INTEGER NOT NULL, token_limit INTEGER NOT NULL, '
                       'deadline REAL NOT NULL, profile_sha256 TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, '
                       'operation TEXT NOT NULL, state TEXT NOT NULL, reserved_usd REAL NOT NULL, '
                       'reserved_tokens INTEGER NOT NULL, estimated_usd REAL, actual_tokens INTEGER, '
                       'receipt TEXT NOT NULL, created REAL NOT NULL)')

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def register(self, run_id, line, cash_limit, request_limit, token_limit, seconds, profile_sha256):
        if (not run_id or line not in ('opus', 'codex') or type(cash_limit) not in (int, float)
                or not 0 < cash_limit <= self.budget['ceiling_usd']
                or type(request_limit) is not int or request_limit < 1
                or type(token_limit) is not int or token_limit < 1
                or type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0):
            raise BudgetError('A run needs line, cash/request/token/time limits within the shared budget')
        with self._transaction() as db:
            old = db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            if old:
                if old[1:5] != (line, cash_limit, request_limit, token_limit) or old[6] != profile_sha256:
                    raise BudgetError('Run identity, limits or frozen provider changed; use a new run ID')
                # Restarting a process never refreshes its deadline.
                return old[5]
            deadline = self.clock() + seconds
            db.execute('INSERT INTO runs VALUES (?,?,?,?,?,?,?)',
                       (run_id, line, cash_limit, request_limit, token_limit, deadline, profile_sha256))
            return deadline

    def reserve(self, run_id, operation, usd, tokens):
        if not math.isfinite(usd) or usd < 0 or type(tokens) is not int or tokens < 0:
            raise BudgetError('Invalid reservation')
        with self._transaction() as db:
            run = db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            if not run or self.clock() >= run[5]:
                raise BudgetError('Run is absent or its time budget ended')
            # Missing-usage/unknown reservations remain cost/token risk. A pending
            # crashed process also keeps its request slot; nothing expires silently.
            charge = 'COALESCE(estimated_usd,reserved_usd)'
            token_charge = 'COALESCE(actual_tokens,reserved_tokens)'
            total = db.execute(f'SELECT COALESCE(SUM({charge}),0) FROM calls').fetchone()[0]
            own = db.execute(f'SELECT COALESCE(SUM({charge}),0),COUNT(*),'
                             f'COALESCE(SUM({token_charge}),0) FROM calls WHERE run_id=?', (run_id,)).fetchone()
            if total + usd > self.budget['ceiling_usd'] + 1e-9 or own[0] + usd > run[2] + 1e-9:
                raise BudgetError('Cash budget cannot admit this request including in-flight/unknown risk')
            if own[1] >= run[3] or own[2] + tokens > run[4]:
                raise BudgetError('Request/token budget cannot admit this request')
            pending = ('pending', 'unknown')
            count = db.execute('SELECT COUNT(*) FROM calls WHERE state IN (?,?)', pending).fetchone()[0]
            line_count = db.execute('SELECT COUNT(*) FROM calls c JOIN runs r ON r.id=c.run_id '
                                    'WHERE c.state IN (?,?) AND r.line=?', (*pending, run[1])).fetchone()[0]
            if count >= self.budget['max_inflight'] or line_count >= self.budget['max_inflight_per_line']:
                raise BudgetError('Shared request lanes are occupied; retry admission after a request settles')
            request_id = uuid.uuid4().hex
            db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (request_id, run_id, operation, 'pending', usd, tokens, None, None, '{}', self.clock()))
            return request_id

    def finish(self, request_id, state, receipt, *, usd=None, tokens=None):
        if state not in ('known', 'rejected', 'unknown', 'known_missing_usage'):
            raise BudgetError('Invalid settlement state')
        with self._transaction() as db:
            changed = db.execute('UPDATE calls SET state=?,estimated_usd=?,actual_tokens=?,receipt=? '
                                 'WHERE id=? AND state=?',
                                 (state, usd, tokens, json.dumps(receipt, ensure_ascii=False),
                                  request_id, 'pending')).rowcount
            if changed != 1:
                raise BudgetError('Request already settled or missing')

    def receipt(self, request_id):
        with self._transaction() as db:
            row = db.execute('SELECT receipt FROM calls WHERE id=?', (request_id,)).fetchone()
            return json.loads(row[0])

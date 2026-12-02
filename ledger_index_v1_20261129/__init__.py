"""Index the two shared ledgers' calls table, and release the open rows a stopped leg left behind.

Every admission (Ledger.reserve) runs four whole-table queries inside BEGIN IMMEDIATE, and the runs' checks for open
requests scan the whole table too. The Luna ledger is 1.37 GB on 2026-11-29; when the file is not in the page cache one
scan takes about ten seconds, so a writer can wait past its 30-second lock timeout ("database is locked"). The indexes
below let every one of those queries read an index instead of the table. Adding them changes no row, no total and no
statement; nothing that reads the ledgers checks its schema beyond the capacity_releases table.

release_open(): for a run that has ended (TERMINAL.json written, no process left), its named rows that are still
'pending' or 'unknown' become 'unknown_released', with an audit row in capacity_releases, exactly as
opus_live_round_v1_20261109.recover.release does; the outcome stays unknown, the reservation stays booked, and the
request is never resent. Unlike recover.release it names the rows and checks the totals instead of hashing every
other row (that would read the whole 1.37 GB into memory).
"""
from datetime import datetime, timezone
import json
import sqlite3

INDEXES = (
    ('calls_run_state', 'calls(run_id, state)'),
    ('calls_state', 'calls(state)'),
    ('calls_charge', 'calls(estimated_usd, reserved_usd, actual_tokens, reserved_tokens)'),
)
LEDGERS = dict(luna='/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3',
               haiku='/Volumes/Apple/ResearchRuntime/claude-platform-v1/usage.sqlite3')


def _totals(db):
    return list(db.execute('SELECT COUNT(*),SUM(COALESCE(estimated_usd,reserved_usd)),'
                           'SUM(COALESCE(actual_tokens,reserved_tokens)) FROM calls').fetchone())


def add_indexes(path, *, timeout=300):
    """Create the missing indexes in one transaction. Returns the names created and the totals (unchanged)."""
    db = sqlite3.connect(path, timeout=timeout)
    try:
        db.execute('BEGIN IMMEDIATE')
        before = _totals(db)
        have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        made = []
        for name, target in INDEXES:
            if name not in have:
                db.execute(f'CREATE INDEX {name} ON {target}')
                made.append(name)
        after = _totals(db)
        if after != before:
            raise RuntimeError('Indexing changed the ledger totals')
        db.commit()
        return dict(created=made, totals=after)
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def release_open(path, run_id, ids, why, *, now=None, timeout=300):
    """Release the named open rows of one ended run. Every id must be a row of run_id in state pending or unknown;
    otherwise nothing changes."""
    ids = list(dict.fromkeys(ids))
    if not ids or not str(why).strip():
        raise ValueError('Name the requests and the authorization')
    now = now or datetime.now(timezone.utc).isoformat()
    db = sqlite3.connect(path, timeout=timeout)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN IMMEDIATE')
        marks = ','.join('?' * len(ids))
        rows = [dict(r) for r in db.execute(f'SELECT * FROM calls WHERE id IN ({marks})', ids)]
        wrong = sorted(set(ids) - {r['id'] for r in rows}) + [
            r['id'] for r in rows if r['run_id'] != run_id or r['state'] not in ('pending', 'unknown')]
        if wrong:
            raise RuntimeError('Not an open request of this run: ' + ', '.join(wrong))
        before = _totals(db)
        db.execute('CREATE TABLE IF NOT EXISTS capacity_releases(request_id TEXT PRIMARY KEY, audit_json TEXT NOT NULL)')
        for row in rows:
            audit = dict(utc=now, authorization=why, request_id=row['id'], outcome='unknown', capacity_released=True,
                         replay_prohibited=True, run_ended=True, original=row)
            db.execute('INSERT INTO capacity_releases VALUES (?,?)',
                       (row['id'], json.dumps(audit, ensure_ascii=False, sort_keys=True)))
            if db.execute("UPDATE calls SET state='unknown_released' WHERE id=? AND state IN ('pending','unknown')",
                          (row['id'],)).rowcount != 1:
                raise RuntimeError('Row changed during the release: ' + row['id'])
        if _totals(db) != before:
            raise RuntimeError('The release would have changed the ledger totals')
        db.commit()
        return [dict(id=r['id'], run_id=r['run_id'], was=r['state'], reserved_tokens=r['reserved_tokens'],
                     reserved_usd=r['reserved_usd']) for r in rows]
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

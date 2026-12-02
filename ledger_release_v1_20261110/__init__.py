"""Release the capacity held by named unknown requests, also while their run is still going.

An unknown request (sent, no result) keeps one of the six request slots that both ledgers share until it is released;
in a run of four positions at once that slows every later part. opus_live_round_v1_20261109.recover.release frees every
open row of a run, pending ones too, so it is only safe after the run has ended. This frees named rows, and only rows
that are 'unknown': a pending row is a request in flight and is never touched.

The rule is the same as for every release before it: the request stays unknown, it is never resent, its reservation
stays booked (cash and tokens); only its row's state becomes unknown_released, with an audit row in capacity_releases.
Since 2026-11-10 the user has left releases to Claude ("交给你来办", AGENTS.md); each one is written into 当前进度.md.
"""
from datetime import datetime, timezone
import json
import sqlite3


def release(path, ids, why, now=None, extra=None):
    """Release these request ids on the ledger at path. Every id must be a row in state 'unknown'; otherwise nothing
    changes. Returns the released rows. The ledger's totals and its number of rows stay as they were. extra: more
    fields for the audit row (what kind of release this is)."""
    ids = list(dict.fromkeys(ids))
    now = now or datetime.now(timezone.utc).isoformat()
    if not ids or not str(why).strip():
        raise ValueError('Name the requests and the authorization')
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN IMMEDIATE')
        marks = ','.join('?' * len(ids))
        rows = [dict(r) for r in db.execute(f'SELECT * FROM calls WHERE id IN ({marks})', ids)]
        wrong = sorted(set(ids) - {r['id'] for r in rows}) + [r['id'] for r in rows if r['state'] != 'unknown']
        if wrong:
            raise RuntimeError('Not an unknown request on this ledger: ' + ', '.join(wrong))

        def totals():
            return list(db.execute('SELECT COUNT(*),SUM(COALESCE(estimated_usd,reserved_usd)),'
                                   'SUM(COALESCE(actual_tokens,reserved_tokens)) FROM calls').fetchone())
        before = totals()
        db.execute('CREATE TABLE IF NOT EXISTS capacity_releases(request_id TEXT PRIMARY KEY, audit_json TEXT NOT NULL)')
        changed = 0
        for row in rows:
            audit = dict(dict(extra or {}), utc=now, authorization=why, request_id=row['id'], outcome='unknown',
                         capacity_released=True, original=row)
            audit.setdefault('replay_prohibited', True)
            db.execute('INSERT INTO capacity_releases VALUES (?,?)',
                       (row['id'], json.dumps(audit, ensure_ascii=False, sort_keys=True)))
            changed += db.execute("UPDATE calls SET state='unknown_released' WHERE id=? AND state='unknown'",
                                  (row['id'],)).rowcount
        if changed != len(rows) or totals() != before:
            raise RuntimeError('The release would have changed more than the state of the named rows')
        db.commit()
        return [dict(id=r['id'], run_id=r['run_id'], was=r['state'], reserved_tokens=r['reserved_tokens'],
                     reserved_usd=r['reserved_usd']) for r in rows]
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

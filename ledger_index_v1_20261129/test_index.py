import json
import sqlite3

import pytest

from . import INDEXES, add_indexes, release_open
from claude_platform_v1.accounting import Ledger


def ledger(tmp_path):
    path = tmp_path / 'usage.sqlite3'
    book = Ledger(path, dict(ceiling_usd=100.0, max_inflight=6, max_inflight_per_line=6))
    book.register('r1', 'opus', 50.0, 100, 10_000_000, 3600, 'x')
    book.register('r2', 'opus', 50.0, 100, 10_000_000, 3600, 'x')
    a = book.reserve('r1', 'generation', 0.3, 1000)
    book.finish(a, 'known', {}, usd=0.01, tokens=10)
    b = book.reserve('r1', 'generation', 0.3, 1000)            # left pending by a stopped leg
    c = book.reserve('r2', 'generation', 0.3, 1000)
    book.finish(c, 'unknown', {})
    return path, book, a, b, c


def states(path):
    with sqlite3.connect(path) as db:
        return dict(db.execute('SELECT id, state FROM calls'))


def test_indexes_keep_rows_and_serve_the_admission_queries(tmp_path):
    path, book, a, b, c = ledger(tmp_path)
    with sqlite3.connect(path) as db:
        rows = sorted(db.execute('SELECT * FROM calls'))
    out = add_indexes(path)
    assert out['created'] == [n for n, _ in INDEXES] and add_indexes(path)['created'] == []
    with sqlite3.connect(path) as db:
        assert sorted(db.execute('SELECT * FROM calls')) == rows
        plan = lambda q, *args: ' '.join(r[-1] for r in db.execute('EXPLAIN QUERY PLAN ' + q, args))
        assert 'COVERING INDEX calls_charge' in plan('SELECT SUM(COALESCE(estimated_usd,reserved_usd)) FROM calls')
        assert 'calls_run_state' in plan('SELECT COUNT(*) FROM calls WHERE run_id=?', 'r1')
        assert 'calls_state' in plan('SELECT COUNT(*) FROM calls WHERE state IN (?,?)', 'pending', 'unknown')
    assert book.reserve('r2', 'generation', 0.3, 1000)                # the ledger still admits and settles


def test_release_open_only_named_rows_of_the_run(tmp_path):
    path, book, a, b, c = ledger(tmp_path)
    with pytest.raises(RuntimeError):
        release_open(path, 'r1', [b, a], 'why')                    # a is settled: nothing changes
    with pytest.raises(RuntimeError):
        release_open(path, 'r1', [c], 'why')                       # c belongs to another run
    assert states(path)[b] == 'pending'
    out = release_open(path, 'r1', [b], 'why', now='t')
    assert out == [dict(id=b, run_id='r1', was='pending', reserved_tokens=1000, reserved_usd=0.3)]
    assert states(path) == {a: 'known', b: 'unknown_released', c: 'unknown'}
    with sqlite3.connect(path) as db:
        audit = json.loads(db.execute('SELECT audit_json FROM capacity_releases').fetchone()[0])
        booked = db.execute('SELECT reserved_usd, estimated_usd FROM calls WHERE id=?', (b,)).fetchone()
    assert audit['outcome'] == 'unknown' and audit['replay_prohibited'] and audit['authorization'] == 'why'
    assert booked == (0.3, None)                                   # the reservation stays booked

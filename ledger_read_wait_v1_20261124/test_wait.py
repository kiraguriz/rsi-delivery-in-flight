import sqlite3
import threading
import time

import pytest

import ledger_read_wait_v1_20261124 as wait


@pytest.fixture
def adopted():
    wait.adopt()
    yield
    sqlite3.connect = wait.ORIGINAL


def test_default_wait_only(monkeypatch):
    seen = []
    monkeypatch.setattr(wait, 'ORIGINAL', lambda *a, **k: seen.append((a, k)))
    wait.connect('x')
    wait.connect('x', uri=True)
    wait.connect('x', timeout=30)
    wait.connect('x', 7)
    assert seen == [(('x',), {'timeout': 60.0}), (('x',), {'uri': True, 'timeout': 60.0}),
                    (('x',), {'timeout': 30}), (('x', 7), {})]


def test_adopt(adopted):
    assert wait.adopted() and sqlite3.connect is wait.connect


def held(path, seconds):
    """A writer that keeps the database locked for some seconds, as one waiting to commit does to new readers."""
    ready = threading.Event()

    def hold():
        db = wait.ORIGINAL(path, isolation_level=None)
        db.execute('BEGIN EXCLUSIVE')
        ready.set()
        time.sleep(seconds)
        db.execute('COMMIT')
        db.close()
    thread = threading.Thread(target=hold)
    thread.start()
    ready.wait()
    return thread


def read(path):
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        return db.execute('SELECT COUNT(*) FROM calls').fetchone()[0]


def test_read_waits_past_five_seconds(tmp_path, adopted):
    path = tmp_path / 'usage.sqlite3'
    with wait.ORIGINAL(path) as db:
        db.execute('CREATE TABLE calls(id TEXT PRIMARY KEY, run_id TEXT)')
        db.execute("INSERT INTO calls VALUES ('a', 'r')")
    sqlite3.connect = wait.ORIGINAL
    thread = held(path, 6.5)
    started = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match='database is locked'):
        read(path)
    assert 4.5 < time.monotonic() - started < 6.5
    thread.join()
    wait.adopt()
    thread = held(path, 6.5)
    assert read(path) == 1
    thread.join()

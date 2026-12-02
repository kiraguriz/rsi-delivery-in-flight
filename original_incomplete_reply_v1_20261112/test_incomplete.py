"""Offline: no request is sent; the ledger is a small file made here."""
import json
import sqlite3

from rsi_share_v33.client import CPAError
from rsi_ladder_v1_phase2_20261110 import phases
from . import adopt, incomplete_reply


def ledger(tmp_path, rows):
    path = tmp_path / 'luna.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY, state TEXT, receipt TEXT)')
        db.executemany('INSERT INTO calls VALUES (?,?,?)', [(i, s, json.dumps(dict(response_status=r))) for i, s, r in rows])
    return path


def test_an_incomplete_reply_of_the_originals_roles_is_a_known_interruption_of_the_phase(tmp_path, monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)                 # restored after the test
    path = ledger(tmp_path, [('inc', 'known', 'incomplete'), ('done', 'known', 'completed'), ('lost', 'unknown', None)])
    ending = adopt(path)
    assert adopt(path) is ending is phases.ending                        # wrapped once
    wrapped = RuntimeError('Phase 1 ended at infra')
    wrapped.__cause__ = CPAError('known_unusable_response', 'inc')
    assert incomplete_reply(wrapped) == 'inc'
    assert ending([RuntimeError('Phase 1 ended at infra'), wrapped]) == (
        None, dict(kind='position_incomplete', request_ids=['inc']), None)
    # unusable for another reason, or not on the ledger as known: still no locked ending, the leg stops as before
    for exc in (CPAError('known_unusable_response', 'done'), CPAError('known_unusable_response', 'missing'),
                CPAError('missing_usage', 'inc'), RuntimeError('x')):
        assert ending([exc]) == (None, None, None)
    # an unknown request is still read as before
    assert ending([CPAError('unknown', 'lost')])[0] == 'lost'

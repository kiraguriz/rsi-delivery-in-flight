"""Offline: no request is sent. The client's refusing() is replaced by a script of outcomes; the ledger is made here."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
from . import adopt, cut_short


def ledger(tmp_path, rows):
    path = tmp_path / 'luna.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY, state TEXT, receipt TEXT)')
        db.executemany('INSERT INTO calls VALUES (?,?,?)', [(i, s, json.dumps(dict(response_status=r))) for i, s, r in rows])
    return path


def client(tmp_path, script, path):
    class Base:
        def __init__(self):
            self.sent = 0
            self.ledger = SimpleNamespace(path=path)

        def refusing(self, **kwargs):
            outcome = script[self.sent]
            self.sent += 1
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
    return adopt(Base(), tmp_path / 'LUNA_INCOMPLETE_RESENDS.jsonl')


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_a_reply_cut_short_is_sent_again_at_most_twice_and_recorded(tmp_path):
    path = ledger(tmp_path, [('c1', 'known', 'incomplete'), ('c2', 'known', 'incomplete'), ('c3', 'known', 'incomplete'),
                             ('ok', 'known', 'completed'), ('lost', 'unknown', None)])
    assert cut_short(path, 'c1') and not cut_short(path, 'ok') and not cut_short(path, 'lost') and not cut_short(path, 'x')
    log = tmp_path / 'LUNA_INCOMPLETE_RESENDS.jsonl'
    # the original's roles and an exam: cut once, then a whole reply
    luna = client(tmp_path, [CPAError('known_unusable_response', 'c1'), KnownIncompleteAssessment('c2', 'e1'), 'reply'], path)
    assert luna.refusing(system='s', items=[]) == 'reply' and luna.sent == 3
    assert [(r['request_id'], r['attempt'], r['resent']) for r in lines(log)] == [('c1', 1, True), ('c2', 2, True)]
    assert adopt(luna, log) is luna and type(luna).__mro__[1].__name__ == 'Resending'      # mixed in once
    # three cuts in a row: the third goes on as before
    log.unlink()
    luna = client(tmp_path, [CPAError('known_unusable_response', 'c1'), CPAError('known_unusable_response', 'c2'),
                             CPAError('known_unusable_response', 'c3')], path)
    with pytest.raises(CPAError) as raised:
        luna.refusing(system='s', items=[])
    assert raised.value.request_id == 'c3' and [r['resent'] for r in lines(log)] == [True, True, False]
    # unusable for another reason, a request without a result, a refusal: not touched
    for exc in (CPAError('known_unusable_response', 'ok'), CPAError('unknown', 'lost'), CPAError('missing_usage', 'c1'),
                CPAError('not_sent')):
        luna = client(tmp_path, [exc, 'reply'], path)
        with pytest.raises(CPAError):
            luna.refusing(system='s', items=[])
        assert luna.sent == 1

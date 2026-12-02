"""Offline checks of the resend: scripted streams through the real per-request HTTP object, a ledger file made here,
and a stand-in for the Luna client that books a request the way the real one does (known on a terminal event,
unknown when the stream ends without one)."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from opus_hard_screen_v7_20261104.cpa_refusal import RefusalAwareHTTP
from rsi_share_v33.client import CPAError
from . import BEFORE_OUTPUT, BROKE, DEADLINE, WAITS, adopt, kind_of, upstream_error

OPEN = [dict(type='response.created'), dict(type='response.in_progress')]
ERROR = OPEN + [dict(type='error', code='server_error', message='An error occurred while processing your request.')]
GOOD = OPEN + [dict(type='response.output_text.delta'), dict(type='response.completed')]
BROKE_LATE = OPEN + [dict(type='response.output_text.delta')] * 3 + [dict(type='error', code='server_error')]
RUNAWAY = OPEN + [dict(type='response.output_text.delta', long=True)] * 5       # the stand-in takes 900 s over it


class Stream:
    status = 200

    def __init__(self, items, clock):
        self.items, self.clock = items, clock

    def events(self):
        for item in self.items:
            if item.get('long'):
                self.clock.now += 180.
            yield item


class Inner:
    def __init__(self, streams, clock):
        self.streams, self.clock = list(streams), clock

    def call(self, *args, **kwargs):
        return Stream(self.streams.pop(0), self.clock)


class Client:
    """Books like the Luna client: one ledger row per request, known or unknown."""
    def __init__(self, streams, path, *, deadline=100_000.):
        self.now, self.deadline, self.sent, self.outcome = 0., deadline, 0, 'unknown'
        self.http = RefusalAwareHTTP(None, Inner(streams, self), clock=self.clock)
        self.ledger, self.profile = SimpleNamespace(path=path), SimpleNamespace(request_deadline_seconds=900)

    def clock(self):
        return self.now

    def pause(self, seconds):
        self.now += seconds

    def refusing(self, **kwargs):
        self.sent += 1
        rid = f'r{self.sent}'
        kinds = [e.get('type') for e in self.http.call('POST', '/responses', {}, timeout=60, stream=True).events()]
        done = 'response.completed' in kinds
        with sqlite3.connect(self.ledger.path) as db:
            db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)', (
                rid, 'run', 'generation', 'known' if done else self.outcome, .3, 1000, .01 if done else None,
                50 if done else None, '{}', self.now))
        if not done:
            raise CPAError(self.outcome, rid)
        return rid


def client(tmp_path, streams, **kwargs):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / 'usage.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY, run_id, operation, state, reserved_usd, reserved_tokens, '
                   'estimated_usd, actual_tokens, receipt, created)')
    return adopt(Client(streams, path, **kwargs), tmp_path / 'LUNA_RESENDS.jsonl'), path


def ledger(path):
    with sqlite3.connect(path) as db:
        states = dict(db.execute('SELECT id, state FROM calls'))
        table = db.execute("SELECT name FROM sqlite_master WHERE name='capacity_releases'").fetchone()
        audits = {json.loads(x[0])['request_id']: json.loads(x[0])
                  for x in db.execute('SELECT audit_json FROM capacity_releases')} if table else {}
        booked = db.execute('SELECT SUM(COALESCE(estimated_usd,reserved_usd)) FROM calls').fetchone()[0]
    return states, audits, booked


def log(tmp_path):
    path = tmp_path / 'LUNA_RESENDS.jsonl'
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_the_three_kinds_of_request_without_a_result():
    seen = lambda items, seconds=3.: dict(                                       # noqa: E731
        kinds={k: sum(i['type'] == k for i in items) for k in {i['type'] for i in items}},
        errors=[dict(code='server_error')], seconds=seconds)
    assert upstream_error(seen(ERROR)) == dict(code='server_error')
    assert kind_of(seen(ERROR), 900) == kind_of(seen(ERROR + [dict(type='keepalive')] * 3), 900) == BEFORE_OUTPUT
    assert kind_of(seen(BROKE_LATE), 900) == BROKE                   # the model had begun to answer
    assert kind_of(seen(OPEN), 900) == kind_of(None, 900) == BROKE   # nothing came, and no error either
    assert kind_of(seen(ERROR + [dict(type='keepalive')] * 20), 900) == BROKE       # too long to be "at once"
    assert kind_of(seen(BROKE_LATE, 899.), 900) == kind_of(seen(OPEN, 900.), 900) == DEADLINE
    assert kind_of(seen(ERROR, 900.), 900) == BEFORE_OUTPUT          # the provider's own error, whenever it came


def test_a_request_without_a_result_is_booked_at_its_reservation_released_and_sent_again(tmp_path):
    c, path = client(tmp_path, [ERROR, BROKE_LATE, GOOD])
    assert c.refusing(system='s', items=[]) == 'r3' and c.sent == 3 and c.now == WAITS[0] + WAITS[1] == 40
    states, audits, booked = ledger(path)
    assert states == dict(r1='unknown_released', r2='unknown_released', r3='known')
    assert booked == pytest.approx(.3 + .3 + .01)                    # the two failed ones keep their reservations
    assert [(audits[r]['kind'], audits[r]['resent'], audits[r]['replay_prohibited']) for r in ('r1', 'r2')] == [
        (BEFORE_OUTPUT, True, False), (BROKE, True, False)]
    assert all('一般都允许重发吧' in a['authorization'] and '那就重发' in a['authorization'] for a in audits.values())
    rows = log(tmp_path)
    assert [(r['request_id'], r['unknown_kind'], r['attempt'], r['resent'], r['released'], r['wait_seconds'], r['events'])
            for r in rows] == [('r1', BEFORE_OUTPUT, 1, True, True, 10, 3), ('r2', BROKE, 2, True, True, 30, 6)]
    assert rows[0]['error'] == dict(code='server_error', message='An error occurred while processing your request.')


def test_after_the_last_resend_the_request_ends_unknown_as_before(tmp_path):
    c, path = client(tmp_path, [ERROR, BROKE_LATE] * 4)
    with pytest.raises(CPAError) as raised:
        c.refusing(system='s', items=[])
    assert raised.value.outcome == 'unknown' and raised.value.request_id == 'r4'
    assert c.sent == len(WAITS) + 1 == 4 and c.now == sum(WAITS) == 100
    states, audits, booked = ledger(path)
    assert set(states.values()) == {'unknown_released'} and booked == pytest.approx(1.2)
    assert [audits[f'r{i}']['resent'] for i in range(1, 5)] == [True, True, True, False]
    assert [r['resent'] for r in log(tmp_path)] == [True, True, True, False]


def test_a_reply_that_runs_to_the_deadline_is_sent_again_once(tmp_path):
    c, path = client(tmp_path / 'once', [RUNAWAY, GOOD])
    assert c.refusing(system='s', items=[]) == 'r2' and c.now == 900 + WAITS[0]      # its 900 seconds are not taken out
    states, audits, _ = ledger(path)
    assert states == dict(r1='unknown_released', r2='known') and audits['r1']['kind'] == DEADLINE and audits['r1']['resent']
    assert [(r['unknown_kind'], r['stream_seconds'], r['resent']) for r in log(tmp_path / 'once')] == [(DEADLINE, 900., True)]
    c, path = client(tmp_path / 'twice', [RUNAWAY, RUNAWAY, GOOD])
    with pytest.raises(CPAError) as raised:
        c.refusing(system='s', items=[])
    assert raised.value.request_id == 'r2' and c.sent == 2
    assert [r['resent'] for r in log(tmp_path / 'twice')] == [True, False]
    assert ledger(path)[0] == dict(r1='unknown_released', r2='unknown_released')
    # an error at once after a runaway still has its own resends
    c, path = client(tmp_path / 'mixed', [RUNAWAY, ERROR, GOOD])
    assert c.refusing(system='s', items=[]) == 'r3'


def test_a_request_that_was_not_sent_is_left_alone(tmp_path):
    c, path = client(tmp_path, [ERROR, GOOD])
    c.outcome = 'not_sent'                                           # whatever the stream looked like
    with pytest.raises(CPAError):
        c.refusing(system='s', items=[])
    assert ledger(path)[0] == dict(r1='not_sent') and c.sent == 1 and log(tmp_path) == []


def test_no_resend_past_the_deadline_and_no_resend_when_the_release_fails(tmp_path, monkeypatch):
    import luna_resend_v1_20261111 as layer
    c, path = client(tmp_path / 'deadline', [ERROR, GOOD], deadline=5.)
    with pytest.raises(CPAError):
        c.refusing(system='s', items=[])
    states, audits, _ = ledger(path)
    assert states == dict(r1='unknown_released') and audits['r1']['resent'] is False and c.sent == 1

    def locked(*args, **kwargs):
        raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(layer, 'release', locked)
    c, path = client(tmp_path / 'failing', [ERROR, GOOD])
    with pytest.raises(CPAError) as raised:
        c.refusing(system='s', items=[])
    assert raised.value.request_id == 'r1' and c.sent == 1 and ledger(path)[0] == dict(r1='unknown')
    assert [(r['resent'], r['released']) for r in log(tmp_path / 'failing')] == [(False, False)]


def test_adopting_twice_wraps_once_and_goes_with_the_unsent_retry(tmp_path):
    from luna_unsent_retry_v1_20261110 import adopt as patient
    c, path = client(tmp_path, [ERROR, GOOD])
    c.guard, c.sleep = (lambda: None), (lambda s: None)
    patient(c, tmp_path / 'LUNA_UNSENT_RETRIES.jsonl')
    kinds = (type(c), type(c.http))
    adopt(c, tmp_path / 'LUNA_RESENDS.jsonl')
    assert (type(c), type(c.http)) == kinds and type(c).__name__ == 'ResendingClient'
    assert type(c.http).unsent_retry and type(c.http).watches_streams
    assert c.refusing(system='s', items=[]) == 'r2' and ledger(path)[0] == dict(r1='unknown_released', r2='known')

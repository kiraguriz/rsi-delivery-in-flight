"""Offline checks of the retry: a scripted inner HTTP client, a clock that only moves when the code sleeps."""
import json
from types import SimpleNamespace

import pytest

from model_providers_v2.http import Broken, NotSent
from opus_hard_screen_v7_20261104.cpa_refusal import CPARefused, RefusalAwareHTTP
from . import WAITS, adopt


class Inner:
    def __init__(self, script):
        self.script, self.calls = list(script), 0

    def call(self, *args, **kwargs):
        self.calls += 1
        step = self.script.pop(0) if self.script else 'ok'
        if isinstance(step, BaseException):
            raise step
        return SimpleNamespace(status=200, body={}, headers={}, elapsed=.1)


def client(tmp_path, script, *, deadline=10_000., guard=lambda: None):
    now = [0.]

    def sleep(seconds):
        now[0] += seconds
    inner = Inner(script)
    out = SimpleNamespace(http=RefusalAwareHTTP(None, inner), guard=guard, deadline=deadline, clock=lambda: now[0],
                          sleep=sleep)
    adopt(out, tmp_path / 'LUNA_UNSENT_RETRIES.jsonl')
    return out, inner, now


def lines(tmp_path):
    path = tmp_path / 'LUNA_UNSENT_RETRIES.jsonl'
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def refused():
    return NotSent('ConnectionRefusedError: [Errno 61] Connection refused')


def test_a_refused_connection_is_tried_again_and_the_waits_are_recorded(tmp_path):
    c, inner, now = client(tmp_path, [refused(), refused()])
    reply = c.http.call('POST', '/responses', {}, timeout=60, stream=True)
    assert reply.status == 200 and inner.calls == 3 and now[0] == WAITS[0] + WAITS[1] == 7
    rows = lines(tmp_path)
    assert [(r['kind'], r['attempt'], r['wait_seconds']) for r in rows] == [
        ('luna_unsent_retry', 1, 2), ('luna_unsent_retry', 2, 5)]
    assert 'Connection refused' in rows[0]['error']


def test_a_connection_refused_for_ten_minutes_ends_the_request_as_not_sent(tmp_path):
    c, inner, now = client(tmp_path, [refused()] * 50)
    with pytest.raises(NotSent, match='Connection refused'):
        c.http.call('POST', '/responses', {}, timeout=60, stream=True)
    assert inner.calls == len(WAITS) + 1 == 15 and now[0] == sum(WAITS) == 607 and len(lines(tmp_path)) == len(WAITS)


def test_cpas_own_refusal_and_a_broken_connection_are_not_touched(tmp_path):
    c, inner, now = client(tmp_path, [CPARefused(5, 'no usable account', .1)])
    with pytest.raises(CPARefused):
        c.http.call('POST', '/responses', {}, timeout=60, stream=True)
    assert inner.calls == 1 and now[0] == 0 and lines(tmp_path) == []
    c, inner, now = client(tmp_path, [Broken('reset by peer')])
    with pytest.raises(Broken):
        c.http.call('POST', '/responses', {}, timeout=60, stream=True)
    assert inner.calls == 1 and lines(tmp_path) == []


def test_a_stopping_run_or_the_deadline_ends_the_wait_as_not_sent(tmp_path):
    def stopping():
        raise RuntimeError('stop requested')
    c, inner, now = client(tmp_path / 'a', [refused()] * 3, guard=stopping)
    with pytest.raises(NotSent, match='while waiting to connect'):
        c.http.call('POST', '/responses', {}, timeout=60, stream=True)
    assert inner.calls == 1
    c, inner, now = client(tmp_path / 'b', [refused()] * 9, deadline=10.)     # waits 2 and 5 fit, the 10 does not
    with pytest.raises(NotSent, match='Connection refused'):
        c.http.call('POST', '/responses', {}, timeout=60, stream=True)
    assert inner.calls == 3 and now[0] == 7


def test_adopting_twice_wraps_once(tmp_path):
    c, inner, now = client(tmp_path, [])
    kind = type(c.http)
    adopt(c, tmp_path / 'other.jsonl')
    assert type(c.http) is kind and kind.__name__ == 'PatientRefusalAwareHTTP' and c.http.patience['log'].endswith('other.jsonl')
    assert isinstance(c.http, RefusalAwareHTTP)

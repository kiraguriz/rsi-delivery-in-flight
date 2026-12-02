"""Offline tests: no HTTP, no real key, a temporary ledger.

    python -m pytest -q -p no:cacheprovider muse_platform_v1_20261118/test_muse.py     (from the directory above)
"""
import io
import json
import os
import sqlite3
import stat
from pathlib import Path

import pytest

from claude_platform_v1.accounting import BudgetError
from claude_platform_v1.client import ClaudeError
from muse_platform_v1_20261118 import MuseClient, load_config
from muse_platform_v1_20261118 import __main__ as command
from muse_platform_v1_20261118.accounting import usage_cost
from muse_platform_v1_20261118.client import DEFAULT_CONFIG, _key, reservation

KEY = 'test-key-not-real'
TOOL = dict(name='program', description='x', input_schema=dict(type='object', properties={}))


def usage(**extra):
    return dict(dict(input_tokens=100, output_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0),
                **extra)


def events(*, tool=False, model='muse-ember-1.0', broken=False, message_id='msg_fake'):
    """The stream as the provider sends it: a redacted thinking block with no deltas, then text or a tool call."""
    meta = dict(id=message_id, type='message', role='assistant', model=model, content=[], stop_reason=None,
                usage=usage())
    yield dict(type='message_start', message=meta)
    yield dict(type='content_block_start', index=0, content_block=dict(type='redacted_thinking', data='xx'))
    yield dict(type='content_block_stop', index=0)
    if tool:
        yield dict(type='content_block_start', index=1,
                   content_block=dict(type='tool_use', id='tool_1', name='program', input={}))
        yield dict(type='content_block_delta', index=1,
                   delta=dict(type='input_json_delta', partial_json='{"command":"echo 83"}'))
    else:
        yield dict(type='content_block_start', index=1, content_block=dict(type='text', text=''))
        yield dict(type='content_block_delta', index=1, delta=dict(type='text_delta', text='OK'))
    if broken:
        return
    yield dict(type='content_block_stop', index=1)
    yield dict(type='message_delta', delta=dict(stop_reason='tool_use' if tool else 'end_turn'),
               usage=dict(output_tokens=20, output_tokens_details=dict(thinking_tokens=12)))
    yield dict(type='message_stop')


class Response(io.BytesIO):
    def __init__(self, body, status=200, headers=None):
        super().__init__(body)
        self.status, self.headers = status, headers or {}


def stream(**kwargs):
    return Response(''.join(f'event: {e["type"]}\ndata: {json.dumps(e)}\n\n' for e in events(**kwargs)).encode())


def count(n=100):
    return Response(json.dumps(dict(input_tokens=n)).encode())


class Opener:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def open(self, request, timeout):
        self.calls.append(request)
        return self.replies.pop(0)


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv('MUSE_API_KEY', KEY)

    def client(replies, run_id='t1', **limits):
        limits = dict(dict(budget_usd=2.0, max_requests=10, max_tokens=5_000_000, max_seconds=600), **limits)
        opener = Opener(replies)
        made = MuseClient(run_id=run_id, line='opus', ledger_path=tmp_path / 'usage.sqlite3', opener=opener,
                          sleep=lambda s: None, **limits)
        return made, opener
    return client


def rows(client):
    with sqlite3.connect(client.ledger.path) as db:
        return db.execute('SELECT operation, state, reserved_usd, reserved_tokens, estimated_usd, actual_tokens, '
                          'receipt FROM calls ORDER BY created').fetchall()


def test_profile():
    c = load_config()
    assert (c['model'], c['effort'], c['base_url']) == ('muse-ember-1.0', 'high', 'https://api.meta.ai/v1')
    assert c['budget']['ceiling_usd'] == 140 and 'muse-platform-v1' in c['budget']['ledger_file']
    assert c['key'] == dict(env='MUSE_API_KEY', file='~/.config/research-muse/api-key')
    assert c['prices']['short'] == dict(input=0.10, output=0.50, cache_read=0.004, cache_write=0.10)
    assert c['prices']['long_context_above'] == 200000


def test_only_the_official_endpoint(tmp_path):
    other = tmp_path / 'other.toml'
    other.write_text(DEFAULT_CONFIG.read_text().replace('https://api.meta.ai/v1', 'https://example.com/v1'))
    with pytest.raises(ValueError):
        load_config(other)
    bad = tmp_path / 'bad.toml'
    bad.write_text(DEFAULT_CONFIG.read_text().replace('effort = "high"', 'effort = "none"'))
    with pytest.raises(ValueError):
        load_config(bad)


def test_cost_rule():
    prices = load_config()['prices']
    # thinking is inside output_tokens; the details only split it
    a = usage_cost(usage(input_tokens=199, output_tokens=95, cache_read_input_tokens=500,
                         output_tokens_details=dict(thinking_tokens=85)), prices)
    assert a == dict(input_tokens=699, output_tokens=95, total_tokens=794, tier='short',
                     estimated_usd=round((199 * .10 + 500 * .004 + 95 * .50) / 1e6, 9))
    edge = usage_cost(usage(input_tokens=200000, output_tokens=1000), prices)
    over = usage_cost(usage(input_tokens=150001, cache_read_input_tokens=50000, output_tokens=1000), prices)
    assert edge['tier'] == 'short' and edge['estimated_usd'] == 0.0205
    assert over['tier'] == 'long' and over['estimated_usd'] == round((150001 * .30 + 50000 * .012 + 1000 * 1.5) / 1e6, 9)
    written = usage_cost(usage(cache_creation_input_tokens=1000), prices)
    assert written['estimated_usd'] == round((100 * .10 + 1000 * .10 + 10 * .50) / 1e6, 9)
    for raw in (None, {}, dict(input_tokens=100, output_tokens=10), usage(output_tokens=True),
                usage(cache_read_input_tokens=-1)):
        assert usage_cost(raw, prices) is None


def test_reservation_is_a_full_context_at_the_long_rates():
    usd, tokens = reservation(load_config(), 32000)
    assert round(usd, 6) == 0.348 and tokens == 1_032_000


def test_generate_counts_reserves_streams_and_books(make):
    client, opener = make([count(172), stream()])
    result = client.generate(messages=[dict(role='user', content='hi')], system='s', tools=[TOOL],
                             max_output_tokens=32000)
    assert result.text == 'OK' and result.message['content'][0]['type'] == 'redacted_thinking'
    first, second = opener.calls
    assert first.full_url == 'https://api.meta.ai/v1/messages/count_tokens'
    assert second.full_url == 'https://api.meta.ai/v1/messages'
    for call in opener.calls:
        headers = {k.lower(): v for k, v in call.header_items()}
        assert headers['authorization'] == 'Bearer ' + KEY and headers['anthropic-version'] == '2023-06-01'
        assert 'anthropic-beta' not in headers and 'anthropic-workspace-id' not in headers
    counted, sent = json.loads(first.data), json.loads(second.data)
    assert 'max_tokens' not in counted and 'stream' not in counted
    assert sent['model'] == 'muse-ember-1.0' and sent['output_config'] == dict(effort='high')
    assert sent['thinking'] == dict(type='adaptive') and sent['stream'] is True and sent['max_tokens'] == 32000
    assert sent['tool_choice'] == dict(type='auto', disable_parallel_tool_use=True)
    (op1, st1, usd1, tok1, booked1, _, _), (op2, st2, usd2, tok2, booked2, actual2, receipt) = rows(client)
    assert (op1, st1, usd1, tok1, booked1) == ('/messages/count_tokens', 'known', 0.0, 0, 0.0)
    assert (op2, st2, round(usd2, 6), tok2) == ('/messages', 'known', 0.348, 1_032_000)
    assert booked2 == round((100 * .10 + 20 * .50) / 1e6, 9) and actual2 == 120
    receipt = json.loads(receipt)
    assert receipt['usage']['output_tokens_details'] == dict(thinking_tokens=12) and receipt['effort'] == 'high'
    assert receipt['provider'] == 'muse' and KEY not in json.dumps(receipt)


def test_tool_call_and_assistant_turn_carried_back(make):
    client, _ = make([count(), stream(tool=True)])
    result = client.generate(messages=[dict(role='user', content='go')], tools=[TOOL], max_output_tokens=2000)
    assert [(c['name'], c['input']) for c in result.tool_calls] == [('program', dict(command='echo 83'))]
    assert result.assistant_message()['content'][0] == dict(type='redacted_thinking', data='xx')
    assert json.loads(result.function_output()[0]['arguments']) == dict(command='echo 83')


def test_a_broken_stream_stays_held_and_is_not_sent_again(make):
    client, opener = make([count(), stream(broken=True), stream()])
    with pytest.raises(ClaudeError) as caught:
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert caught.value.outcome == 'unknown' and len(opener.calls) == 2
    last = rows(client)[-1]
    assert last[1] == 'unknown' and last[4] is None and round(last[2], 6) == 0.303


def test_another_model_in_the_reply_is_refused(make):
    client, _ = make([count(), stream(model='muse-spark-1.3')])
    with pytest.raises(ClaudeError) as caught:
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert caught.value.outcome == 'unexpected_model' and rows(client)[-1][1] == 'known_missing_usage'


def test_a_reflected_key_never_reaches_the_ledger(make):
    client, _ = make([count(), stream(message_id='msg_' + KEY)])
    result = client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert KEY not in json.dumps(result.receipt) and all(KEY not in r[6] for r in rows(client))


def test_rate_limit_is_retried_and_other_refusals_are_not(make):
    limited = Response(json.dumps(dict(error=dict(type='rate_limit_error'))).encode(), status=429)
    client, opener = make([count(), limited, stream()])
    assert client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000).text == 'OK'
    assert [r[1] for r in rows(client)] == ['known', 'rejected', 'known'] and rows(client)[1][4] == 0.0
    refused = Response(json.dumps(dict(error=dict(type='invalid_request_error'))).encode(), status=400)
    client, opener = make([count(), refused, stream()])
    with pytest.raises((ClaudeError, BudgetError)):
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert len(opener.calls) == 2


def test_server_error_is_unknown_and_held(make):
    down = Response(b'{}', status=503)
    client, opener = make([count(), down, stream()])
    with pytest.raises(ClaudeError) as caught:
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert caught.value.outcome == 'unknown' and rows(client)[-1][1] == 'unknown' and len(opener.calls) == 2


def test_the_ceiling_of_140_dollars(make, tmp_path):
    with pytest.raises(BudgetError):
        make([], budget_usd=140.01)
    client, _ = make([count(), stream()], budget_usd=140.0)
    with sqlite3.connect(client.ledger.path) as db:
        db.execute("INSERT INTO runs VALUES ('old','opus',140.0,10,10,0,'x')")
        db.execute("INSERT INTO calls VALUES ('c0','old','/messages','known',0.3,1,139.8,1,'{}',0)")
    with pytest.raises(BudgetError):                      # 139.8 held + a reservation of 0.303 would pass 140
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert [r[0] for r in rows(client)] == ['/messages', '/messages/count_tokens']


def test_run_limits(make):
    client, _ = make([count(), stream()], budget_usd=0.2)
    with pytest.raises(BudgetError):                      # the run's own cash cannot hold one reservation
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    client, opener = make([count(900000)], run_id='t2')
    with pytest.raises(ClaudeError) as caught:            # counted input over the hard cap: nothing is generated
        client.generate(messages=[dict(role='user', content='hi')], max_output_tokens=2000)
    assert caught.value.outcome == 'input_limit_before_generation' and len(opener.calls) == 1


def test_key_file_must_be_private(tmp_path, monkeypatch):
    monkeypatch.delenv('MUSE_API_KEY', raising=False)
    path = tmp_path / 'api-key'
    path.write_text('abc\n')
    cfg = dict(key=dict(env='MUSE_API_KEY', file=str(path)))
    os.chmod(path, 0o644)
    with pytest.raises(ValueError):
        _key(cfg)
    os.chmod(path, 0o600)
    assert _key(cfg) == 'abc' and stat.S_IMODE(path.stat().st_mode) == 0o600
    path.write_text('a b\n')
    with pytest.raises(ValueError):
        _key(cfg)


def test_compaction_is_not_offered(make):
    client, opener = make([])
    with pytest.raises(ClaudeError) as caught:
        client.compact(messages=[dict(role='user', content='hi')])
    assert caught.value.outcome == 'compaction_unsupported' and not opener.calls


def test_the_probe_is_booked_once(tmp_path, monkeypatch):
    probe = dict(model='muse-ember-1.0', utc='2026-11-19T01:00:56Z', cap=dict(requests=8, usd=0.05), steps=dict(
        count=dict(path='/messages/count_tokens', status=200, seconds=1.0),
        plain=dict(path='/messages', status=200, seconds=1.0, stop_reason='end_turn', usd=4.8e-05,
                   usage=dict(input_tokens=32, output_tokens=90, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0))))
    source = tmp_path / 'PROBE.json'
    source.write_text(json.dumps(probe))
    monkeypatch.setattr(command, 'PROBE', source)
    cfg = load_config()
    cfg['budget'] = dict(cfg['budget'], ledger_file=str(tmp_path / 'usage.sqlite3'))
    held = command.seed_probe(cfg)
    assert held == dict(requests=2, held_usd=4.8e-05, by_state=dict(known=dict(requests=2, usd=4.8e-05)))
    with sqlite3.connect(tmp_path / 'usage.sqlite3') as db:
        created = db.execute('SELECT created, actual_tokens FROM calls ORDER BY created').fetchall()
    assert created == [(1795050056.0, 0), (1795050057.0, 122)]
    with pytest.raises(SystemExit):
        command.seed_probe(cfg)

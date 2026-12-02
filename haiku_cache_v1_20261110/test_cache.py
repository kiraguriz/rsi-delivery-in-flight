"""Offline checks of the cache markers: a fake provider, a temporary ledger, no network."""
import copy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'claude_platform_v1/tests'))
from test_claude import Opener, count, stream, usage                      # the shared client's own fake provider
from claude_platform_v1.client import native_tools
from claude_platform_v2.client import ClaudeClient
from model_providers_v2.native_tools import definitions
from opus_git_stagger_v1_20261103 import verifier_cap
from . import MARK, adopt, cached

SYSTEM = 'Inspect the candidate and publish a report.'
TOOLS = native_tools(definitions('actor'))


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-fake-secret')

    def client(replies):
        opener = Opener(replies)
        c = ClaudeClient(run_id='test', line='opus', budget_usd=10, max_requests=20, max_tokens=10_000_000,
                         max_seconds=3600, ledger_path=tmp_path / 'ledger.sqlite3', opener=opener,
                         sleep=lambda _: None)
        verifier_cap.adopt(c, tmp_path / 'CAP_TRUNCATIONS.jsonl')          # as the run's create_clients does
        return adopt(c), opener
    return client


def bodies(opener):
    return [(call.full_url.rsplit('/v1', 1)[1], json.loads(call.data)) for call in opener.calls]


def test_the_markers_are_the_only_change_to_a_generation_request():
    body = dict(model='claude-haiku-5-5', system=SYSTEM, tools=TOOLS, messages=[dict(role='user', content='hello')],
                thinking={'type': 'adaptive'}, output_config={'effort': 'high'}, max_tokens=100, stream=True)
    before = copy.deepcopy(body)
    out = cached(body)
    assert body == before
    assert out['cache_control'] == MARK and out['system'] == [dict(type='text', text=SYSTEM, cache_control=MARK)]
    for key in before:
        if key != 'system':
            assert out[key] == before[key]
    assert set(out) == set(before) | {'cache_control'}
    assert cached(dict(body, system=''))['system'] == ''                   # nothing to mark


def test_a_generation_is_marked_and_its_token_count_is_not(make):
    client, opener = make([count(), stream(tool=True), count(), stream()])
    first = client.generate(system=SYSTEM, tools=TOOLS, messages=[dict(role='user', content='hello')])
    history = [dict(role='user', content='hello'), first.assistant_message(),
               dict(role='user', content=[dict(type='tool_result', tool_use_id='tool_1', content='/app')])]
    client.generate(system=SYSTEM, tools=TOOLS, messages=history)
    (p1, c1), (p2, g1), (p3, c2), (p4, g2) = bodies(opener)
    assert (p1, p2, p3, p4) == ('/messages/count_tokens', '/messages', '/messages/count_tokens', '/messages')
    for body in (c1, c2):
        assert 'cache_control' not in body and body['system'] == SYSTEM
    for body in (g1, g2):
        assert body['cache_control'] == MARK
        assert body['system'] == [dict(type='text', text=SYSTEM, cache_control=MARK)]
        assert body['tools'] == TOOLS and body['thinking'] == {'type': 'adaptive'}
    assert g2['messages'][:2] == g1['messages'] + [first.assistant_message()]   # the second extends the first
    assert all('cache_control' not in json.dumps(m) for m in g2['messages'])


def test_cache_reads_and_writes_are_priced_and_counted_as_input(make):
    raw = dict(usage(), cache_read_input_tokens=20_000, cache_creation_input_tokens=3_000,
               cache_creation=dict(ephemeral_5m_input_tokens=3_000, ephemeral_1h_input_tokens=0))
    client, opener = make([count(), stream(tool=True, raw_usage=raw)])
    result = client.generate(system=SYSTEM, tools=TOOLS, messages=[dict(role='user', content='hello')])
    cost, rates = result.receipt['cost'], client.cfg['prices']
    short = rates['short']
    assert cost['input_tokens'] == 100 + 20_000 + 3_000 and cost['tier'] == 'short'
    assert cost['total_tokens'] == cost['input_tokens'] + cost['output_tokens']
    assert cost['estimated_usd'] == pytest.approx((100 * short['input'] + 20_000 * short['cache_read']
        + 3_000 * short['cache_write_5m'] + cost['output_tokens'] * short['output']) / rates['per_tokens'])
    assert result.receipt['usage']['cache_read_input_tokens'] == 20_000


def test_a_compaction_request_is_sent_as_before(make):
    client, opener = make([count(), count()])
    with pytest.raises(Exception):                                       # the fake answers a count, not a summary
        client.compact(system=SYSTEM, tools=TOOLS, messages=[dict(role='user', content='hello'),
                                                             dict(role='assistant', content='ok')])
    path, body = bodies(opener)[-1]
    assert path == '/messages' and 'compaction' in body
    assert 'cache_control' not in body and body['system'] == SYSTEM


def test_adoption_keeps_the_runs_client_and_happens_once(make):
    client, _ = make([])
    kind = type(client)
    assert issubclass(kind, verifier_cap.Client) and kind.prompt_cache
    assert type(adopt(client)) is kind
    assert kind.generate is verifier_cap.Client.generate                 # the cut-off resampling is still in front

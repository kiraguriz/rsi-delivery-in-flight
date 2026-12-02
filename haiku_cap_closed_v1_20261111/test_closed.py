"""Offline: no request is sent. The shared client's generate is replaced by a script of replies."""
import json

import pytest

import claude_platform_v2.client as shared
from claude_platform_v1.client import Result
from haiku_cache_v1_20261110 import adopt as cache
from opus_git_stagger_v1_20261103 import protocol as rule, verifier_cap
from rsi_ladder_v1_20261109.campaign import known_ending
from . import Closed, adopt, mark

THINKING = dict(type='thinking', thinking='', signature='s')
ACTION = dict(type='tool_use', id='t', name='program', input={})


def reply(n, stop, content, **more):
    return Result(f'r{n}', dict(usage=dict(output_tokens=32000), cost=dict(estimated_usd=.01)),
                  dict(stop_reason=stop, content=list(content), **more))


def client(tmp_path, monkeypatch, replies, cached=True):
    sent = []

    def generate(self, **kwargs):
        sent.append(kwargs)
        return replies[len(sent) - 1]
    monkeypatch.setattr(shared.ClaudeClient, 'generate', generate)
    haiku = object.__new__(verifier_cap.Client)
    haiku.record = tmp_path / 'CAP_TRUNCATIONS.jsonl'
    if cached:
        cache(haiku)
    return adopt(haiku), sent


def notes(tmp_path):
    return [json.loads(line) for line in (tmp_path / 'CAP_TRUNCATIONS.jsonl').read_text().splitlines()]


def test_the_class_sits_between_the_rule_and_the_shared_client(tmp_path, monkeypatch):
    haiku, _ = client(tmp_path, monkeypatch, [])
    order = type(haiku).__mro__
    assert order.index(verifier_cap.Client) + 1 == order.index(Closed) == order.index(shared.ClaudeClient) - 1
    assert type(haiku).prompt_cache and type(haiku).cap_closed
    assert adopt(haiku) is haiku and type(haiku).__mro__ == order            # adopted once
    with pytest.raises(TypeError):
        adopt(object.__new__(shared.ClaudeClient))


def test_a_reply_that_spent_its_cap_thinking_is_sent_again_and_the_next_reply_is_kept(tmp_path, monkeypatch):
    kept = reply(2, 'tool_use', [THINKING, ACTION])
    haiku, sent = client(tmp_path, monkeypatch, [reply(1, 'max_tokens', [THINKING]), kept])
    assert haiku.generate(system='s', messages=['m']) is kept
    assert sent == [dict(system='s', messages=['m'])] * 2                    # the identical request
    assert [(n['kind'], n.get('block')) for n in notes(tmp_path)] == [('cap_truncation', 'closed:thinking'),
                                                                      ('cap_truncation_resampled', None)]
    assert notes(tmp_path)[1]['cut'] == ['r1'] and notes(tmp_path)[1]['kept'] == 'r2'


def test_every_attempt_cut_ends_the_position_with_the_rules_own_ending(tmp_path, monkeypatch):
    cuts = [reply(1, 'max_tokens', [THINKING]), reply(2, 'max_tokens', [], cap_truncated_block='tool_use'),
            reply(3, 'max_tokens', [])]
    haiku, sent = client(tmp_path, monkeypatch, cuts, cached=False)
    with pytest.raises(verifier_cap.CapTruncation) as stopped:
        haiku.generate(system='s')
    assert len(sent) == 1 + rule.CAP_RESAMPLES == 3 and stopped.value.attempts == ['r1', 'r2', 'r3']
    try:                                                                     # as the original's loop reports it
        raise RuntimeError('Phase 1 ended at infra') from stopped.value
    except RuntimeError as wrapped:
        assert known_ending(wrapped) == dict(kind='position_cap_truncated', request_ids=['r1', 'r2', 'r3'])
    assert [n.get('block') for n in notes(tmp_path)] == ['closed:thinking', 'tool_use', 'closed:None', None]


def test_only_a_reply_that_ended_at_the_cap_is_marked(tmp_path, monkeypatch):
    whole = [reply(1, 'tool_use', [THINKING, ACTION]), reply(2, 'end_turn', [dict(type='text', text='x')])]
    haiku, sent = client(tmp_path, monkeypatch, whole)
    assert [haiku.generate() for _ in whole] == whole and len(sent) == 2
    assert not (tmp_path / 'CAP_TRUNCATIONS.jsonl').exists()
    assert all('cap_truncated_block' not in r.message for r in whole)
    marked = dict(stop_reason='max_tokens', content=[], cap_truncated_block='tool_use')
    assert not mark(marked) and marked['cap_truncated_block'] == 'tool_use'  # the rule's own mark stays

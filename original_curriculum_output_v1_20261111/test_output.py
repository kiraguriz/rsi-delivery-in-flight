"""Offline: no request is sent. The shared client's generate is replaced by a script of replies."""
import re

import claude_platform_v2.client as shared
from claude_platform_v1.client import Result
from haiku_cache_v1_20261110 import adopt as cache
from haiku_cap_closed_v1_20261111 import adopt as closed
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_live_round_v1_20261109 import protocol as live
from rsiagent_return_v3 import bootstrap
from rsiagent_return_v3.transport import request_scope
from . import LANE, ORIGINAL, SCOPES, adopt


def client(tmp_path, monkeypatch, replies):
    sent = []

    def generate(self, **kwargs):
        sent.append(dict(kwargs))
        return replies[len(sent) - 1]
    monkeypatch.setattr(shared.ClaudeClient, 'generate', generate)
    haiku = object.__new__(verifier_cap.Client)
    haiku.record = tmp_path / 'CAP_TRUNCATIONS.jsonl'
    return adopt(closed(cache(haiku))), sent


def reply(n, stop='tool_use'):
    return Result(f'r{n}', dict(usage={}, cost={}), dict(stop_reason=stop, content=[]))


def test_the_two_limits_are_the_lanes_and_the_originals_own():
    assert LANE == live.VERIFIER_OUTPUT_CAP == 32000
    role = (bootstrap.FRAMEWORK / 'config' / 'roles' / 'curriculum.yaml').read_text()
    assert [int(n) for n in re.findall(r'^max_tokens:\s*(\d+)', role, re.M)] == [ORIGINAL]
    assert ORIGINAL <= 128000                                     # the model's own limit in the Haiku profile


def test_a_curriculum_request_goes_out_with_the_originals_limit_and_nothing_else_changes(tmp_path, monkeypatch):
    haiku, sent = client(tmp_path, monkeypatch, [reply(n) for n in range(1, 6)])
    for scope in SCOPES:
        with request_scope(scope, 'session', 1):
            haiku.generate(system='s', messages=['m'], max_output_tokens=LANE)
    assert sent == [dict(system='s', messages=['m'], max_output_tokens=ORIGINAL)] * 2
    for scope in ('phase1-practice', 'phase2-target', 'assessment'):  # the checker, in the original and in ours
        with request_scope(scope, 'ep001', 1):
            haiku.generate(system='s', messages=['m'], max_output_tokens=LANE)
    assert [s['max_output_tokens'] for s in sent[2:]] == [LANE] * 3
    assert type(haiku).curriculum_output == ORIGINAL and type(haiku).prompt_cache and type(haiku).cap_closed
    assert adopt(haiku) is haiku and type(haiku).__mro__[0].__name__.count('Raised') == 1


def test_a_cut_curriculum_reply_is_sent_again_at_the_same_raised_limit(tmp_path, monkeypatch):
    haiku, sent = client(tmp_path, monkeypatch, [reply(1, 'max_tokens'), reply(2)])
    with request_scope('phase1-curriculum', 'session', 1):
        assert haiku.generate(messages=['m'], max_output_tokens=LANE).request_id == 'r2'
    assert [s['max_output_tokens'] for s in sent] == [ORIGINAL, ORIGINAL]

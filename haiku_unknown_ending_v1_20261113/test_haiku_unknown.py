from claude_platform_v1.client import ClaudeError
from rsi_ladder_v1_phase2_20261110 import phases
import haiku_unknown_ending_v1_20261113 as h


def test_an_unknown_haiku_request_is_an_unknown_request(monkeypatch):
    monkeypatch.setattr(phases, 'ending', lambda excs: (None, None, None))
    h.adopt()
    h.adopt()
    try:
        raise RuntimeError('Phase 1 ended at infra') from ClaudeError('unknown', 'r-503', 503)
    except RuntimeError as exc:
        assert phases.ending([exc]) == ('r-503', None, None)
    assert phases.ending([ClaudeError('rejected', 'r-400', 400)]) == (None, None, None)

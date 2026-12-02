"""Offline: a phase whose Verifier Agent reached its wall ceiling ends the original's part; nothing else changes."""
from rsi_ladder_v1_phase2_20261110 import phases
import original_verifier_ceiling_v1_20261113 as ceiling

REASON = ('Phase 1 ended at infra: PracticeInfrastructureError: Phase-1 Verifier Agent ended without PASS/FAIL: '
          'Verifier Agent ended at emergency/infrastructure status safety_ceiling')


class PracticeInfrastructureError(RuntimeError):
    pass


def test_the_verifier_ceiling_is_a_known_interruption_and_other_endings_stay(monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)
    before = phases.ending
    ceiling.adopt()
    assert ceiling.adopt() is phases.ending and phases.ending is not before
    assert phases.ending([phases.PhaseNotFinished(REASON)]) == (
        None, dict(kind='verifier_wall_ceiling', request_ids=[]), None)
    # Phase 2 raises the original's error itself, possibly wrapped
    try:
        try:
            raise PracticeInfrastructureError('Verifier Agent ended at emergency/infrastructure status safety_ceiling')
        except PracticeInfrastructureError as inner:
            raise RuntimeError('practice stopped') from inner
    except RuntimeError as outer:
        assert phases.ending([outer])[1]['kind'] == 'verifier_wall_ceiling'
    # anything else is as before: nothing found, so the leg stops
    assert phases.ending([phases.PhaseNotFinished('Phase 1 ended at infra: ValueError: something else')]) == (
        None, None, None)
    assert phases.ending([RuntimeError(REASON.replace('safety_ceiling', 'stalled'))]) == (None, None, None)

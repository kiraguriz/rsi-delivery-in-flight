"""Offline: a stop the original makes by its own rules ends the original's part; any other ending is as before."""
import pytest

from rsi_ladder_v1_phase2_20261110 import phases
import original_own_stops_v1_20261116 as own
import original_role_budget_v1_20261116 as budget
import original_verifier_ceiling_v1_20261113 as ceiling
import original_vm_boundary_v1_20261115 as boundary


class PracticeInfrastructureError(RuntimeError):
    pass


class AgenticVerifierNoProgressError(RuntimeError):
    pass


P1 = 'Phase 1 ended at infra: '                                      # phase1_wave: finish("infra", f"{type}: {exc}")
P2 = 'Practice stopped without semantic completion: infra: '        # unified_evolution: finish("infra", str(exc))
SEEN = [  # (how the phase reports it, which)
    (P1 + 'PracticeInfrastructureError: ACTOR phase ended at emergency/infrastructure status safety_ceiling', 'ceiling'),
    (P2 + 'ACTOR phase ended at emergency/infrastructure status safety_ceiling', 'ceiling'),
    (P2 + 'CURRICULUM phase ended at emergency/infrastructure status safety_ceiling', 'ceiling'),
    (P1 + 'PracticeInfrastructureError: Curriculum wave phase ended at infrastructure status safety_ceiling', 'ceiling'),
    (P2 + 'ACTOR handoff exhausted its cumulative transport budget', 'cumulative_budget'),
    (P2 + 'Phase-2 resume refused: Actor setup exhausted remaining budget', 'setup_budget'),
    (P2 + 'Phase-2 resume refused: Verifier setup exhausted remaining budget', 'setup_budget'),
    (P2 + 'Phase-2 resume refused: Verifier infrastructure absence is not an evidence request', 'verifier_absent'),
    (P2 + 'ACTOR handoff made no executable progress in 3 consecutive segments; runtime recovery is required', 'stall'),
    (P1 + 'PracticeInfrastructureError: Curriculum wave produced no Program or Look actions in 3 consecutive segments; '
          'retrying requires runtime review, not a convergence decision', 'stall'),
    (P2 + 'AgenticVerifierNoProgressError: Verifier Agent produced no Program or Look actions in 3 consecutive '
          'segments; runtime recovery is required before verification can continue', 'stall'),
    ('Phase 1 ended at quarantined: ACTOR handoff failed the target boundary', 'quarantined'),
    ('Practice stopped without semantic completion: quarantined: CURRICULUM handoff failed the target boundary',
     'quarantined'),
]


@pytest.fixture
def rule(monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)
    ceiling.adopt()
    boundary.adopt()
    budget.adopt()
    before = phases.ending
    own.adopt()
    assert own.adopt() is phases.ending and phases.ending is not before
    assert all(getattr(phases.ending, mark) for mark in ('verifier_ceiling', 'vm_boundary', 'role_budget'))
    return phases.ending


@pytest.mark.parametrize('text, which', SEEN)
def test_each_stop_of_the_original_is_a_known_interruption(rule, text, which):
    for exc in (RuntimeError(text), phases.PhaseNotFinished(text)):
        lost, known, docker = rule([exc])
        assert lost is None and docker is None and (known['kind'], known['which']) == ('original_stop', which)


def test_as_the_original_raises_them(rule):
    assert rule([PracticeInfrastructureError('ACTOR phase ended at emergency/infrastructure status safety_ceiling')])[
        1]['which'] == 'ceiling'
    assert rule([AgenticVerifierNoProgressError('Verifier Agent produced no Program or Look actions in 3 consecutive '
                                                'segments')])[1]['which'] == 'stall'
    try:
        try:
            raise PracticeInfrastructureError('Phase-2 resume refused: Actor setup exhausted remaining budget')
        except PracticeInfrastructureError as inner:
            raise RuntimeError(P2 + 'Phase-2 resume refused: Actor setup exhausted remaining budget') from inner
    except RuntimeError as exc:
        assert own.own_stop(exc)['which'] == 'setup_budget'


def test_the_rules_adopted_before_still_answer_first(rule):
    assert rule([RuntimeError(P2 + 'Phase-2 resume refused: practice Actor remaining budget exhausted')])[1][
        'kind'] == 'role_budget'
    assert rule([RuntimeError(P2 + 'canonical memory push failed')])[1]['kind'] == 'vm_boundary'
    assert rule([phases.PhaseNotFinished('Phase 1 ended at infra: Verifier Agent ended at emergency/infrastructure '
                                         'status safety_ceiling')])[1]['kind'] == 'verifier_wall_ceiling'


@pytest.mark.parametrize('exc', [
    RuntimeError(P2 + 'ACTOR phase ended at emergency/infrastructure status infra'),         # a model request failed
    RuntimeError(P2 + 'Actor execution evidence push failed'),                                # ours to look at
    RuntimeError(P2 + 'Phase-2 resume refused: archived practice input changed: x'),          # an integrity check
    phases.PhaseNotFinished('Phase 1 ended at infra: KeyboardInterrupt: external interruption'),
    RuntimeError('ACTOR phase ended at emergency/infrastructure status safety_ceiling'),      # not the loop's status
    ValueError(P2 + 'ACTOR handoff exhausted its cumulative transport budget'),               # not the original's type
    RuntimeError('Target memory upload failed'),
    RuntimeError('quarantined: outside the loop'),
])
def test_anything_else_still_stops_the_leg(rule, exc):
    assert rule([exc]) == (None, None, None)

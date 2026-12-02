"""Offline: the stops found on the second read end the original's part; anything else is as before."""
import pytest

from rsi_ladder_v1_phase2_20261110 import phases
import original_own_stops_v1_20261116 as v1
import original_own_stops_v2_20261116 as v2
import original_role_budget_v1_20261116 as budget
import original_verifier_ceiling_v1_20261113 as ceiling
import original_vm_boundary_v1_20261115 as boundary


class PracticeInfrastructureError(RuntimeError):
    pass


class PracticePublicationError(PracticeInfrastructureError):
    pass


P1 = 'Phase 1 ended at infra: '
P2 = 'Practice stopped without semantic completion: infra: '
LEG7 = P2 + 'owned project root is absent, empty, or unsafe'       # leg 7's FAILURE.json, verbatim
SEEN = [
    (LEG7, 'unsafe_project'),
    (P1 + 'PracticePublicationError: owned project root is absent, empty, or unsafe', 'unsafe_project'),
    (P1 + 'PracticeInfrastructureError: Phase-1 Verifier Agent ended without PASS/FAIL: report lacks a token',
     'no_verdict'),
    (P2 + 'practice Agentic Verifier ended without PASS/FAIL: Verifier Agent ended a segment early', 'no_verdict'),
    (P2 + 'ACTOR phase ended at emergency/infrastructure status evolve', 'status_evolve'),
    (P1 + 'PracticeInfrastructureError: Curriculum wave phase ended at infrastructure status evolve', 'status_evolve'),
]


@pytest.fixture
def rule(monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)
    ceiling.adopt()
    boundary.adopt()
    budget.adopt()
    v1.adopt()
    before = phases.ending
    v2.adopt()
    assert v2.adopt() is phases.ending and phases.ending is not before
    assert all(getattr(phases.ending, mark) for mark in ('verifier_ceiling', 'vm_boundary', 'role_budget',
                                                         'original_stop', 'original_stop_v2'))
    return phases.ending


@pytest.mark.parametrize('text, which', SEEN)
def test_each_stop_is_a_known_interruption(rule, text, which):
    for exc in (RuntimeError(text), phases.PhaseNotFinished(text)):
        lost, known, docker = rule([exc])
        assert lost is None and docker is None and (known['kind'], known['which']) == ('original_stop', which)


def test_the_verifier_ceiling_as_a_plain_runtime_error(rule):
    text = P2 + 'Verifier Agent ended at emergency/infrastructure status safety_ceiling'
    assert rule([RuntimeError(text)])[1]['which'] == 'ceiling'                       # v1 and the rule before: no
    assert rule([phases.PhaseNotFinished(text)])[1]['kind'] == 'verifier_wall_ceiling'   # the rule before answers


def test_as_the_original_raises_it(rule):
    assert rule([PracticePublicationError('owned project root is absent, empty, or unsafe')])[1]['which'] == \
        'unsafe_project'


def test_leg_7_stopped_without_it_and_would_not_with_it(monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)
    for adopt in (ceiling.adopt, boundary.adopt, budget.adopt, v1.adopt):
        adopt()
    assert phases.ending([RuntimeError(LEG7)]) == (None, None, None)
    v2.adopt()
    assert phases.ending([RuntimeError(LEG7)])[1]['which'] == 'unsafe_project'


def test_the_rules_adopted_before_still_answer_first(rule):
    assert rule([RuntimeError(P2 + 'ACTOR phase ended at emergency/infrastructure status safety_ceiling')])[1][
        'which'] == 'ceiling'
    assert rule([phases.PhaseNotFinished(P1 + 'PracticeInfrastructureError: Phase-1 Verifier Agent ended without '
                                         'PASS/FAIL: Verifier Agent ended at emergency/infrastructure status '
                                         'safety_ceiling')])[1]['kind'] == 'verifier_wall_ceiling'
    assert rule([RuntimeError(P2 + 'Phase-2 resume refused: practice Actor remaining budget exhausted')])[1][
        'kind'] == 'role_budget'


@pytest.mark.parametrize('exc', [
    RuntimeError(P2 + 'ACTOR phase ended at emergency/infrastructure status infra'),             # dead VM
    RuntimeError(P2 + 'Verifier Agent ended at emergency/infrastructure status infra'),
    phases.PhaseNotFinished(P1 + 'PracticeInfrastructureError: Curriculum wave phase ended at infrastructure status '
                                 'infra'),
    RuntimeError(P2 + 'owned project root was absent, empty, or could not be captured'),          # capture transport
    RuntimeError(P2 + 'could not inspect owned project shape'),
    RuntimeError(P2 + 'terminal memory pull was incomplete'),
    RuntimeError(P2 + 'Actor execution evidence push failed'),
    RuntimeError('owned project root is absent, empty, or unsafe'),                               # not the loop's
    ValueError(LEG7),
])
def test_anything_else_still_stops_the_leg(rule, exc):
    assert rule([exc]) == (None, None, None)

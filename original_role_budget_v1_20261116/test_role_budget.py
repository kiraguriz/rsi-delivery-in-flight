"""Offline: the original's refusal to resume a spent practice role ends the original's part; nothing else changes."""
from rsi_ladder_v1_phase2_20261110 import phases
import original_role_budget_v1_20261116 as budget
import original_verifier_ceiling_v1_20261113 as ceiling
import original_vm_boundary_v1_20261115 as boundary

PHASE2 = ('Practice stopped without semantic completion: infra: Phase-2 resume refused: practice Actor remaining '
          'budget exhausted')                                                    # 2026-11-16, block 4


class PracticeInfrastructureError(RuntimeError):
    pass


def test_a_spent_role_is_a_known_interruption_and_other_endings_stay(monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)
    ceiling.adopt()
    boundary.adopt()
    before = phases.ending
    budget.adopt()
    assert budget.adopt() is phases.ending and phases.ending is not before
    assert phases.ending.verifier_ceiling and phases.ending.vm_boundary
    lost, known, docker = phases.ending([RuntimeError(PHASE2)])
    assert lost is None and docker is None and known['kind'] == 'role_budget' and 'Actor' in known['detail']
    assert phases.ending([PracticeInfrastructureError(
        'Phase-2 resume refused: practice Verifier remaining budget exhausted')])[1]['kind'] == 'role_budget'
    # the rules adopted before still answer first
    assert phases.ending([RuntimeError('Practice stopped without semantic completion: infra: canonical memory push '
                                       'failed')])[1]['kind'] == 'vm_boundary'
    assert phases.ending([phases.PhaseNotFinished(
        'Phase 1 ended at infra: Verifier Agent ended at emergency/infrastructure status safety_ceiling')])[1][
        'kind'] == 'verifier_wall_ceiling'
    # anything else is as before: nothing found, so the leg stops
    assert phases.ending([RuntimeError('Practice stopped without semantic completion: infra: Phase-2 resume refused: '
                                       'original role budget exhausted')]) == (None, None, None)
    assert phases.ending([RuntimeError('practice Actor remaining budget exhausted, outside the loop')]) == (
        None, None, None)
    assert phases.ending([ValueError(PHASE2)]) == (None, None, None)


def test_the_real_exception_chain_of_block_4_is_found():
    try:
        try:
            raise PracticeInfrastructureError('Phase-2 resume refused: practice Actor remaining budget exhausted')
        except PracticeInfrastructureError as inner:
            raise RuntimeError(PHASE2) from inner
    except RuntimeError as exc:
        assert budget.role_budget(exc)['kind'] == 'role_budget'

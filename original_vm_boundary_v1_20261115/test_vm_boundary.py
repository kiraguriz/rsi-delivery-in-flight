"""Offline: the original's container-boundary failures end the original's part; nothing else changes."""
from rsi_ladder_v1_phase2_20261110 import phases
import original_verifier_ceiling_v1_20261113 as ceiling
import original_vm_boundary_v1_20261115 as boundary

PHASE2 = 'Practice stopped without semantic completion: infra: canonical memory push failed'   # 2026-11-15, block 8


class PracticeInfrastructureError(RuntimeError):
    pass


def test_a_container_boundary_failure_is_a_known_interruption_and_other_endings_stay(monkeypatch):
    monkeypatch.setattr(phases, 'ending', phases.ending)
    ceiling.adopt()
    before = phases.ending
    boundary.adopt()
    assert boundary.adopt() is phases.ending and phases.ending is not before and phases.ending.verifier_ceiling
    lost, known, docker = phases.ending([RuntimeError(PHASE2)])
    assert lost is None and docker is None and known['kind'] == 'vm_boundary' and 'memory push' in known['detail']
    assert phases.ending([phases.PhaseNotFinished('Phase 1 ended at infra: PracticeInfrastructureError: fresh VM '
                                                  'boundary failed: exit 125')])[1]['kind'] == 'vm_boundary'
    assert phases.ending([PracticeInfrastructureError('project snapshot replay failed: mismatch')])[1]['kind'] == \
        'vm_boundary'
    # the rule adopted before still answers first
    assert phases.ending([phases.PhaseNotFinished(
        'Phase 1 ended at infra: Verifier Agent ended at emergency/infrastructure status safety_ceiling')])[1][
        'kind'] == 'verifier_wall_ceiling'
    # anything else is as before: nothing found, so the leg stops
    assert phases.ending([RuntimeError('Practice stopped without semantic completion: infra: KeyError: x')]) == (
        None, None, None)
    assert phases.ending([RuntimeError('canonical memory push failed somewhere outside the loop')]) == (
        None, None, None)
    assert phases.ending([ValueError(PHASE2)]) == (None, None, None)

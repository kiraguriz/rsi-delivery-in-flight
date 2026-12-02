"""The original refusing to resume a practice role whose budget is spent ends the original's part, not the leg.

rsi-ladder-max-sparql6 (v3-max-sparql, leg 6) stopped on 2026-11-16 at 10:22 CST in block 4's Phase 2. In practice
project 2 of the evolution cycle the Verifier Agent asked the Actor for more evidence a second time. The Actor had
already used its wall clock on the project (about 612 seconds of work and 410 seconds answering the first request,
against the task's 900 seconds). Before it continues a role, the original's evidence step
(explore.practice_evidence_recovery) checks the role's remaining budget and raises its own
PracticeInfrastructureError("Phase-2 resume refused: practice Actor remaining budget exhausted"); the practice loop
reports status infra, and rsi_original_v1_20261109.phases raises "Practice stopped without semantic completion:
infra: ...". The locked phase-ending rule ends the original's part only at an unknown request, a known interruption
or a Docker failure, so the leg stopped before block 4's live and on_finish groups ran. The first such stop; the
cells before ran at low and xhigh, where the Actor is faster.

What changes: the original's refusal to resume a practice role whose iterations or wall clock are spent (the Actor's
or the Verifier's, the two checks of that step) is a known interruption of the phase (kind role_budget), like the
Verifier's wall ceiling (original_verifier_ceiling_v1_20261113). The original's part ends there and the block goes on
with its other parts. The original is not changed, no budget is raised and nothing is retried. Any other ending is
handled as before.
"""
from rsi_ladder_v1_phase2_20261110 import phases

MARKS = ('Phase-2 resume refused: practice Actor remaining budget exhausted',
         'Phase-2 resume refused: practice Verifier remaining budget exhausted')
TYPES = ('PhaseNotFinished', 'PracticeInfrastructureError', 'RuntimeError')
CARRIED = ('incomplete_reply', 'haiku_unknown', 'verifier_ceiling', 'vm_boundary')   # rules wrapped before


def role_budget(exc):
    """The known interruption of a phase whose practice role could not be resumed for its spent budget, or None. A
    plain RuntimeError or a PhaseNotFinished counts only when it reports the loop's infra status with one of the marks."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        name, text = type(exc).__name__, str(exc)
        if name in TYPES and any(mark in text for mark in MARKS) and (
                name == 'PracticeInfrastructureError' or 'infra: ' in text):
            return dict(kind='role_budget', request_ids=[], detail=text[:300])
        exc = exc.__cause__ or exc.__context__
    return None


def adopt():
    """Wrap the phase-ending rule once (after the rules adopted before it)."""
    if getattr(phases.ending, 'role_budget', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            known = next((k for k in map(role_budget, excs) if k), None)
        return lost, known, docker
    ending.role_budget = True
    for mark in CARRIED:
        if getattr(locked, mark, False):
            setattr(ending, mark, True)
    phases.ending = ending
    return ending

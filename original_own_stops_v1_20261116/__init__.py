"""The original stopping its own practice by its own rules ends the original's part, not the leg (2026-11-16).

Why: after leg 6 stopped on the original's refusal to resume a spent Actor (original_role_budget_v1_20261116), the
user asked for two more blocks and for the cell not to break again ("再加两块吧，检查问题，别再坏了"). A read of the
original's practice code (rsiagent-return-v3/framework: core/loop.py, core/verifier.py, explore/practice_loop.py,
explore/phase1_wave.py, explore/practice_evidence_recovery.py, explore/unified_evolution.py) found more stops of the
same kind that the phase-ending rule does not count; each would stop the leg as block 4's did:

  ceiling           every practice role runs with agent_decided_stop, so a segment that passes its wall clock or its
                    iterations before the Agent's done ends at status safety_ceiling; unless the role had already
                    published its handoff, the loop raises "<ROLE> phase ended at emergency/infrastructure status
                    safety_ceiling" (a Curriculum wave: "... at infrastructure status safety_ceiling"). In block 4 the
                    Actor of practice project 1 ended its evidence run so (282 s, status safety_ceiling) and went on
                    only because its handoff was already published.
  cumulative_budget a bounded handoff whose role has used its iterations or wall clock: "<ROLE> handoff exhausted its
                    cumulative transport budget".
  setup_budget      the evidence step's second budget check, after setting up the next run: "Phase-2 resume refused:
                    Actor (Verifier) setup exhausted remaining budget", beside the first check that role_budget counts.
  verifier_absent   the evidence step's refusal when the Verifier ended at its ceiling instead of asking for evidence:
                    "Phase-2 resume refused: Verifier infrastructure absence is not an evidence request".
  stall             three segments in a row without a Program or Look action ("<ROLE> handoff made no executable
                    progress in 3 consecutive segments"; the same for a Curriculum wave and for the Verifier Agent).
  quarantined       a practice the original's boundary audit quarantines (status quarantined).

The original's configuration calls its numeric limits "emergency watchdogs, not semantic stopping criteria"
(config/roles/actor.yaml); at each of these the original ends its own run. They are its decisions about its own run.

What changes: each is a known interruption of the phase (kind original_stop, with which one); the original's part ends
there and the block goes on with its other parts, like verifier_ceiling and role_budget. The original is not changed,
no limit is raised, nothing is retried. Still stopping the leg, because it may be ours to fix: status infra for any
other reason (a model request, the VM, Docker, a transport, an integrity check) and any error outside these.
"""
import re

from rsi_ladder_v1_phase2_20261110 import phases

ROLE = r'\b(?:ACTOR|CURRICULUM|VERIFIER)'
WATCHDOGS = (
    ('ceiling', re.compile(ROLE + r' phase ended at emergency/infrastructure status safety_ceiling\b')),
    ('ceiling', re.compile(r'Curriculum wave phase ended at infrastructure status safety_ceiling\b')),
    ('cumulative_budget', re.compile(ROLE + r' handoff exhausted its cumulative transport budget')),
    ('setup_budget', re.compile(r'Phase-2 resume refused: (?:Actor|Verifier) setup exhausted remaining budget')),
    ('verifier_absent', re.compile(r'Phase-2 resume refused: Verifier infrastructure absence is not an evidence '
                                   r'request')),
    ('stall', re.compile(ROLE + r' handoff made no executable progress in \d+ consecutive segments')),
    ('stall', re.compile(r'Curriculum wave produced no Program or Look actions in \d+ consecutive segments')),
    ('stall', re.compile(r'Verifier Agent produced no Program or Look actions in \d+ consecutive segments')),
)
RAISED = ('PracticeInfrastructureError', 'AgenticVerifierNoProgressError')   # the original's own exception types
REPORTED = ('PhaseNotFinished', 'RuntimeError')                             # how its status reaches the phase
QUARANTINED = re.compile(r'(?:^Phase 1 ended at|^Practice stopped without semantic completion:) quarantined: ')
CARRIED = ('incomplete_reply', 'haiku_unknown', 'verifier_ceiling', 'vm_boundary', 'role_budget')   # wrapped before


def own_stop(exc):
    """The known interruption of a phase the original stopped by one of its own rules, or None. A watchdog counts when
    the original raised it or reports it as its infra status; a quarantine when the original reports that status."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        name, text = type(exc).__name__, str(exc)
        if name in RAISED or (name in REPORTED and 'infra: ' in text):
            which = next((kind for kind, mark in WATCHDOGS if mark.search(text)), None)
            if which:
                return dict(kind='original_stop', which=which, request_ids=[], detail=text[:300])
        if name in REPORTED and QUARANTINED.search(text):
            return dict(kind='original_stop', which='quarantined', request_ids=[], detail=text[:300])
        exc = exc.__cause__ or exc.__context__
    return None


def adopt():
    """Wrap the phase-ending rule once (after the rules adopted before it)."""
    if getattr(phases.ending, 'original_stop', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            known = next((k for k in map(own_stop, excs) if k), None)
        return lost, known, docker
    ending.original_stop = True
    for mark in CARRIED:
        if getattr(locked, mark, False):
            setattr(ending, mark, True)
    phases.ending = ending
    return ending

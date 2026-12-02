"""More stops the original makes by its own rules end the original's part, not the leg (2026-11-16, second read).

Why: leg 7 stopped in block 5's Phase 2 at "Practice stopped without semantic completion: infra: owned project root is
absent, empty, or unsafe". The practice Actor had unpacked Debian packages with dpkg-deb -x inside its project
(/home/user/evolution_project/work/runtime), which brings symlinks, and then published its handoff (status done, 16
turns, 939 s). The original's evidence step (explore/practice_evidence_recovery.py) checks the project's shape before
it captures it (explore/target_learning._require_owned_project_shape: a nonempty ordinary tree, no symlinks, no special
files) and raises PracticePublicationError there, without the retry its two other callers give.
original_own_stops_v1_20261116 did not list it. A second read of all 87 places where the original's practice code
raises PracticeInfrastructureError, PracticeBoundaryError or AgenticVerifierNoProgressError found these of the kind:

  unsafe_project  the shape check above: "owned project root is absent, empty, or unsafe".
  no_verdict      a practice Verifier that ended without PASS or FAIL where the original takes no other ending
                  ("Phase-1 Verifier Agent ended without PASS/FAIL: ...", "practice Agentic Verifier ended without
                  PASS/FAIL: ..."). verify_agentic returns that only after its Agent ended at an emergency status other
                  than infra; status infra raises AgenticVerifierInfrastructureError instead.
  status          an emergency status other than infra for a role, a Curriculum wave or the Verifier Agent, where v1 and
                  the rules before it do not count it: another status than safety_ceiling (the loop also has evolve),
                  and the Verifier Agent's safety_ceiling when it reaches the phase as a plain RuntimeError, which
                  original_verifier_ceiling_v1_20261113 does not count. Status infra is the loop's dead-VM detector and
                  still stops the leg.

What changes: each is a known interruption of the phase (kind original_stop, with which one), as in v1. The original is
not changed, no limit is raised, nothing is retried. Everything else is as before: status infra, the container and
transport steps (capture, push, pull, staging), integrity checks and any error outside these still stop the leg.
"""
import re

from rsi_ladder_v1_phase2_20261110 import phases

STATUS = re.compile(r'(?:\b(?:ACTOR|CURRICULUM|VERIFIER) phase|Curriculum wave phase|Verifier Agent) ended at '
                    r'(?:emergency/)?infrastructure status (?!infra\b)([a-z_]+)')
MARKS = (
    ('unsafe_project', re.compile(r'owned project root is absent, empty, or unsafe')),
    ('no_verdict', re.compile(r'(?:Phase-1 Verifier Agent|practice Agentic Verifier) ended without PASS/FAIL')),
)
RAISED = ('PracticeInfrastructureError', 'PracticePublicationError', 'AgenticVerifierNoProgressError')
REPORTED = ('PhaseNotFinished', 'RuntimeError')
CARRIED = ('incomplete_reply', 'haiku_unknown', 'verifier_ceiling', 'vm_boundary', 'role_budget', 'original_stop')


def own_stop(exc):
    """The known interruption of a phase the original stopped by one of these rules, or None. It counts when the
    original raised it or reports it as its infra status."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        name, text = type(exc).__name__, str(exc)
        if name in RAISED or (name in REPORTED and 'infra: ' in text):
            which = next((kind for kind, mark in MARKS if mark.search(text)), None)
            if which is None:
                status = STATUS.search(text)
                which = status and ('ceiling' if status.group(1) == 'safety_ceiling' else 'status_' + status.group(1))
            if which:
                return dict(kind='original_stop', which=which, request_ids=[], detail=text[:300])
        exc = exc.__cause__ or exc.__context__
    return None


def adopt():
    """Wrap the phase-ending rule once (after the rules adopted before it, v1 included)."""
    if getattr(phases.ending, 'original_stop_v2', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            known = next((k for k in map(own_stop, excs) if k), None)
        return lost, known, docker
    ending.original_stop_v2 = True
    for mark in CARRIED:
        if getattr(locked, mark, False):
            setattr(ending, mark, True)
    phases.ending = ending
    return ending

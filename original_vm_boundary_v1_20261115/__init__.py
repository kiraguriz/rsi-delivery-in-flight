"""The original's practice loop stopping at a failure of its container boundary ends the original's part, not the leg.

rsi-ladder-low-sched12 (v3-low-sched, leg 2) stopped on 2026-11-15 at 09:43 in block 8's Phase 2. In practice project 1
of the evolution cycle, the original's loop could not put its memory into the practice container: explore.commit.
push_memory writes it through chunked shell commands and returned False. The loop raises its own
PracticeInfrastructureError("canonical memory push failed"), which it describes as a transport, VM boundary or watchdog
failure. evolve_until_ready reports that as status infra, and rsi_original_v1_20261109.phases raises a plain
RuntimeError ("Practice stopped without semantic completion: infra: canonical memory push failed"). The locked
phase-ending rule (rsi_ladder_v1_phase2_20261110.phases) ends the original's part only at an unknown request, a known
interruption or a Docker failure. This failure is a failed container operation that reached the rule as a returned
False, not as a Docker error. So the rule did not count it, and the leg stopped before block 8's other parts ran.
Memory on the machine was normal at the time. It was the first such stop in 22 blocks with the original.

What changes: the original's own container-boundary failures are a known interruption of the phase (kind
vm_boundary), as the lock means by "also when the original's practice loop reports it as an infrastructure stop". The
original's part ends there and the block goes on with its other parts. They are the four that explore.practice_loop
raises as PracticeInfrastructureError for a container step: the memory push, the fresh VM, the snapshot replay and
the candidate's integrity check. The original is not changed and nothing is retried. Any other ending, including an
infra status for any other reason, is handled as before.
"""
from rsi_ladder_v1_phase2_20261110 import phases

MARKS = ('canonical memory push failed', 'fresh VM boundary failed', 'project snapshot replay failed',
         'candidate snapshot integrity verification failed')
TYPES = ('PhaseNotFinished', 'PracticeInfrastructureError', 'RuntimeError')
CARRIED = ('incomplete_reply', 'haiku_unknown', 'verifier_ceiling')     # marks of the rules wrapped before


def vm_boundary(exc):
    """The known interruption of a phase whose practice loop stopped at its container boundary, or None. A plain
    RuntimeError or a PhaseNotFinished counts only when it reports the loop's infra status with one of the marks."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        name, text = type(exc).__name__, str(exc)
        if name in TYPES and any(mark in text for mark in MARKS) and (
                name == 'PracticeInfrastructureError' or 'infra: ' in text):
            return dict(kind='vm_boundary', request_ids=[], detail=text[:300])
        exc = exc.__cause__ or exc.__context__
    return None


def adopt():
    """Wrap the phase-ending rule once (after the rules adopted before it)."""
    if getattr(phases.ending, 'vm_boundary', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            known = next((k for k in map(vm_boundary, excs) if k), None)
        return lost, known, docker
    ending.vm_boundary = True
    for mark in CARRIED:
        if getattr(locked, mark, False):
            setattr(ending, mark, True)
    phases.ending = ending
    return ending

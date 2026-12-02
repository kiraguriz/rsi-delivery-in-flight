"""The original's Verifier Agent reaching its wall ceiling inside a phase ends the original's part, not the leg.

rsi-ladder-low-sched11 (v3-low-sched, leg 1) stopped on 2026-11-13 at 18:24 in block 1's Phase 1: the Verifier Agent of
practice project 9 inspected for 16 turns and reached its wall ceiling (900 s, the Verifier profile validated on
2026-11-02, opus_transfer_hybrid_20261102/verifier.yaml) without a verdict. The original's own loop reports that as an
infrastructure stop (PracticeInfrastructureError: "Verifier Agent ended at emergency/infrastructure status
safety_ceiling"), and Phase 1 returned not ready. The locked phase-ending rule (rsi_ladder_v1_phase2_20261110.phases)
ends the original's part only at an unknown request, a known interruption or a Docker failure, so the leg stopped and
the block's other parts never ran. It was the first time in fourteen blocks with the original.

What changes: such an ending is a known interruption of the phase (kind verifier_wall_ceiling), as the lock means by
"also when the original's practice loop reports it as an infrastructure stop": the original's part ends there and the
block goes on with its other parts. The original is not changed: its Verifier keeps its ceiling, the phase still stops
where the original stops it, and nothing is retried. Any other ending is handled as before.
"""
from rsi_ladder_v1_phase2_20261110 import phases

MARK = 'Verifier Agent ended at emergency/infrastructure status safety_ceiling'
TYPES = ('PhaseNotFinished', 'PracticeInfrastructureError')
CARRIED = ('incomplete_reply', 'haiku_unknown')        # marks of the rules wrapped before, kept visible


def verifier_ceiling(exc):
    """The known interruption of a phase whose Verifier Agent reached its wall ceiling, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if type(exc).__name__ in TYPES and MARK in str(exc):
            return dict(kind='verifier_wall_ceiling', request_ids=[])
        exc = exc.__cause__ or exc.__context__
    return None


def adopt():
    """Wrap the phase-ending rule once."""
    if getattr(phases.ending, 'verifier_ceiling', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            known = next((k for k in map(verifier_ceiling, excs) if k), None)
        return lost, known, docker
    ending.verifier_ceiling = True
    for mark in CARRIED:
        if getattr(locked, mark, False):
            setattr(ending, mark, True)
    phases.ending = ending
    return ending

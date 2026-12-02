"""An unknown Haiku request inside one of the original's phases ends the original's part there, as the lock says,
instead of stopping the leg.

What happened (rsi-ladder-xhigh-sched3, block 3, 2026-11-13 03:52): eleven minutes into Phase 1 a count_tokens request
of the original's Verifier got HTTP 503 from the Claude API and was booked unknown (reservation $0). The lock's rule:
an unknown request, a known interruption or a Docker failure inside a phase ends the block's original part there. The
phase-ending rule (rsi_ladder_v1_phase2_20261110.phases.ending) recognised only unknown Luna requests, so the leg
stopped with block 3's last part not run.

This lets the rule see a ClaudeError with outcome 'unknown' as an unknown request. Nothing is resent; the request stays
unknown and booked at its reservation (research bottom line: Haiku requests are never resent).
"""
from claude_platform_v1.client import ClaudeError
from rsi_ladder_v1_phase2_20261110 import phases


def lost_haiku(exc):
    """The request id of an unknown Haiku request behind an exception, through any wrapping, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, ClaudeError) and exc.outcome == 'unknown' and exc.request_id:
            return exc.request_id
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def adopt():
    """Wraps the phase-ending rule once."""
    if getattr(phases.ending, 'haiku_unknown', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            lost = next((r for r in map(lost_haiku, excs) if r), None)
        return lost, known, docker
    ending.haiku_unknown = True
    phases.ending = ending
    return ending

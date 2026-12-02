"""The unknown Haiku request that ended one of the original's phases is settled with that phase, as an unknown Luna
request already is, instead of stopping the leg (2026-11-16).

What happened (rsi-ladder-max-sparql5, v3-max-sparql leg 5, block 3, 2026-11-16 02:51-03:06 CST): in the original's
Phase 2 a request of its Curriculum Agent to Haiku got HTTP 200, the start of the stream (message_start, the start of a
thinking block, a ping) and then nothing for fifteen minutes; it was booked unknown at its reservation ($1.16384). The
phase-ending rule of haiku_unknown_ending_v1_20261113 counted it, as the lock says: the original's part ended there
(phase2_INTERRUPTED.json, phase_interrupted). Then the phase's settle step (opus_hard_screen_v7_20261104.campaign.
settle_position) checked the run's unsettled requests: it lets an unknown Luna request pass when the position that sent
it is the one ending with it, but holds every unknown Haiku request, so it raised "Unknown or missing usage retained;
no replay" and the leg stopped. haiku_unknown_ending_v1_20261113 changed the ending rule only; its first real use
(the xhigh trial's 503 was before it) met this step.

What changes: the settle step also lets pass the one unknown Haiku request the ending rule named for this phase (lost).
Any other unknown Haiku request, any other unsettled state, still stops the leg as before. Nothing is resent; the
request stays unknown, booked at its reservation (research bottom line). The LIFECYCLE event is the same, with the
request it let pass.
"""
import time

import opus_hard_screen_v7_20261104.campaign as campaign

ORIGINAL = campaign.settle_position


def passes(r, row, lost):
    """The locked exemption (an unknown Luna request of another position, or the lost one), and the lost Haiku request."""
    luna = (r['provider'] == 'luna' and r['state'] == 'unknown' and r['position'] is not None
            and (r['position'] != row['id'] or r['id'] == lost))
    haiku = r['provider'] == 'haiku' and r['state'] == 'unknown' and lost is not None and r['id'] == lost
    return luna or haiku


def settle_position(runtime, row, *, lost=None, budget=120):
    backend = getattr(runtime, 'position_backends', {}).get(row['id'])
    if backend is not None and not backend.drain(budget=max(0, min(budget, runtime.deadline-time.time()))):
        raise RuntimeError('Position requests did not settle; no grading')
    rows = campaign.unresolved_with_positions(runtime)
    held = [r for r in rows if r['state'] != 'pending' and not passes(r, row, lost)]
    settled_haiku = [r['id'] for r in rows if r['provider'] == 'haiku' and passes(r, row, lost)]
    campaign.event(runtime.root/'LIFECYCLE.jsonl', 'position_return_check', position=row['id'], lost=lost,
                   unresolved=rows, sibling_pending_allowed=not held, haiku_settled_with_phase=settled_haiku)
    if held:
        raise RuntimeError('Unknown or missing usage retained; no replay')


def adopt():
    """rsi_ladder_v1_20261109.runner.context imports settle_position from the campaign module when a leg starts."""
    campaign.settle_position = settle_position
    return settle_position


def adopted():
    return campaign.settle_position is settle_position

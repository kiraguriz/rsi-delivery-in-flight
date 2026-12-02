"""An unknown Haiku request ends only the attempt that sent it, as an unknown Luna request already does (set
2026-11-19, before the formal round's first request, after the external review of Gemini 4 Neon).

Before this, in our groups an unknown Haiku request of the Checker (no answer, a 504, a stream that went silent, or a
500/502/503/529 whose resends were used up) was not seen as an unknown request: rsi_ladder_v1_20261109.campaign.
unscored re-raised it, the block stopped where it was and the leg ended (haiku_unknown_ending_v1_20261113 and
haiku_unknown_settle_v1_20261116 did this only for the original's phases, which the B line does not run). One such
request in the round group or the sequential group cost the rest of the block, the main pair included.

What changes, in this process only:
  campaign.unscored   an unknown Haiku request behind the exception ends that attempt as interrupted_unknown, with
                      its own INTERRUPTED_UNKNOWN.json naming the provider; the group is then not clean, so its pairs
                      drop out (as for Luna), and the block goes on;
  settle_position     the unknown Haiku request of another attempt is let pass, like an unknown Luna request of
                      another attempt; the attempt that sent it ends with it. Every other unsettled state still stops.

Nothing is resent; the request stays unknown and booked at its reservation, and it keeps its slot until Claude releases
it between legs, as for Luna (research bottom line). The cap of UNKNOWN_POSITIONS_MAX counts both providers.
"""
import time

from haiku_unknown_ending_v1_20261113 import lost_haiku
import opus_hard_screen_v7_20261104.campaign as settling
from rsi_ladder_v1_20261109 import campaign, protocol as p
from rsiagent_return_v3.records import claim, event, utc

LOCKED_UNSCORED = campaign.unscored


def unscored(ctx, row, exc):
    """The locked ending, except that an unknown Haiku request ends this attempt instead of the leg."""
    lost = None if campaign.lost_request(exc) is not None else lost_haiku(exc)
    if lost is None:
        return LOCKED_UNSCORED(ctx, row, exc)
    root = ctx.position(row)
    with ctx.tally:
        ctx.unknown.append(row['id'])
        if len(ctx.unknown) > p.UNKNOWN_POSITIONS_MAX:
            raise RuntimeError('Too many positions ended with an unknown request; the run stops') from exc
    claim(root / 'INTERRUPTED_UNKNOWN.json', dict(
        utc=utc(), position=row['id'], request_id=lost, provider='haiku', scored=False, replay_prohibited=True,
        counts_as='unscored (result unknown)',
        reason='A Haiku request of this attempt ended without a result (unknown, risk retained)'))
    event(ctx.schedule, 'position_unknown', position=row['id'], request_id=lost, provider='haiku', epoch=time.time())
    ctx.settle(row, lost=lost)
    return 'interrupted_unknown'


def passes(r, row, lost):
    """An unknown request of either provider that belongs to another attempt, or the one this attempt ends with."""
    return (r['provider'] in ('luna', 'haiku') and r['state'] == 'unknown' and r['position'] is not None
            and (r['position'] != row['id'] or r['id'] == lost))


def settle_position(runtime, row, *, lost=None, budget=120):
    backend = getattr(runtime, 'position_backends', {}).get(row['id'])
    if backend is not None and not backend.drain(budget=max(0, min(budget, runtime.deadline - time.time()))):
        raise RuntimeError('Position requests did not settle; no grading')
    rows = settling.unresolved_with_positions(runtime)
    held = [r for r in rows if r['state'] != 'pending' and not passes(r, row, lost)]
    settling.event(runtime.root / 'LIFECYCLE.jsonl', 'position_return_check', position=row['id'], lost=lost,
                   unresolved=rows, sibling_pending_allowed=not held,
                   haiku_unknown_passed=[r['id'] for r in rows if r['provider'] == 'haiku' and passes(r, row, lost)])
    if held:
        raise RuntimeError('Unknown or missing usage retained; no replay')


def adopt():
    """Before a leg's context is built (rsi_ladder_v1_20261109.runner.context imports settle_position then)."""
    campaign.unscored = unscored
    settling.settle_position = settle_position


def adopted():
    return campaign.unscored is unscored and settling.settle_position is settle_position

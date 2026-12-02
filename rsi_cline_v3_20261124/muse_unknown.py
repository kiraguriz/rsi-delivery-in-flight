"""A Muse unknown ends only its sending attempt; the held reservation remains booked."""
import time

from haiku_unknown_ending_v1_20261113 import lost_haiku
import opus_hard_screen_v7_20261104.campaign as settling
from rsi_ladder_v1_20261109 import campaign, protocol as p
from rsiagent_return_v3.records import claim, event, utc

LOCKED_UNSCORED = campaign.unscored


def unscored(ctx, row, exc):
    """The locked ending, except that an unknown Muse request ends this attempt instead of the leg."""
    lost = None if campaign.lost_request(exc) is not None else lost_haiku(exc)
    if lost is None:
        return LOCKED_UNSCORED(ctx, row, exc)
    root = ctx.position(row)
    with ctx.tally:
        ctx.unknown.append(row['id'])
        if len(ctx.unknown) > p.UNKNOWN_POSITIONS_MAX:
            raise RuntimeError('Too many positions ended with an unknown request; the run stops') from exc
    claim(root / 'INTERRUPTED_UNKNOWN.json', dict(
        utc=utc(), position=row['id'], request_id=lost, provider='muse', scored=False, replay_prohibited=True,
        counts_as='unscored (result unknown)',
        reason='A Muse request of this attempt ended without a result (unknown, risk retained)'))
    event(ctx.schedule, 'position_unknown', position=row['id'], request_id=lost, provider='muse', epoch=time.time())
    ctx.settle(row, lost=lost)
    return 'interrupted_unknown'


def passes(r, row, lost):
    """An unknown request of either provider that belongs to another attempt, or the one this attempt ends with."""
    return (r['provider'] in ('luna', 'muse') and r['state'] == 'unknown' and r['position'] is not None
            and (r['position'] != row['id'] or r['id'] == lost))


def settle_position(runtime, row, *, lost=None, budget=120):
    backend = getattr(runtime, 'position_backends', {}).get(row['id'])
    if backend is not None and not backend.drain(budget=max(0, min(budget, runtime.deadline - time.time()))):
        raise RuntimeError('Position requests did not settle; no grading')
    rows = settling.unresolved_with_positions(runtime)
    held = [r for r in rows if r['state'] != 'pending' and not passes(r, row, lost)]
    settling.event(runtime.root / 'LIFECYCLE.jsonl', 'position_return_check', position=row['id'], lost=lost,
                   unresolved=rows, sibling_pending_allowed=not held,
                   muse_unknown_passed=[r['id'] for r in rows if r['provider'] == 'muse' and passes(r, row, lost)])
    if held:
        raise RuntimeError('Unknown or missing usage retained; no replay')


def adopt():
    """Before a leg's context is built (rsi_ladder_v1_20261109.runner.context imports settle_position then)."""
    campaign.unscored = unscored
    settling.settle_position = settle_position


def adopted():
    return campaign.unscored is unscored and settling.settle_position is settle_position

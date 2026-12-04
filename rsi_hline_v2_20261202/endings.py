"""Keep ambiguous Muse calls attributed to their owner, alongside the original Haiku endings."""
import time

from rsi_bline_v2_20261118 import haiku_unknown
from rsi_ladder_v1_20261109 import campaign
from rsiagent_return_v3.records import claim, event, utc
from .muse_actor import ending

original_known = campaign.known_ending
original_passes = haiku_unknown.passes
REASONS = dict(input_limit_before_generation='Muse input exceeds its hard cap; generation was not sent.',
               incomplete_reply='Muse ended with an incomplete reply; no replay.',
               refusal='Muse refused the request; no action was executed.',
               tool_protocol='Muse returned a tool call outside the offered schema; never executed or resent.')


def known(exc):
    err = ending(exc)
    if err and err.outcome in REASONS:
        return dict(kind='muse_' + err.outcome, provider='muse', request_ids=[err.request_id] if err.request_id else [])
    return original_known(exc)


def unscored(ctx, row, exc):
    err = ending(exc)
    from haiku_unknown_ending_v1_20261113 import lost_haiku
    from . import delivery
    from rsiagent_return_v3.records import sha
    if err is None:
        rid, provider = lost_haiku(exc), 'haiku'
        if not rid:
            return haiku_unknown.unscored(ctx, row, exc)
    else:
        if err.outcome != 'unknown' or not err.request_id:
            raise exc
        rid, provider = err.request_id, 'muse'
    root = ctx.position(row)
    claim(root / 'INTERRUPTED_UNKNOWN.json', dict(utc=utc(), position=row['id'], request_id=rid, provider=provider,
          scored=False, replay_prohibited=True, counts_as='unscored (result unknown)'))
    event(ctx.schedule, 'position_unknown', provider=provider, position=row['id'], request_id=rid, epoch=time.time())
    ctx.settle(row, lost=rid)
    group = row['group']
    facts = delivery.audit(root, row, ctx.attempts.boards[group], ctx.attempts.modes[group])
    claim(ctx.runtime.root / 'position_locks' / row['id'] / 'PUBLIC_LOCK.json', dict(
          utc=utc(), scores_read=False, position=row['id'], group=group, mode=row['mode'], k=row['k'],
          public_lock_sha256=sha(root / 'PUBLIC_LOCK.json'), delivery_sha256=sha(root / 'DELIVERY.jsonl'), **facts))
    with ctx.tally:
        ctx.unknown.append(row['id'])
        if len(ctx.unknown) > campaign.p.UNKNOWN_POSITIONS_MAX:
            raise RuntimeError('Too many positions ended with an unknown request') from exc
    return 'interrupted_unknown'


def passes(request, row, lost):
    if request['provider'] == 'muse':
        return (request['state'] == 'unknown' and request['position'] is not None
                and (request['position'] != row['id'] or request['id'] == lost))
    return original_passes(request, row, lost)


def adopt():
    campaign.KNOWN = dict(campaign.KNOWN, **{'muse_' + k: v for k, v in REASONS.items()})
    campaign.known_ending, campaign.unscored = known, unscored
    haiku_unknown.passes = passes

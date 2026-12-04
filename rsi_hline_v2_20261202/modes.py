"""Install split delivery in the shared scheduler, delivery hook and sender."""
import re
import time
from rsiagent_return_v3.records import claim, event, utc

from rsi_bline_v1_20261114 import modes as previous
from rsi_ladder_v1_20261109 import campaign, protocol as pilot
from rsi_ours_v1_20261109 import protocol as ours
from . import delivery, plan, scheduler, writer
from rsi_ours_v1_20261109 import attempts, groups, notes


def free(position):
    """Whether a position is an attempt of the split arm without the stop tool."""
    match = ours.ATTEMPT.fullmatch(str(position))
    return bool(match and match['mode'] in plan.MODE)


def run_block(ctx, block, parts=None):
    from . import protocol as c
    order = c.order(block)
    if parts is not None and not set(order) <= set(parts):
        raise ValueError('Caller omitted a group in the frozen order')
    root = ctx.runtime.root / 'blocks' / f'b{block:02d}'
    claim(root / 'START.json', dict(utc=utc(), epoch=time.time(), block=block, seed=pilot.block_seed(block),
                                    order=order, task=ctx.spec['task']))
    event(ctx.schedule, 'block_start', block=block, order=list(order), epoch=time.time())
    record = dict(block=block, order=list(order), parts={})
    for part in order:
        ctx.runtime.guard()
        started = time.time()
        combined = getattr(ctx.runtime, 'combined', None)
        if combined:
            from . import images
            images.host_room(ctx.runtime.root)
            images.disk()
            combined.begin_group(f'b{block:02d}-{plan.SHORT[part]}')
        result = previous.ours_part(ctx, block, part)
        if combined:
            from .releases import after_group
            after_group(combined.paths['muse'], combined.run_id, result['group'], ctx.runtime.root)
        record['parts'][part] = dict(result, part_seconds=time.time() - started)
    record.update(utc=utc(), scores_read=False)
    claim(root / 'BLOCK.json', record)
    event(ctx.schedule, 'block_end', block=block, epoch=time.time())
    return record


def adopt():
    previous.adopt()
    ours.MODES[plan.SPLIT] = ours.Mode(plan.SPLIT, 'sx', 'on_end', 'on_source', False)
    ours.MODES[plan.HOLD] = ours.Mode(plan.HOLD, 'sh', 'on_end', 'on_source', False)
    attempts.Delivery = delivery.Delivery
    groups.Group, groups.Board = delivery.Group, delivery.Board
    groups.run_group = scheduler.run_group
    campaign.delivery = delivery
    notes.write_note = writer.write_note
    names = '|'.join(plan.SHORT.values())
    ours.ATTEMPT = re.compile(rf'^b(?P<block>\d+)-(?P<mode>{names})-a(?P<k>\d+)(?:-r(?P<retry>\d+))?$')
    ours.WRITER = re.compile(rf'^writer-b\d+-(?:{names})(?:-r\d+)?$')
    campaign.run_block = run_block

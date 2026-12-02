"""Install split delivery in the shared scheduler, delivery hook and sender."""
import re
import time
from rsiagent_return_v3.records import claim, event, utc

from opus_hard_screen_v7_20261104.cpa_refusal import STOP_TOOL, actor_turn
from rsi_bline_v1_20261114 import modes as previous
from rsi_ladder_v1_20261109 import campaign, protocol as pilot
from rsi_ours_v1_20261109 import protocol as ours, sending
from . import delivery, plan, writer
from rsi_ours_v1_20261109 import attempts, groups, notes


class Luna(sending.Luna):
    def fit(self, kwargs, route):
        # Apply identical observation trimming at the hard input boundary. The base method
        # can change only items. The extra tool used for sizing never reaches the sender.
        if actor_turn(route, kwargs.get('tools')) and ours.own(route.get('position')):
            sized = dict(kwargs, tools=[*kwargs['tools'], STOP_TOOL])
            super().fit(sized, route)
            kwargs['items'] = sized['items']
        else:
            super().fit(kwargs, route)


def run_block(ctx, block, parts=plan.PARTS):
    from . import protocol as c
    order = c.order(block)
    if not set(order) <= set(parts):
        raise ValueError('Caller omitted a group in the frozen order')
    root = ctx.runtime.root / 'blocks' / f'b{block:02d}'
    claim(root / 'START.json', dict(utc=utc(), epoch=time.time(), block=block, seed=pilot.block_seed(block),
                                    order=order, task=ctx.spec['task']))
    event(ctx.schedule, 'block_start', block=block, order=list(order), epoch=time.time())
    record = dict(block=block, order=list(order), parts={})
    for part in order:
        ctx.runtime.guard()
        started = time.time()
        result = previous.ours_part(ctx, block, part)
        record['parts'][part] = dict(result, part_seconds=time.time() - started)
    record.update(utc=utc(), scores_read=False)
    claim(root / 'BLOCK.json', record)
    event(ctx.schedule, 'block_end', block=block, epoch=time.time())
    return record


def adopt():
    previous.adopt()
    ours.MODES[plan.SPLIT] = ours.Mode(plan.SPLIT, 'sp', 'on_end', 'on_source', False)
    attempts.Delivery = delivery.original.Delivery
    groups.Group, groups.Board = delivery.Group, delivery.Board
    campaign.delivery = delivery
    notes.write_note = writer.write_note
    names = '|'.join(plan.SHORT.values())
    ours.ATTEMPT = re.compile(rf'^b(?P<block>\d+)-(?P<mode>{names})-a(?P<k>\d+)(?:-r(?P<retry>\d+))?$')
    ours.WRITER = re.compile(rf'^writer-b\d+-(?:{names})(?:-r\d+)?$')
    campaign.run_block = run_block
    sending.Luna = Luna

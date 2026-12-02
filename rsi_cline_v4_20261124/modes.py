"""Install the two C-line arms in the shared scheduler, delivery hook and sender."""
from dataclasses import replace
import re
import sys
import time
from rsiagent_return_v3.records import claim, event, utc

from opus_hard_screen_v7_20261104.cpa_refusal import STOP_TOOL, ROUTE, actor_turn
from rsi_bline_v1_20261114 import delivery, modes as previous
from rsi_ladder_v1_20261109 import campaign, protocol as pilot
from rsi_original_v1_20261109 import protocol as original_protocol
from rsi_ours_v1_20261109 import attempts, protocol as ours, sending
from . import plan


def free(position):
    """Whether a position is an attempt of one of the two arms without the stop tool."""
    match = ours.ATTEMPT.fullmatch(str(position))
    return bool(match and match['mode'] in ('nx', 'fx'))


class Luna(sending.Luna):
    def recovery_note(self, route):
        # The note for a reply without a tool call names the tools there are. Our note names `stop`; an attempt
        # without the stop tool gets the original's wording, which is the same sentence without that clause.
        if free(route.get('position')):
            return original_protocol.EXAM_RECOVERY_NOTE
        return super().recovery_note(route)

    def generate(self, **kwargs):
        route = ROUTE.get() or {}
        if free(route.get('position')) and actor_turn(route, kwargs.get('tools')):
            # This implementation never adds stop or consumes ActorStop. The instance still
            # supplies our body(), recovery_note(), and the leg's wrapped refusing().
            return sending.original.Luna.generate(self, **kwargs)
        return super().generate(**kwargs)

    def fit(self, kwargs, route):
        # Apply identical observation trimming at the hard input boundary. The base method
        # can change only items. The extra tool used for sizing never reaches the sender.
        if actor_turn(route, kwargs.get('tools')) and ours.own(route.get('position')):
            sized = dict(kwargs, tools=[*kwargs['tools'], STOP_TOOL])
            super().fit(sized, route)
            kwargs['items'] = sized['items']
        else:
            super().fit(kwargs, route)


class Delivery(delivery.ModeDelivery):
    def __init__(self, row, root, board, started, *, early):
        if row['mode'] == plan.NEW_FREE:
            board = delivery.LateView(board, started)
        super().__init__(row, root, board, started, early=early)


def audit(root, row, board, mode):
    if mode.name == plan.NEW_FREE:
        row = dict(row, mode=plan.NEW)
    return delivery.audit(root, row, board, mode)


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
    for free, base in ((plan.NEW_FREE, plan.NEW), (plan.FINISH_FREE, plan.FINISH)):
        ours.MODES[free] = replace(ours.MODES[base], name=free, short=plan.SHORT[free])
    names = '|'.join((*plan.SHORT.values(), 'rd', 'lv'))
    ours.ATTEMPT = re.compile(rf'^b(?P<block>\d+)-(?P<mode>{names})-a(?P<k>\d+)(?:-r(?P<retry>\d+))?$')
    ours.WRITER = re.compile(rf'^writer-b\d+-(?:{names})(?:-r\d+)?$')
    attempts.Delivery = Delivery
    campaign.delivery, campaign.run_block = sys.modules[__name__], run_block
    sending.Luna = Luna

"""The B line's groups, installed into rsi_ours_v1_20261109 and rsi_ladder_v1_20261109 in a B-line process only.

adopt() changes, in this process:
  rsi_ours_v1.protocol.MODES      gains new_only (short name nw): a free slot refilled at once, the writer started at
                                  the first source, nothing passed on before the note; its delivery is new-only
  rsi_ours_v1.protocol.ATTEMPT    and WRITER: the patterns that say a request is one of our attempts (the only Actor
                                  turns with the stop tool) or the writer's know nw too. Without this an nw attempt
                                  would run without the stop tool and its writer at the Actor's effort
  rsi_ours_v1.attempts.Delivery   delivery.ModeDelivery (new_only sees the note only if it started after it)
  rsi_ladder_v1.campaign.delivery this package's delivery module (its audit knows new_only)
  rsi_ladder_v1.campaign.ours_part and run_block: a block is the three groups in an order drawn from the block's seed,
                                  and a group is not followed by exams
Files on disk are not touched; the running v3 cell is another process.
"""
import random
import re
import time

from rsiagent_return_v3.records import claim, event, utc
from rsi_ours_v1_20261109 import attempts as ours_attempts, groups, protocol as ours
from rsi_ours_v1_20261109.protocol import Mode
from . import delivery

NEW_ONLY = Mode('new_only', 'nw', 'on_end', 'on_source', False)
PARTS = ('round', 'on_finish', 'new_only')
ATTEMPT = re.compile(r'^b(?P<block>\d+)-(?P<mode>rd|of|lv|nw)-a(?P<k>\d+)(?:-r(?P<retry>\d+))?$')
WRITER = re.compile(r'^writer-b\d+-(?:rd|of|lv|nw)(?:-r\d+)?$')


def order(block, seed):
    """The three groups of a block in the order they run, drawn from the block's seed."""
    parts = list(PARTS)
    random.Random(f'{seed}/order/{block}').shuffle(parts)
    return tuple(parts)


def ours_part(ctx, block, name):
    """rsi_ladder_v1.campaign.ours_part without the exams: the group, its attempts locked and graded, its note."""
    from rsi_ladder_v1_20261109 import protocol as p
    mode = ours.MODES[name]
    rows = ours.rows(block, name, ctx.spec['task'], p.block_seed(block))
    mine = {}
    from rsi_ladder_v1_20261109 import campaign

    def launch(row):
        mine[row['id']] = ctx.pool.submit(campaign.attempt, ctx, row)
        return mine[row['id']]
    record = groups.run_group(ctx.runtime, mode, rows, ctx.attempts, launch=launch, write=ctx.write,
                              admit=ctx.admit, stagger=ctx.stagger, tick=ctx.tick)
    states = {rid: future.result() for rid, future in mine.items()}      # every attempt locked and graded
    note = ctx.attempts.boards[rows[0]['group']].get()
    return dict(group=rows[0]['group'], seconds=record['seconds'], practice_seconds=record['practice_seconds'],
                source=record['source'], note=None if note is None else note['sha256'], attempts=states)


def run_block(ctx, block, parts=PARTS):
    """One block: its groups in the block's order; no 'none' part, no original, no exams."""
    from rsi_ladder_v1_20261109 import protocol as p
    seed = p.block_seed(block)
    order_ = tuple(x for x in order(block, seed) if x in parts)
    root = ctx.runtime.root / 'blocks' / f'b{block:02d}'
    claim(root / 'START.json', dict(utc=utc(), epoch=time.time(), block=block, seed=seed, order=order_,
                                    task=ctx.spec['task']))
    event(ctx.schedule, 'block_start', block=block, order=list(order_), epoch=time.time())
    record = dict(block=block, order=list(order_), parts={})
    for part in order_:
        ctx.runtime.guard()
        started = time.time()
        record['parts'][part] = ours_part(ctx, block, part)
        record['parts'][part]['part_seconds'] = time.time() - started
    record.update(utc=utc(), scores_read=False)
    claim(root / 'BLOCK.json', record)
    event(ctx.schedule, 'block_end', block=block, epoch=time.time())
    return record


def adopt():
    """Install the B line's groups in this process (once)."""
    from rsi_ladder_v1_20261109 import campaign
    if getattr(campaign, 'bline', False):
        return
    ours.MODES['new_only'] = NEW_ONLY                     # in place: every module holding the dict sees it
    ours.ATTEMPT, ours.WRITER = ATTEMPT, WRITER
    ours_attempts.Delivery = delivery.ModeDelivery
    campaign.delivery = delivery
    campaign.ours_part, campaign.run_block = ours_part, run_block
    campaign.bline = True

"""Install the formal arms and their practice-only block in this process."""
import re
import sys
import time
from pathlib import Path

from rsi_bline_v1_20261114 import delivery, modes as previous
from rsi_ladder_v1_20261109 import campaign, protocol as pilot
from rsi_ours_v1_20261109 import groups, protocol as ours
from rsiagent_return_v3.records import claim, event, utc
from . import plan

SEQUENTIAL = ours.Mode(plan.SERIAL, plan.SHORT[plan.SERIAL], 'on_end', 'on_source', False)
original_group = groups.run_group


def run_group(runtime, mode, rows, attempts, *, launch, **kwargs):
    if mode.name != plan.SERIAL:
        return original_group(runtime, mode, rows, attempts, launch=launch, **kwargs)

    mine = {}
    everything = kwargs.get('others')
    if everything is None:
        everything = mine

    def launch_and_wait(row):
        # The shared scheduler registers the start before launch(). Hold it here until the
        # Actor end callback has chosen its source and, when applicable, the writer has finished.
        group = attempts.groups[row['group']]
        future = launch(row)
        mine[row['id']] = everything[row['id']] = future
        group.wait_until(lambda: row['id'] in group.ended, mine, everything)
        if group.writer_thread is not None:
            group.wait_until(lambda: group.writer_outcome is not None, mine, everything)
            group.writer_thread.join()
            if group.writer_error is not None:
                raise group.writer_error
        return future

    return original_group(runtime, mode, rows, attempts, launch=launch_and_wait, **kwargs)


def audit(root, row, board, mode):
    facts = delivery.audit(root, row, board, mode)
    if mode.name == plan.SERIAL:
        # The ordinary on_finish hook is used without a visibility filter. A mid-flight
        # injection would pass its audit, but violates the sequential schedule.
        root = Path(root)
        started = pilot.read(root / 'START.json')['epoch']
        note = board.get()
        due = note is not None and note['ready_epoch'] <= started
        requests = delivery.lines(root / 'DELIVERY.jsonl')
        injected = [r['ordinal'] for r in requests if r['first_injection']]
        if injected != ([1] if due else []):
            raise RuntimeError('sequential: note visibility disagrees with attempt start')
    return facts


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
    ours.MODES[plan.SERIAL] = SEQUENTIAL
    ours.ATTEMPT = re.compile(r'^b(?P<block>\d+)-(?P<mode>rd|of|lv|nw|sq)-a(?P<k>\d+)(?:-r(?P<retry>\d+))?$')
    ours.WRITER = re.compile(r'^writer-b\d+-(?:rd|of|lv|nw|sq)(?:-r\d+)?$')
    groups.run_group = run_group
    # campaign expects a module with audit(); previous.adopt already installed ModeDelivery.
    campaign.delivery = sys.modules[__name__]
    campaign.run_block = run_block

"""One group, in one of the three modes: when attempts start and when the note is written (protocol.Mode).

The group object is opus-live-round1's (campaign.Group: slots, Actor ends, the source, the writer). The scheduling
around it is generalised from that run's two arms:

  refill 'on_end'    start the next attempt whenever fewer than GROUP_SLOTS are running
  refill 'round'     start ROUND attempts, wait until all of them have ended, then the next ROUND
  write 'on_source'  the writer starts at the first attempt whose Actor ends done, in the background
  write 'round_end'  after a round, if the group has no source yet, the writer runs on the round's first attempt that
                     ended done; the next round starts when it has finished

Unlike opus-live-round1, a round-mode group also writes after its last round: the note is what the group's exams
carry, not only what later attempts receive. In every mode a group has one source and at most one note.

The caller supplies launch(row) -> Future (it runs attempts.Attempts on the row, then whatever follows an attempt:
settling, locking, grading) and admit() (whether the machine can take another start now).
"""
import dataclasses
import time

from opus_live_round_v1_20261109.campaign import Group as LiveGroup
from rsiagent_return_v3.records import claim, event, utc
from . import protocol as p
from .board import Board


class Group(LiveGroup):
    """opus-live-round1's group; its arm letter is what makes the writer start at the first source ('L') or not."""
    def __init__(self, runtime, mode, name, rows, board, **kwargs):
        super().__init__(runtime, 'L' if mode.write == 'on_source' else 'R', name, rows, board, **kwargs)
        self.mode = mode


def run_group(runtime, mode, rows, attempts, *, launch, write, admit=lambda: True, stagger=p.STAGGER_SECONDS,
              tick=1., others=None):
    """Runs the group until its last Actor has ended and its writer, if any, has finished; returns GROUP.json's
    content. others: futures of earlier groups still being graded; one that failed stops this group too."""
    rows = list(rows)
    name = rows[0]['group']
    if len(rows) != p.GROUP_ATTEMPTS or any(r['group'] != name or r['mode'] != mode.name for r in rows):
        raise ValueError('A group is GROUP_ATTEMPTS attempts of one mode')
    schedule = runtime.root / 'SCHEDULE.jsonl'
    board = Board(name, runtime.root / 'groups' / name)
    stamps = {}

    def timed_write(*args):
        try:
            return write(*args)
        finally:
            stamps['writer_end'] = time.time()
    group = Group(runtime, mode, name, rows, board, write=timed_write, stagger=stagger, tick=tick)
    attempts.boards[name], attempts.modes[name], attempts.groups[name] = board, mode, group
    mine, everything = {}, others if others is not None else {}
    event(schedule, 'group_start', group=name, mode=mode.name, block=rows[0]['block'], epoch=time.time())

    def start(row):
        while True:
            runtime.guard()
            wait = 0. if group.last_start is None else group.last_start + stagger - time.monotonic()
            if wait > 0:
                time.sleep(min(wait, tick))
                continue
            if not admit():
                time.sleep(tick)
                group.memory_wait += tick
                continue
            break
        event(schedule, 'position_start', position=row['id'], task=row['task'], mode=mode.name, group=name,
              k=row['k'], epoch=time.time())
        with group.cond:
            group.starts[row['id']] = time.time()
        group.last_start = time.monotonic()
        mine[row['id']] = everything[row['id']] = launch(row)

    if mode.refill == 'on_end':
        for row in rows:
            group.wait_until(lambda: group.running() < p.GROUP_SLOTS, mine, everything)
            start(row)
    else:
        for index in range(0, len(rows), p.ROUND):
            batch = rows[index:index + p.ROUND]
            for row in batch:
                start(row)
            group.wait_until(lambda: all(r['id'] in group.ended for r in batch), mine, everything)
            done = sorted((group.ended[r['id']]['epoch'], r['id']) for r in batch
                          if group.ended[r['id']]['status'] == p.TRIGGER_STATUS)
            if group.source is None and done:
                group.source = dict(position=done[0][1], epoch=done[0][0])
                group.run_writer(done[0][1])
                if group.writer_error is not None:
                    raise group.writer_error
    group.wait_until(lambda: all(r['id'] in group.ended for r in rows), mine, everything)
    if group.writer_thread is not None:
        group.writer_thread.join()
        if group.writer_error is not None:
            raise group.writer_error
    starts = dict(group.starts)
    first_start = min(starts.values())
    last_end = max(v['epoch'] for v in group.ended.values())
    note = board.get()
    # practice ends when the last Actor has ended and the note, if one was being written, is written
    practice_end = max(last_end, stamps.get('writer_end', last_end))
    record = dict(
        utc=utc(), group=name, mode=dataclasses.asdict(mode), block=rows[0]['block'], task=rows[0]['task'],
        positions=[r['id'] for r in rows], starts=starts, actor_ends=group.ended, first_start_epoch=first_start,
        last_actor_end_epoch=last_end, seconds=last_end - first_start, practice_end_epoch=practice_end,
        practice_seconds=practice_end - first_start, source=group.source, writer=group.writer_outcome,
        note=None if note is None else dict(sha256=note['sha256'], frozen_at=note['frozen_at'],
                                            ready_epoch=note['ready_epoch'], source=note['source']),
        early_items=[{k: v for k, v in item.items() if k != 'text'} for item in board.items],
        memory_wait_seconds=round(group.memory_wait, 1), stagger_seconds=stagger, scores_read=False)
    claim(runtime.root / 'groups' / name / 'GROUP.json', record)
    event(schedule, 'group_end', group=name, mode=mode.name, seconds=round(last_end - first_start, 1),
          epoch=time.time())
    return record

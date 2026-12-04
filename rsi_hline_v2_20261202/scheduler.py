"""Shared on-end group scheduler with an atomic, deadline-bounded refill gate."""
import dataclasses
import time

from rsiagent_return_v3.records import claim, event, utc
from rsi_ours_v1_20261109 import protocol as p
from . import delivery


def run_group(runtime, mode, rows, attempts, *, launch, write, admit=lambda: True, stagger=p.STAGGER_SECONDS,
              tick=1., others=None):
    """Runs the group until its last Actor has ended and its writer, if any, has finished; returns GROUP.json's
    content. others: futures of earlier groups still being graded; one that failed stops this group too."""
    rows = list(rows)
    name = rows[0]['group']
    if len(rows) != p.GROUP_ATTEMPTS or any(r['group'] != name or r['mode'] != mode.name for r in rows):
        raise ValueError('A group is GROUP_ATTEMPTS attempts of one mode')
    schedule = runtime.root / 'SCHEDULE.jsonl'
    board = delivery.Board(name, runtime.root / 'groups' / name)
    stamps = {}

    def timed_write(*args):
        try:
            return write(*args)
        finally:
            stamps['writer_end'] = time.time()
    group = delivery.Group(runtime, mode, name, rows, board, write=timed_write, stagger=stagger, tick=tick,
                           monotonic=time.monotonic)
    attempts.boards[name], attempts.modes[name], attempts.groups[name] = board, mode, group
    mine, everything = {}, others if others is not None else {}
    event(schedule, 'group_start', group=name, mode=mode.name, block=rows[0]['block'], epoch=time.time())

    def start(row):
        while True:
            group.wait_until(lambda: group.running() < p.GROUP_SLOTS, mine, everything)
            wait = 0. if group.last_start is None else group.last_start + stagger - time.monotonic()
            if wait > 0:
                time.sleep(min(wait, tick))
                continue
            if not admit():
                time.sleep(tick)
                group.memory_wait += tick
                continue
            with group.cond:
                now = board.clock()
                if group.try_register(row['id'], now):
                    group.last_start = time.monotonic()
                    event(schedule, 'position_start', position=row['id'], task=row['task'], mode=mode.name,
                          group=name, k=row['k'], epoch=now)
                    break
            group.wait_until(lambda: group.state != 'waiting', mine, everything)
        mine[row['id']] = everything[row['id']] = launch(row)

    for row in rows:
        start(row)
    group.wait_until(lambda: all(r['id'] in group.ended for r in rows), mine, everything)
    if group.writer_thread is not None:
        group.wait_until(lambda: group.writer_outcome is not None, mine, everything)
        group.writer_thread.join()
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
        practice_seconds=practice_end - first_start, source=group.source, writer=group.writer_outcome, barrier=group.barrier,
        note=None if note is None else dict(sha256=note['sha256'], frozen_at=note['frozen_at'],
                                            ready_epoch=note['ready_epoch'], source=note['source']),
        early_items=[{k: v for k, v in item.items() if k != 'text'} for item in board.items],
        memory_wait_seconds=round(group.memory_wait, 1), stagger_seconds=stagger, scores_read=False)
    claim(runtime.root / 'groups' / name / 'GROUP.json', record)
    event(schedule, 'group_end', group=name, mode=mode.name, seconds=round(last_end - first_start, 1),
          epoch=time.time())
    return record

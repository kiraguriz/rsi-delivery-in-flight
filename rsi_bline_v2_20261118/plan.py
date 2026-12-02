"""Points and the fixed multiset of orders, independent of process or runtime data."""
import random

from task_screen_bline_v2_20261118.rule import CANDIDATES
from task_screen_bline_v2b_20261119.rule import CANDIDATES as SECOND_BATCH

ROUND, NEW, FINISH, SERIAL = 'round', 'new_only', 'on_finish', 'sequential'
SHORT = {ROUND: 'rd', NEW: 'nw', FINISH: 'of', SERIAL: 'sq'}
PARTS = tuple(SHORT)
DEV = 'b2-low-sched'
# Screen cell (first batch s2-, second batch s3-) -> formal cell (b2-). Seeds of the second batch use their own base.
SCREEN_CELLS = {cell: 'b2-' + cell[3:] for cell, _, _ in (*CANDIDATES, *SECOND_BATCH)}
POINTS = {SCREEN_CELLS[cell]: dict(task=task, effort=effort, dev=False, seed=2026111810 + i)
          for i, (cell, task, effort) in enumerate(CANDIDATES)}
POINTS.update({SCREEN_CELLS[cell]: dict(task=task, effort=effort, dev=False, seed=2026111910 + i)
               for i, (cell, task, effort) in enumerate(SECOND_BATCH)})
POINTS[DEV] = dict(task='llm-inference-batching-scheduler', effort='low', dev=True, seed=2026111817)
BLOCKS = 8

# All six core permutations plus two cyclically shifted ones of opposite primary order.
# Place the four serial arms before shuffling, so no rejection or rebalancing depends on block number.
ORDERS = (
    (SERIAL, ROUND, NEW, FINISH), (ROUND, SERIAL, FINISH, NEW),
    (NEW, FINISH, SERIAL, ROUND), (FINISH, ROUND, NEW, SERIAL),
    (NEW, ROUND, FINISH), (FINISH, NEW, ROUND),
    (ROUND, NEW, FINISH), (FINISH, ROUND, NEW),
)


def formal_cell(screen_cell):
    """The formal cell of a screen cell of either batch."""
    if screen_cell not in SCREEN_CELLS:
        raise ValueError(f'Not a screen cell of the B line: {screen_cell}')
    return SCREEN_CELLS[screen_cell]


def schedule(seed):
    rows = list(ORDERS)
    random.Random(seed).shuffle(rows)
    return tuple(rows)


def run_id(cell, leg=1):
    if cell not in POINTS or leg < 1:
        raise ValueError(f'Unknown cell or leg: {cell}/{leg}')
    return f"rsi-bline2-{cell.removeprefix('b2-')}{leg}"

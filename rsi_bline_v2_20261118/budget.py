"""Joint screen/formal budget. Claude sets each cell's limits after selection."""
import json
import sqlite3
import time
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen
from . import plan
from .plan import POINTS

OUT_ROOT, LEDGERS = screen.OUT_ROOT, screen.LEDGERS
ROUND_CAPS = screen.ROUND_CAPS
HAIKU_CEILING_USD = round(screen.HAIKU_BEFORE_USD + ROUND_CAPS['haiku_usd'], 2)
RUN_PREFIXES = ('rsi-bscreen-', 'rsi-bline2-')
# Zero placeholders are deliberately unusable: a point the screen did not take keeps them.
CELL_LIMITS = {cell: dict(budget_usd=0., max_requests=0, max_tokens=0) for cell in POINTS}
CELL_WORK_HOURS = {cell: 0 for cell in POINTS}
# A cell's own Haiku guard over all its legs, inside its budget_usd (set 2026-11-19, before the round). The Haiku client
# of a leg registers with what the cell's earlier legs left of it, so the Haiku ledger itself refuses a request past it,
# and the round's Haiku checks count this, not the whole budget_usd: Luna has no dollar limit (user 11/07), Haiku does.
CELL_HAIKU_USD = {cell: 0. for cell in POINTS}

# Set 2026-11-19 16:50 by Claude, after the second screen batch and before the round's first formal request, for the
# three taken points (task_screen_bline_v2b_result_v1_20261119/SELECTION.json, all_taken) and the development cell.
# A cell is 28 groups of eight attempts (8 blocks x 3 parallel groups, the sequential group in 4 blocks). Measured for
# one round group in the screens (both ledgers): largest-eigenval at medium $0.14 ($0.10 Haiku), 325 requests, 3.2
# million tokens, 14-25 minutes; sparql-university at high $0.16 ($0.11), 220, 2.2 million, 10-12 minutes; tune-mjcf at
# medium $0.09 ($0.05), 236, 1.6 million, 29-33 minutes; the scheduler at low about $0.2, 260, 7 million, 23 minutes.
# Expected for a cell (28 groups): eig $4.0 ($2.7 Haiku), 9,100 requests, 88 million tokens, about 8 hours; sparql
# $4.4 ($3.0), 6,200, 62 million, 5 hours; mjcf $2.5 ($1.3), 6,600, 45 million, 16 hours; sched $5.6 (about $3.4),
# 7,300, 196 million, 10-14 hours. Together about $17 ($10-11 Haiku) and about 40-50 hours.
# The guards are a multiple of that, so a cell is not cut by its guard in ordinary running:
#   requests and tokens: about twice and two and a half times the expected use.
#   Haiku: twice the expected use plus $4.32 (four Checker requests in flight are held at $1.08 each); the
#       development cell's is $10 so that it can still start after the three formal cells used up to $9.75 of Haiku.
#   budget_usd: the Haiku guard, twice the expected Luna use, and $2 for Luna requests in flight or booked at their
#       reservation.
#   clock: the expected hours with a margin, plus one worst block (protocol.BLOCK_WORST_SECONDS: 6.2 hours on a
#       900-second task, 9.7 on the scheduler), which the runner wants left before it starts a block.
# A leg starts only while the round's use so far plus the cell's remaining guards is inside ROUND_CAPS (room below),
# so the round's $25 of Haiku (the Haiku ledger at $93.83) cannot be passed whatever the four guards add up to. The
# round held $8.04, 10,769 requests, 160 million tokens, $5.25 of Haiku and 12.3 hours after both screens.
_SET = {
    'b2-medium-eig': (15., 18_000, 220_000_000, 18, 10.),
    'b2-high-sparql': (15., 13_000, 160_000_000, 16, 10.),
    'b2-medium-mjcf': (12., 14_000, 120_000_000, 28, 7.),
    plan.DEV: (18., 15_000, 450_000_000, 26, 10.),
}
for _cell, (_usd, _requests, _tokens, _hours, _haiku) in _SET.items():
    CELL_LIMITS[_cell] = dict(budget_usd=_usd, max_requests=_requests, max_tokens=_tokens)
    CELL_WORK_HOURS[_cell] = _hours
    CELL_HAIKU_USD[_cell] = _haiku


def configured(cell):
    if (min(CELL_LIMITS[cell].values()) <= 0 or CELL_WORK_HOURS[cell] <= 0
            or not 0 < CELL_HAIKU_USD[cell] <= CELL_LIMITS[cell]['budget_usd']):
        raise ValueError(f'{cell}: Claude must set the cell limits, its Haiku guard and clock after selection')


def haiku_left(cell, leg, ledger=None):
    """The cell's Haiku guard less what its earlier legs hold on the Haiku ledger (known as booked, the rest at its
    reservation)."""
    runs = [plan.run_id(cell, k) for k in range(1, leg)]
    held = 0.
    if runs:
        with sqlite3.connect(Path(ledger or LEDGERS['haiku']).as_uri() + '?mode=ro', uri=True) as db:
            held = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0) FROM calls '
                              f'WHERE run_id IN ({",".join("?" for _ in runs)})', runs).fetchone()[0]
    return round(CELL_HAIKU_USD[cell] - held, 6)


def round_use(ledgers=None, out_root=None, now=None):
    root = Path(out_root or OUT_ROOT)
    now = time.time() if now is None else now
    use = dict(budget_usd=0., haiku_usd=0., max_tokens=0, max_requests=0, hours=0.)
    for provider, path in (ledgers or LEDGERS).items():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            count, usd, tokens = db.execute(
                'SELECT COUNT(*), COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0), '
                'COALESCE(SUM(COALESCE(actual_tokens, reserved_tokens)), 0) FROM calls '
                'WHERE run_id LIKE ? OR run_id LIKE ?', tuple(p + '%' for p in RUN_PREFIXES)).fetchone()
        use['budget_usd'] += usd
        use['max_requests'] += count
        use['max_tokens'] += tokens
        if provider == 'haiku':
            use['haiku_usd'] = usd
    for run in root.iterdir() if root.is_dir() else ():
        start = run / 'WORK_START.json'
        if not run.name.startswith(RUN_PREFIXES) or not start.is_file():
            continue
        for ending in ('CLEANUP.json', 'ABANDONED.json'):
            if (run / ending).is_file():
                elapsed = json.loads((run / ending).read_text())['elapsed_seconds']
                break
        else:
            elapsed = now - json.loads(start.read_text())['epoch']
        use['hours'] += elapsed / 3600
    return use


def room(use, limits, hours, haiku):
    """Why a leg with these limits and this Haiku guard may not start now ([] when it may)."""
    short = screen.room(use, limits, hours, ROUND_CAPS)
    if haiku <= 0 or use['haiku_usd'] + haiku > ROUND_CAPS['haiku_usd']:
        short.append('haiku_usd')
    return short

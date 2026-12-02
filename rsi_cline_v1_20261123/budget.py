"""Cumulative caps for the C line, across all legs and all three cell kinds."""
import json
import sqlite3
import time
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen
from . import plan
from .plan import POINTS

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/cline-v1')
LEDGERS = screen.LEDGERS
ROUND_CAPS = dict(hours=60, budget_usd=45., max_requests=70_000, max_tokens=1_500_000_000, haiku_usd=16.)
HAIKU_CEILING_USD = 99.
RUN_PREFIXES = (plan.PREFIX,)
# Formal cells deliberately remain at zero until costs are measured and limits frozen.
CELL_LIMITS, CELL_WORK_HOURS, CELL_HAIKU_USD = {}, {}, {}
for cell, point in POINTS.items():
    if point['kind'] == 'formal':
        CELL_LIMITS[cell] = dict(budget_usd=0., max_requests=0, max_tokens=0)
        CELL_WORK_HOURS[cell], CELL_HAIKU_USD[cell] = 0., 0.
    else:
        CELL_LIMITS[cell] = dict(budget_usd=10., max_requests=4000, max_tokens=60_000_000)
        CELL_WORK_HOURS[cell], CELL_HAIKU_USD[cell] = 2.5, 8.
# 2026-11-24: the selection did not open the formal round; with the user's word this one cell runs alone. Limits are
# the trial group (606 requests, 11.5M tokens, $0.296, of which Haiku $0.158) times 24 groups, doubled, plus what
# requests in flight reserve. The clock is six blocks at protocol.BLOCK_WORST_SECONDS plus 30 minutes of cleanup.
CELL_LIMITS[plan.EIG] = dict(budget_usd=22., max_requests=30_000, max_tokens=600_000_000)
CELL_WORK_HOURS[plan.EIG], CELL_HAIKU_USD[plan.EIG] = 22.5, 12.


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
                'WHERE run_id LIKE ?', tuple(p + '%' for p in RUN_PREFIXES)).fetchone()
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

"""Cumulative caps for the C line, across both batches and all their legs."""
import json
import sqlite3
import time
import tomllib
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen
from . import plan
from .plan import POINTS

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/cline-v1')
LEDGERS = screen.LEDGERS
MUSE_PROFILE = Path(__file__).resolve().parent.parent / 'muse_platform_v1_20261118' / 'muse-ember-1-0.toml'
MUSE_LEDGER = Path(tomllib.loads(MUSE_PROFILE.read_text())['budget']['ledger_file'])
ROUND_CAPS = dict(hours=60, budget_usd=45., max_requests=70_000, max_tokens=1_500_000_000, haiku_usd=16.)
HAIKU_CEILING_USD = 99.
MUSE_PREFIX = 'rsi-cline3-'
RUN_PREFIXES = (plan.V1_PREFIX, 'rsi-cline2-', MUSE_PREFIX, plan.PREFIX)
# Formal cells deliberately remain at zero until costs are measured and limits frozen.
CELL_LIMITS, CELL_WORK_HOURS, CELL_HAIKU_USD = {}, {}, {}
for cell, point in POINTS.items():
    if cell == plan.EIG:
        continue
    if point['kind'] == 'formal':
        CELL_LIMITS[cell] = dict(budget_usd=0., max_requests=0, max_tokens=0)
        CELL_WORK_HOURS[cell], CELL_HAIKU_USD[cell] = 0., 0.
    else:
        CELL_LIMITS[cell] = dict(budget_usd=10., max_requests=4000, max_tokens=60_000_000)
        CELL_WORK_HOURS[cell], CELL_HAIKU_USD[cell] = 2.5, 8.
# 2026-11-24, after the re-probe passed its five gates (SELECTION.json of rsi_cline_reprobe_result_v1_20261124). Limits:
# the re-probe group (349 requests, 5.0M tokens, $0.200, of which Haiku $0.122) times 24 groups, times 1.5 for the
# groups without the stop tool, doubled, plus what requests in flight reserve. The Haiku guard is twice the design's
# estimate (24 x $0.122 x 1.5 = $4.41) less what the round's Haiku cap leaves ($16 - $5.13 used), so $10. The clock is
# six blocks at protocol.BLOCK_WORST_SECONDS (15,600 s at 1,200 s per attempt) plus 30 minutes of cleanup.
CELL_LIMITS['c4-medium-lste'] = dict(budget_usd=20., max_requests=30_000, max_tokens=500_000_000)
CELL_WORK_HOURS['c4-medium-lste'], CELL_HAIKU_USD['c4-medium-lste'] = 26.5, 10.


def configured(cell):
    plan.require_runnable(cell)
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
    if ledgers is None:
        ledgers = dict(LEDGERS, muse=MUSE_LEDGER)
    for provider, path in ledgers.items():
        prefixes = (MUSE_PREFIX,) if provider == 'muse' else RUN_PREFIXES
        predicate = ' OR '.join('run_id LIKE ?' for _ in prefixes)
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            count, usd, tokens = db.execute(
                'SELECT COUNT(*), COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0), '
                'COALESCE(SUM(COALESCE(actual_tokens, reserved_tokens)), 0) FROM calls '
                f'WHERE {predicate}', tuple(p + '%' for p in prefixes)).fetchone()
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

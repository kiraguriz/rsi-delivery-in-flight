"""Cumulative caps for the C line, across both batches and all their legs."""
import json
import sqlite3
import time
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen
from muse_platform_v1_20261118 import load_config
from . import plan
from .plan import POINTS

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/cline-v1')
MUSE_PROFILE = load_config()
LEDGERS = dict(screen.LEDGERS, muse=Path(MUSE_PROFILE['budget']['ledger_file']))
ROUND_CAPS = dict(hours=60, budget_usd=45., max_requests=70_000, max_tokens=1_500_000_000, haiku_usd=16., muse_usd=20.)
MUSE_CEILING_USD = MUSE_PROFILE['budget']['ceiling_usd']
CHECKER = dict(provider='muse', model=MUSE_PROFILE['model'], effort=MUSE_PROFILE['effort'],
               ledger=MUSE_PROFILE['budget']['ledger_file'], profile_sha256=MUSE_PROFILE['sha256'],
               retry_429_attempts=MUSE_PROFILE['transport']['retry_attempts'], retry_5xx=[500, 502, 503, 529], retry_5xx_resends=3, cap_resends=2, explicit_cache_markers=True,
               compaction='none: the history stays whole where the Haiku transport would summarize a prefix; each skip is recorded')
RUN_PREFIXES = (plan.V1_PREFIX, plan.V2_PREFIX, plan.PREFIX)
# Formal cells deliberately remain at zero until costs are measured and limits frozen.
CELL_LIMITS, CELL_WORK_HOURS, CELL_MUSE_USD = {}, {}, {}
for cell, point in POINTS.items():
    if point['checker'] != 'muse':
        continue
    if point['kind'] == 'formal':
        CELL_LIMITS[cell] = dict(budget_usd=0., max_requests=0, max_tokens=0)
        CELL_WORK_HOURS[cell], CELL_MUSE_USD[cell] = 0., 0.
    else:
        CELL_LIMITS[cell] = dict(budget_usd=10., max_requests=4000, max_tokens=60_000_000)
        CELL_WORK_HOURS[cell], CELL_MUSE_USD[cell] = 2.5, 4.


def configured(cell):
    plan.require_runnable(cell)
    if (min(CELL_LIMITS[cell].values()) <= 0 or CELL_WORK_HOURS[cell] <= 0
            or not 0 < CELL_MUSE_USD[cell] <= CELL_LIMITS[cell]['budget_usd']):
        raise ValueError(f'{cell}: Claude must set the cell limits, its Muse guard and clock after selection')


def muse_left(cell, leg, ledger=None):
    """The cell's Muse guard less what its earlier legs hold on the Muse ledger (known as booked, the rest at its
    reservation)."""
    runs = [plan.run_id(cell, k) for k in range(1, leg)]
    held = 0.
    if runs:
        with sqlite3.connect(Path(ledger or LEDGERS['muse']).as_uri() + '?mode=ro', uri=True) as db:
            held = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0) FROM calls '
                              f'WHERE run_id IN ({",".join("?" for _ in runs)})', runs).fetchone()[0]
    return round(CELL_MUSE_USD[cell] - held, 6)


def round_use(ledgers=None, out_root=None, now=None):
    root = Path(out_root or OUT_ROOT)
    now = time.time() if now is None else now
    use = dict(budget_usd=0., haiku_usd=0., muse_usd=0., max_tokens=0, max_requests=0, hours=0.)
    for provider, path in (ledgers or LEDGERS).items():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            count, usd, tokens = db.execute(
                'SELECT COUNT(*), COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0), '
                'COALESCE(SUM(COALESCE(actual_tokens, reserved_tokens)), 0) FROM calls '
                'WHERE run_id LIKE ? OR run_id LIKE ? OR run_id LIKE ?', tuple(p + '%' for p in RUN_PREFIXES)).fetchone()
        use['budget_usd'] += usd
        use['max_requests'] += count
        use['max_tokens'] += tokens
        if provider in ('haiku', 'muse'):
            use[provider + '_usd'] = usd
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


def room(use, limits, hours, muse):
    """Why a leg with these limits and this Muse guard may not start now ([] when it may)."""
    short = screen.room(use, limits, hours, ROUND_CAPS)
    if muse <= 0 or use['muse_usd'] + muse > ROUND_CAPS['muse_usd']:
        short.append('muse_usd')
    if use['haiku_usd'] > ROUND_CAPS['haiku_usd']:
        short.append('haiku_usd')
    return short

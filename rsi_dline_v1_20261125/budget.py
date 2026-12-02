"""D-line ledger and wall-clock limits, across every leg of the four fixed cells."""
import json
import sqlite3
import time
import tomllib
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen
from . import plan

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/dline-v1')
HAIKU_CONFIG = Path(__file__).with_name('haiku-5-5.toml')
HAIKU_BUDGET = tomllib.loads(HAIKU_CONFIG.read_text())['budget']
LEDGERS = dict(screen.LEDGERS, haiku=Path(HAIKU_BUDGET['ledger_file']))
ROUND_CAPS = dict(hours=36, budget_usd=40., max_requests=80_000, max_tokens=1_200_000_000, haiku_usd=18.)
HAIKU_CEILING_USD = 115.
CELL_LIMITS = {
    'd1-none-kvgrpc': dict(budget_usd=8., max_requests=20_000, max_tokens=300_000_000),
    'd1-low-chess': dict(budget_usd=16., max_requests=30_000, max_tokens=500_000_000),
    'd1-low-eig': dict(budget_usd=10., max_requests=20_000, max_tokens=300_000_000),
    'd1-medium-lste': dict(budget_usd=10., max_requests=20_000, max_tokens=300_000_000),
}
CELL_HAIKU_USD = {'d1-none-kvgrpc': 6., 'd1-low-chess': 12., 'd1-low-eig': 7., 'd1-medium-lste': 7.}


def configured(cell):
    plan.require_runnable(cell)
    if (min(CELL_LIMITS[cell].values()) <= 0
            or not 0 < CELL_HAIKU_USD[cell] <= CELL_LIMITS[cell]['budget_usd']):
        raise ValueError(f'{cell}: invalid cell limits or Haiku guard')


def block_seconds(agent_seconds):
    return 2 * (2 * (agent_seconds + 600) + 300)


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
                'WHERE run_id GLOB ?', (plan.PREFIX + '*',)).fetchone()
        use['budget_usd'] += usd
        use['max_requests'] += count
        use['max_tokens'] += tokens
        if provider == 'haiku':
            use['haiku_usd'] = usd
    for run in root.iterdir() if root.is_dir() else ():
        start = run / 'WORK_START.json'
        if not run.name.startswith(plan.PREFIX) or not start.is_file():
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

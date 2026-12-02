"""G-line ledger and wall-clock limits, for screening and selected formal configurations."""
import json
import sqlite3
import time
import tomllib
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen
from . import plan

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/gline-v1')
HAIKU_CONFIG = Path(__file__).with_name('haiku-5-5.toml')
HAIKU_BUDGET = tomllib.loads(HAIKU_CONFIG.read_text())['budget']
LEDGERS = dict(screen.LEDGERS, haiku=Path(HAIKU_BUDGET['ledger_file']))
ROUND_CAPS = dict(hours=112, luna_usd=90., haiku_usd=50., max_requests=200_000, max_tokens=3_200_000_000)
SCREEN_CAPS = dict(hours=24, luna_usd=25., haiku_usd=14., max_requests=65_000, max_tokens=1_100_000_000)
HAIKU_CEILING_USD = 165.
CELLS = set(plan.POINTS) | {f'g1-{e}-{s}' for e in plan.EFFORTS for _,s,_ in plan.CANDIDATES}
# The C-line single-group probe used these request/token limits.
CELL_LIMITS = {c: dict(budget_usd=39., max_requests=4000, max_tokens=60_000_000) if c.startswith('gs-') else
               dict(budget_usd=36., max_requests=45_000, max_tokens=700_000_000) for c in CELLS}
CELL_HAIKU_USD = {cell: 5. if cell.startswith('gs-') else 14. for cell in CELLS}


def luna_cap(cell):
    return 25. if cell.startswith('gs-') else 22.


def work_seconds(cell):
    point = plan.POINTS[cell]
    return point['blocks'] * block_seconds(point['seconds']) + (2700 if cell.startswith('gs-') else 0)


def configured(cell):
    plan.require_runnable(cell)
    if (min(CELL_LIMITS[cell].values()) <= 0
            or not 0 < CELL_HAIKU_USD[cell] <= CELL_LIMITS[cell]['budget_usd']):
        raise ValueError(f'{cell}: invalid cell limits or Haiku guard')


def block_seconds(agent_seconds):
    return 2 * (agent_seconds + 600) + 300


def haiku_left(cell, leg, ledger=None):
    """The cell's Haiku guard less what its earlier legs hold on the Haiku ledger (known as booked, the rest at its
    reservation)."""
    return provider_left(cell, leg, 'haiku', ledger)


def round_use(ledgers=None, out_root=None, now=None, *, screening=False):
    root = Path(out_root or OUT_ROOT)
    now = time.time() if now is None else now
    prefix = plan.PREFIX + ('gs-' if screening else '')
    use = dict(luna_usd=0., budget_usd=0., haiku_usd=0., max_tokens=0, max_requests=0, hours=0.)
    for provider, path in (ledgers or LEDGERS).items():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            count, usd, tokens = db.execute(
                'SELECT COUNT(*), COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0), '
                'COALESCE(SUM(COALESCE(actual_tokens, reserved_tokens)), 0) FROM calls '
                'WHERE run_id GLOB ?', (prefix + '*',)).fetchone()
        use['budget_usd'] += usd
        use['max_requests'] += count
        use['max_tokens'] += tokens
        use[provider + '_usd'] = usd
    for run in root.iterdir() if root.is_dir() else ():
        start = run / 'WORK_START.json'
        if not run.name.startswith(prefix) or not start.is_file():
            continue
        for ending in ('CLEANUP.json', 'ABANDONED.json'):
            if (run / ending).is_file():
                elapsed = json.loads((run / ending).read_text())['elapsed_seconds']
                break
        else:
            elapsed = now - json.loads(start.read_text())['epoch']
        use['hours'] += elapsed / 3600
    return use


def room(use, limits, hours, haiku, luna=None):
    reserve = dict(hours=hours, haiku_usd=haiku, luna_usd=limits['budget_usd']-haiku if luna is None else luna,
                   max_requests=limits['max_requests'], max_tokens=limits['max_tokens'])
    return [k for k, cap in ROUND_CAPS.items() if reserve[k] <= 0 or use[k]+reserve[k] > cap]


def provider_left(cell, leg, provider, path=None):
    cap = luna_cap(cell) if provider == 'luna' else CELL_HAIKU_USD[cell]
    screening = cell.startswith('gs-')
    if not screening and leg == 1:
        return cap
    with sqlite3.connect(Path(path or LEDGERS[provider]).as_uri() + '?mode=ro', uri=True) as db:
        def spent(pattern):
            return db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) '
                              'FROM calls WHERE run_id GLOB ?', (pattern,)).fetchone()[0]
        remaining = cap - spent(plan.PREFIX + cell + '-*')
        if screening:
            remaining = min(remaining, SCREEN_CAPS[provider + '_usd'] - spent(plan.PREFIX + 'gs-*'),
                            ROUND_CAPS[provider + '_usd'] - spent(plan.PREFIX + '*'))
    return round(remaining, 6)

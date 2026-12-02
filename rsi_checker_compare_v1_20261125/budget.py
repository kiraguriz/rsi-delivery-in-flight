"""Cell and round admission, including outstanding reservations."""
import json
import sqlite3
import time
import tomllib
from pathlib import Path

from task_screen_bline_v2_20261118 import budget as screen

from . import plan
from .plan import POINTS

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/cline-v1')
ROOT = Path(__file__).resolve().parent.parent
MUSE_PROFILE = tomllib.loads((ROOT / 'muse_platform_v1_20261118/muse-ember-1-0.toml').read_text())
HAIKU_PROFILE = tomllib.loads((ROOT / 'opus_live_round_v1_20261109/haiku-5-5.toml').read_text())
LEDGERS = dict(screen.LEDGERS, muse=Path(MUSE_PROFILE['budget']['ledger_file']))
ROUND_CAPS = dict(hours=16, budget_usd=20., max_requests=40_000, max_tokens=500_000_000,
                  haiku_usd=8., muse_usd=6.)
HAIKU_CEILING_USD = 99.
MUSE_CEILING_USD = 140.
CELL_LIMITS = {c: dict(budget_usd=10., max_requests=4000, max_tokens=60_000_000) for c in POINTS}
CELL_WORK_HOURS = {c: 2.5 for c in POINTS}
# One Haiku generation reserves $1.08 and four attempts run at once ($4.32 held at the worst moment); one Muse
# generation reserves $0.348 ($1.39 for four). The guard covers that plus what a group has spent.
CHECKER_GUARD = dict(haiku=5.5, muse=2.)


def checker(cell):
    plan.require_runnable(cell)
    point = POINTS[cell]
    provider, effort = point['checker'], point['checker_effort']
    if provider == 'muse' and effort in plan.MUSE_EFFORTS:
        return dict(provider=provider, model=MUSE_PROFILE['model'], effort=effort)
    if provider == 'haiku' and effort == HAIKU_PROFILE['effort']:
        return dict(provider=provider, model=HAIKU_PROFILE['model'], effort=HAIKU_PROFILE['effort'])
    raise ValueError(f'{cell}: invalid checker or effort: {provider}/{effort}')


def configured(cell):
    checker(cell)
    if min(CELL_LIMITS[cell].values()) <= 0 or CELL_WORK_HOURS[cell] <= 0:
        raise ValueError(f'{cell}: invalid cell limits')


def checker_left(cell, leg, ledger=None):
    """The cell's checker guard less what its earlier legs hold on its ledger (known as booked, the rest at its
    reservation)."""
    runs = [plan.run_id(cell, k) for k in range(1, leg)]
    held = 0.
    if runs:
        with sqlite3.connect(Path(ledger or LEDGERS[POINTS[cell]['checker']]).as_uri() + '?mode=ro', uri=True) as db:
            held = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0) FROM calls '
                              f'WHERE run_id IN ({",".join("?" for _ in runs)})', runs).fetchone()[0]
    return round(CHECKER_GUARD[POINTS[cell]['checker']] - held, 6)


def round_use(ledgers=None, out_root=None, now=None):
    root = Path(out_root or OUT_ROOT)
    now = time.time() if now is None else now
    use = dict(budget_usd=0., haiku_usd=0., muse_usd=0., max_tokens=0, max_requests=0, hours=0.)
    for provider, path in (ledgers or LEDGERS).items():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            count, usd, tokens = db.execute(
                'SELECT COUNT(*), COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0), '
                'COALESCE(SUM(COALESCE(actual_tokens, reserved_tokens)), 0) FROM calls '
                'WHERE run_id GLOB ?', (plan.PREFIX + '*',)).fetchone()
        use['budget_usd'] += usd
        use['max_requests'] += count
        use['max_tokens'] += tokens
        if provider in ('haiku', 'muse'):
            use[provider + '_usd'] = usd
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


def room(use, limits, hours, provider, guard):
    short = screen.room(use, limits, hours, ROUND_CAPS)
    for name in ('haiku', 'muse'):
        key = name + '_usd'
        reserve = guard if name == provider else 0
        if use[key] + reserve > ROUND_CAPS[key] or (name == provider and guard <= 0):
            short.append(key)
    return short

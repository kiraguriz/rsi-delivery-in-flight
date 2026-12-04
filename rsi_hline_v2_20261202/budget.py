"""H-line trial, screening and round ledger and wall-clock limits."""
import json
import sqlite3
import time
import tomllib
from pathlib import Path

from muse_platform_v1_20261118 import load_config, client as muse
from . import plan, records

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/hline-v2')
HAIKU_CONFIG = Path(__file__).with_name('haiku-5-5.toml')
HAIKU_BUDGET = tomllib.loads(HAIKU_CONFIG.read_text())['budget']
MUSE_CONFIG = Path(__file__).with_name('muse-ember-1-0.toml')
MUSE = load_config(MUSE_CONFIG)
MUSE_CEILING_USD = 140.
LEDGERS = dict(muse=Path(MUSE['budget']['ledger_file']), haiku=Path(HAIKU_BUDGET['ledger_file']))
GROUP_REQUESTS = 6250
GROUP_TOKENS = 100_000_000
GROUP_USD = dict(muse=8., haiku=5.)
TRIAL_CAPS = dict(hours=3, muse_usd=3., haiku_usd=5., max_requests=GROUP_REQUESTS, max_tokens=GROUP_TOKENS)
MUSE_RESERVE = muse.reservation(MUSE, MUSE['max_output_tokens'])[0]
HAIKU_RESERVE = 1.08
ROUND_CAPS = dict(hours=146, muse_usd=115., haiku_usd=66., max_requests=1_000_000, max_tokens=7_000_000_000)
SCREEN_CAPS = dict(hours=54, muse_usd=50., haiku_usd=22., max_requests=600_000, max_tokens=3_000_000_000)
HAIKU_CEILING_USD = 185.
FORMAL_MUSE_USD = 20.
FORMAL_HAIKU_USD = {'20': 14., '24': 16.}


def haiku_cap(cell):
    return FORMAL_HAIKU_USD[str(plan.POINTS[cell]['blocks'])] if cell.startswith('h1-') else 5.


def muse_cap(cell):
    return 3. if cell in plan.TRIALS else FORMAL_MUSE_USD if cell.startswith('h1-') else GROUP_USD['muse']


def cell_limits(cell):
    blocks = plan.POINTS[cell]['blocks']
    return dict(budget_usd=muse_cap(cell) + haiku_cap(cell), max_requests=GROUP_REQUESTS * blocks,
                max_tokens=GROUP_TOKENS * blocks)


def work_seconds(cell):
    if cell in plan.TRIALS:
        return 3 * 3600 - 1800
    point = plan.POINTS[cell]
    return point['blocks'] * block_seconds(point['seconds']) + (2700 if cell.startswith('hs-') else 0)


def configured(cell):
    plan.require_runnable(cell)
    if min(cell_limits(cell).values()) <= 0:
        raise ValueError('Invalid cell limits')


def block_seconds(agent_seconds):
    return 2 * (agent_seconds + 600) + 300


def haiku_left(cell, leg, ledger=None):
    """The cell's Haiku guard less what its earlier legs hold on the Haiku ledger (known as booked, the rest at its
    reservation)."""
    return provider_left(cell, leg, 'haiku', ledger)


def round_use(ledgers=None, out_root=None, now=None, *, screening=False, trial=False):
    root = Path(out_root or OUT_ROOT)
    now = time.time() if now is None else now
    prefix = plan.PREFIX + (next(iter(plan.TRIALS)) + '-' if trial else 'hs-' if screening else '')
    use = dict(muse_usd=0., budget_usd=0., haiku_usd=0., max_tokens=0, max_requests=0, hours=0.)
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
    screen_runs = []
    for run in root.iterdir() if root.is_dir() else ():
        start = run / 'WORK_START.json'
        if not run.name.startswith(prefix) or not start.is_file():
            continue
        started = json.loads(start.read_text())['epoch']
        for ending in ('CLEANUP.json', 'ABANDONED.json'):
            if (run / ending).is_file():
                elapsed = json.loads((run / ending).read_text())['elapsed_seconds']
                break
        else:
            elapsed = now - started
        if run.name.startswith(plan.PREFIX + 'hs-'):
            screen_runs.append((started, started + elapsed))
        use['hours'] += elapsed / 3600
    if not trial:
        from . import screen_clock
        use['hours'] += screen_clock.seconds(root, now, screen_runs) / 3600
    return use


def room(use, limits, hours, haiku, muse=None):
    reserve = dict(hours=hours, haiku_usd=haiku, muse_usd=limits['budget_usd']-haiku if muse is None else muse,
                   max_requests=limits['max_requests'], max_tokens=limits['max_tokens'])
    return [k for k, cap in ROUND_CAPS.items() if reserve[k] <= 0 or use[k]+reserve[k] > cap]


def screen_hours_left(usage, round_usage):
    return min((SCREEN_CAPS['hours'] - usage['hours'], 'screen'),
               (ROUND_CAPS['hours'] - round_usage['hours'], 'round'), key=lambda pair: pair[0])


def provider_left(cell, leg, provider, path=None):
    return provider_allowance(cell, leg, provider, path)[1]


def provider_allowance(cell, leg, provider, path=None):
    cap = muse_cap(cell) if provider == 'muse' else haiku_cap(cell)
    screening = cell.startswith('hs-')
    if not screening and cell not in plan.TRIALS and leg == 1:
        return "process", cap
    with sqlite3.connect(Path(path or LEDGERS[provider]).as_uri() + '?mode=ro', uri=True) as db:
        def spent(pattern):
            return db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) '
                              'FROM calls WHERE run_id GLOB ?', (pattern,)).fetchone()[0]
        limits = [('group' if screening else 'process', cap - spent(plan.PREFIX + cell + '-*'))]
        if screening:
            limits.append(('screen', SCREEN_CAPS[provider + '_usd'] - spent(plan.PREFIX + 'hs-*')))
        if screening or cell in plan.TRIALS:
            limits.append(('round', ROUND_CAPS[provider + '_usd'] - spent(plan.PREFIX + '*')))
    return min(limits, key=lambda pair: pair[1])



def trial_limits(limits, hours, trial_use, round_usage):
    """Reserve a full group clock and enough capacity to start work. Recheck under the owner's lock."""
    for use, caps in ((trial_use, TRIAL_CAPS), (round_usage, ROUND_CAPS)):
        need = dict(hours=hours, muse_usd=5*MUSE_RESERVE, haiku_usd=4*HAIKU_RESERVE,
                    max_tokens=limits['max_tokens'], max_requests=limits['max_requests'])
        short = [k for k in caps if use[k] + need[k] > caps[k] + 1e-9]
        if short:
            raise RuntimeError('Insufficient round budget: ' + ', '.join(short))
    cash = sum(min(caps[k] - use[k] for caps, use in ((TRIAL_CAPS, trial_use), (ROUND_CAPS, round_usage)))
               for k in ('muse_usd', 'haiku_usd'))
    return dict(limits, budget_usd=min(limits['budget_usd'], cash))


def refusal(output, level, ledger, item, reason, group=None):
    path = Path(output)/'ADMISSION_REFUSAL.json'
    try:
        records.once(path, dict(level=level, ledger=ledger, item=item, group=group, reason=reason, epoch=time.time()))
    except FileExistsError:
        pass  # Concurrent attempts share the leg's first terminal refusal.

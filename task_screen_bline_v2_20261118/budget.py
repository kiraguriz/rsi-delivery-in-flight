"""What this round may use, and what it has used. Set by Claude before the first request (FINAL_PLAN.zh-CN.md, 预算).

ROUND_CAPS covers the screen, the formal round and the scheduler's blocks together, on the two ledgers and the clock.
A cell's own limits (CELL_LIMITS, CELL_WORK_HOURS) are a guard several times its expected use (one round group of
eight at low on the scheduler: about $0.2, 260 requests, 7 million tokens, 23 minutes; a screen cell is three such
groups), so a cell is not cut by its guard in ordinary running. drive.py starts a cell only while the round's use so
far plus that cell's limits stays inside ROUND_CAPS. Haiku's share is held by the runner itself: the Haiku ledger as
a whole may not pass HAIKU_BEFORE_USD + ROUND_CAPS['haiku_usd'] (protocol.HAIKU_CEILING_USD), which is under the
overall $100.

Reads the ledgers read-only and the runs' CLEANUP.json and WORK_START.json; opens no score.
"""
import json
import sqlite3
import time
from pathlib import Path

OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/bline-v2')
LEDGERS = dict(luna=Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3'),
               haiku=Path('/Volumes/Apple/ResearchRuntime/claude-platform-v1/usage.sqlite3'))
ROUND_CAPS = dict(hours=96, budget_usd=54., max_requests=60000, max_tokens=1_200_000_000, haiku_usd=25.)
HAIKU_BEFORE_USD = 68.83                         # the Haiku ledger on 2026-11-18, before this round
CELL_LIMITS = dict(budget_usd=4., max_requests=4000, max_tokens=100_000_000)   # as set before the round
CELL_WORK_HOURS = 4
# 2026-11-18 15:33, after leg 1 of s2-low-ptcli. A request in flight is held at its reservation ($1.08 for one Haiku
# request, $0.306 for one Luna request), so four attempts that are all with the Checker hold $4.32 before anything is
# booked: the $4 guard refused the fourth Checker's request with $0.04 booked in the cell. The dollar guard of every
# cell that has not run all its blocks is $8 (four requests in flight, the cell's own use of about $1, and room for
# failed requests booked at their reservation). s2-low-mjcf ran its three blocks under the first guard and keeps it.
# The requests, tokens and clock guards and ROUND_CAPS are as set before the round; the seven guards together are
# still inside ROUND_CAPS.
WIDER_USD = 8.
RAN_UNDER_FIRST_GUARD = ('s2-low-mjcf',)
RUN_PREFIXES = ('rsi-bscreen-',)                 # this round's runs on the ledgers and under OUT_ROOT


def round_use(ledgers=None, out_root=None, prefixes=RUN_PREFIXES, now=None):
    """What the round's runs hold: on the ledgers as a run's own budget counts it (known results as booked, everything
    else at its reservation), and on the clock (a finished run's work and cleanup; a run without CLEANUP.json from its
    start until now)."""
    out = dict(budget_usd=0., max_requests=0, max_tokens=0, haiku_usd=0., hours=0.)
    like = ' OR '.join('run_id LIKE ?' for _ in prefixes)
    marks = tuple(p + '%' for p in prefixes)
    for provider, path in (ledgers or LEDGERS).items():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            n, usd, tokens = db.execute(
                'SELECT COUNT(*),COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0),'
                f'COALESCE(SUM(COALESCE(actual_tokens,reserved_tokens)),0) FROM calls WHERE {like}', marks).fetchone()
        out['budget_usd'] += usd
        out['max_requests'] += n
        out['max_tokens'] += tokens
        if provider == 'haiku':
            out['haiku_usd'] = usd
    root = Path(out_root or OUT_ROOT)
    for run in sorted(root.iterdir()) if root.is_dir() else []:
        if not run.name.startswith(tuple(prefixes)) or not (run / 'WORK_START.json').exists():
            continue
        if (run / 'CLEANUP.json').exists():
            out['hours'] += float(json.loads((run / 'CLEANUP.json').read_text())['elapsed_seconds']) / 3600
        else:
            out['hours'] += ((now or time.time()) - json.loads((run / 'WORK_START.json').read_text())['epoch']) / 3600
    return out


def cell_limits(cell):
    """A cell's own guard, over all its legs."""
    return dict(CELL_LIMITS) if cell in RAN_UNDER_FIRST_GUARD else dict(CELL_LIMITS, budget_usd=WIDER_USD)


def room(use, limits=CELL_LIMITS, hours=CELL_WORK_HOURS, caps=ROUND_CAPS):
    """Why a cell with these limits may not start now ([] when it may)."""
    short = [k for k in ('budget_usd', 'max_requests', 'max_tokens') if use[k] + limits[k] > caps[k]]
    if use['hours'] + hours > caps['hours']:
        short.append('hours')
    return short

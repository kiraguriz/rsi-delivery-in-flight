"""What this batch may use. Set by Claude before its first request.

The round's caps are the first batch's ROUND_CAPS, unchanged: they cover the screen (both batches), the formal round
and the scheduler's blocks together, on the two ledgers and the clock. This batch's runs carry the first batch's run
prefix (rsi-bscreen-), so the first batch's round_use and the formal package's count them with no change. Haiku's
share is held by the runner as before: the Haiku ledger as a whole may not pass HAIKU_BEFORE_USD + ROUND_CAPS['haiku_usd'].

A cell's own guard, over all its legs (CELL_LIMITS, CELL_WORK_HOURS), is there to stop a runaway, not to say what a
cell will use (a round group of the first batch used $0.08 to $0.74, 220 to 713 requests, 2 to 15 million tokens and
10 to 40 minutes; a cell is three groups):
  dollars   $10. A request in flight is held at its reservation ($1.08 for one Haiku request, $0.306 for one Luna
            request): four attempts with the Checker at once and the writer hold $4.63 before anything is booked.
            The first batch's dearest cell booked $2.2 and its peak hold was $6.14; a failed request that is sent
            again stays booked at its reservation. $10 leaves room for both.
  requests  8,000, and tokens 250 million: twice and two and a half times the first batch's guard, because at
            effort none a turn takes seconds and an attempt may take several times the turns it takes at low before
            its 900 seconds are over. All three cells carry the same guard.
  clock     4 hours of work, as the first batch (three blocks at their worst are 2.75 hours).
drive.py starts a cell only while the round's use so far plus that cell's guard stays inside ROUND_CAPS.

Reads the ledgers read-only and the runs' CLEANUP.json and WORK_START.json; opens no score.
"""
from task_screen_bline_v2_20261118 import budget as first

OUT_ROOT, LEDGERS = first.OUT_ROOT, first.LEDGERS
ROUND_CAPS, HAIKU_BEFORE_USD = first.ROUND_CAPS, first.HAIKU_BEFORE_USD
RUN_PREFIXES = first.RUN_PREFIXES                # rsi-bscreen-: both batches
CELL_LIMITS = dict(budget_usd=10., max_requests=8000, max_tokens=250_000_000)
CELL_WORK_HOURS = 4
round_use = first.round_use


def cell_limits(cell):
    """A cell's own guard, over all its legs."""
    return dict(CELL_LIMITS)


def room(use, limits=CELL_LIMITS, hours=CELL_WORK_HOURS, caps=ROUND_CAPS):
    """Why a cell with these limits may not start now ([] when it may)."""
    return first.room(use, limits, hours, caps)

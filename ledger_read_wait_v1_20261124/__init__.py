"""A sqlite connection opened without a wait of its own waits WAIT_SECONDS for a busy database, not five (2026-11-24).

rsi-cline1-c1-low-eig-1 (c1-low-eig, leg 1) stopped on 2026-11-24 with sqlite's "database is locked". The trace
(FAILURE_TRACE.txt) names the statement: the read of this run's unsettled requests that every attempt makes when it
ends (opus_hard_screen_v7_20261104.campaign.unresolved_with_positions), for position b01-nw-a1 at about 08:08Z. The
position had ended; it was not graded. The group ran its other attempts to their ends, then the error stopped the leg
in block 1 with two of its four groups not started.

That read opens each usage ledger read-only with sqlite's default wait of five seconds. The ledgers' writers
(claude_platform_v1.accounting) wait 30. The read is a scan of the whole table (calls has no index on run_id) and the
Luna ledger is 772 MB: measured the same morning, 6.5 seconds with the file out of the page cache and 0.04 with it
in. A writer that waits for such a scan to end shuts new readers out meanwhile, and a reader that arrives then gives
up after five seconds. The leg of 2026-11-19 that stopped on the same error left no trace of its statement.

What changes: sqlite3.connect is given timeout=WAIT_SECONDS when the caller passes none. A connection that names its
own wait keeps it. Nothing is retried, no statement changes, and the ledgers are not touched; a database that stays
busy past the wait still raises as before. No model request, container or score is affected.
"""
import sqlite3

WAIT_SECONDS = 60.0
ORIGINAL = sqlite3.connect


def connect(database, *args, **kwargs):
    if not args:  # the wait is sqlite3.connect's second positional parameter
        kwargs.setdefault('timeout', WAIT_SECONDS)
    return ORIGINAL(database, *args, **kwargs)


def adopt():
    sqlite3.connect = connect


def adopted():
    return sqlite3.connect is connect

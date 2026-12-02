"""A leg of a B-line cell: rsi_ladder_v2_20261110's runner, unchanged, reading this package's protocol (see __init__),
with the pieces v3 runs and the B line's own.

As v3, from the first request of every cell (rsi_ladder_v3_20261113/runner.py):
  a Luna reply the provider cuts short is sent again, at most twice (luna_incomplete_resend_v1_20261112)
  Luna may end a reply without a tool call, tool_choice auto (luna_auto_reply_v1_20261113)
  a Haiku request answered 500, 502, 503 or 529 is booked failed and sent again, at most three times
      (haiku_error_resend_v1_20261113)
and every fix of v2's fixes.py (a cell not named in a fix runs with it from leg 1). v3's three fixes for the
original's phases are not here: no original runs.

The B line's own (modes.py, preflight.py): the new_only group with its delivery and audit, the patterns that give its
attempts the stop tool and its writer high, blocks of three groups without exams, and the preflight for this task.
Each is in every leg's LEG.json.
"""
import argparse
import json
import subprocess
from pathlib import Path

from . import bind

c = bind()                                                    # first: v2's protocol is this one, the pilot's cell this
from rsi_ladder_v2_20261110 import cell, fixes, runner as v2  # noqa: E402
from rsi_ladder_v1_20261109 import preflight as pilot_preflight, runner as base  # noqa: E402
from rsi_ladder_v1_20261109 import runtime as pilot_runtime   # noqa: E402
import luna_incomplete_resend_v1_20261112 as cut_short        # noqa: E402
import luna_auto_reply_v1_20261113 as auto                    # noqa: E402
import haiku_error_resend_v1_20261113 as haiku_resend         # noqa: E402
import pressure_stale_wait_v1_20261115 as stale_wait          # noqa: E402
from . import modes, preflight                                # noqa: E402

V3_SENDING = dict(
    date='2026-11-14', package=f'{cut_short.__name__}, {auto.__name__}, {haiku_resend.__name__}', cells={c.CELL_ID: 1},
    what='As v3, from the first request: a Luna reply cut short is sent again at most twice; Luna requests that offer '
         'tools carry tool_choice auto; a Haiku request answered 500, 502, 503 or 529 is booked failed and sent again at '
         'most three times.',
    why='v3 (rsi_ladder_v3_20261113) is the frozen flow; the B line sends requests the same way.')
BLINE = dict(
    date='2026-11-14', package=c.HERE.name, cells={c.CELL_ID: 1},
    what='The B line\'s block: round, on_finish and new_only in an order drawn from the block\'s seed, no exams; '
         'new_only hands the note only to attempts that start after it is ready (its own delivery audit); the '
         'patterns that mark our attempts (stop tool) and the writer (high) know nw; the preflight checks this '
         'task\'s image and grades its untouched container twice (both 0).',
    why='research_plan_v3_20261113/B_LINE_DRAFT.zh-CN.md.')
V2_CLIENTS = v2.create_clients


def create_clients(output, **kwargs):
    """v2's clients, with v3's sending: cut replies sent again, tool_choice auto, Haiku error statuses resent."""
    luna, haiku, combined = V2_CLIENTS(output, **kwargs)
    haiku_resend.adopt(haiku, Path(output) / 'HAIKU_ERROR_RESENDS.jsonl')
    cut_short.adopt(luna, Path(output) / 'LUNA_INCOMPLETE_RESENDS.jsonl')
    auto.adopt_client(luna)
    auto.adopt_backend(Path(output) / 'LUNA_WITHOUT_TOOL_CALL.jsonl')
    return luna, haiku, combined


def lock_path(cell_id=c.CELL_ID):
    return c.HERE / f'LOCK.{cell_id}.json'


def verify_package():
    """v2's freeze check with one lock file per cell (a B-line package holds several cells): LOCK.<cell>.json matches
    the protocol, the packages are committed, Haiku's ceiling holds, the cell has something to run."""
    if base.p.read(lock_path()) != json.loads(json.dumps(c.lock())):
        raise RuntimeError(lock_path().name + ' differs from the protocol')

    def git(*args):
        return subprocess.run(['/usr/bin/git', '-C', str(base.p.ROOT), *args], capture_output=True, text=True,
                              check=True).stdout
    if git('status', '--porcelain', '--', *PACKAGES).strip():
        raise RuntimeError('Packages not committed; the rule must be committed before the first request')
    v2.haiku_room(cell.check(v2.state())['limits'])
    return git('rev-parse', 'HEAD').strip()


modes.adopt()
base.verify_package = verify_package
pilot_preflight.run = preflight.run
pilot_runtime.create_clients = create_clients
fixes.FIXES = fixes.FIXES + (V3_SENDING, BLINE)
PACKAGES = tuple(x for x in v2.PACKAGES if x != c.HERE.name) + (
    v2.__package__, cut_short.__name__, auto.__name__, haiku_resend.__name__, c.HERE.name)
if not c.SCREEN:                                  # a point; the five screen cells ran before these two existed
    stale_wait.adopt()
    fixes.FIXES = fixes.FIXES + (dict(
        date='2026-11-15', package=stale_wait.__name__, cells={c.CELL_ID: 1},
        what='A container lease that finds the memory reading stale but still this session\'s waits up to 30 seconds '
             'for a fresh one before it stops the leg (as v3 from v3-max-sparql\'s leg 5).',
        why='rsi-ladder-max-sparql4 stopped on one memory frame that came 35.1 seconds after the one before.'),)
    PACKAGES = PACKAGES + ('writer_concrete_v2_20261115', stale_wait.__name__)
v2.PACKAGES = base.PACKAGES = PACKAGES

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--authorization', type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(v2.check(), ensure_ascii=False, indent=2))
    elif args.authorization:
        raise SystemExit(base.main(args.authorization))
    else:
        parser.error('Use --check or --authorization')

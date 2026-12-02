"""A leg of a cell of the screen's second batch: rsi_ladder_v2_20261110's runner, unchanged, reading this package's
protocol (see __init__), with everything the first batch's runner (task_screen_bline_v2_20261118.runner) gave its
cells.

As v3, from the first request of every cell:
  a Luna reply the provider cuts short is sent again, at most twice (luna_incomplete_resend_v1_20261112)
  Luna may end a reply without a tool call, tool_choice auto (luna_auto_reply_v1_20261113)
  a Haiku request answered 500, 502, 503 or 529 is booked failed and sent again, at most three times
      (haiku_error_resend_v1_20261113)
  a container lease that finds the memory reading stale but still this session's waits up to 30 seconds for a fresh
      one (pressure_stale_wait_v1_20261115)
and every fix of v2's fixes.py (a cell not named in a fix runs with it from leg 1). The fixes for the original's
phases are not here: no original runs.

The B line's own (rsi_bline_v1_20261114: modes, preflight): blocks of groups without exams, and the preflight for
this task (its image, and its untouched container graded twice, both 0). A screen block is one round group; the
writer's check is writer_concrete_v2_20261115's (protocol.py). Each is in every leg's LEG.json.

This batch's own: the cell's dollar guard is set with requests in flight counted from the start (budget.py), so the
first batch's GUARD entry is not needed; the cell at none runs the Actor at an effort the original's list did not
name (EFFORT_NONE, in that cell's LEG.json only).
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
from rsi_bline_v1_20261114 import modes, preflight            # noqa: E402

BLINE_PACKAGE = 'rsi_bline_v1_20261114'
FIRST_BATCH = 'task_screen_bline_v2_20261118'
V3_SENDING = dict(
    date='2026-11-19', package=f'{cut_short.__name__}, {auto.__name__}, {haiku_resend.__name__}, {stale_wait.__name__}',
    cells={c.CELL_ID: 1},
    what='As v3, from the first request: a Luna reply cut short is sent again at most twice; Luna requests that offer '
         'tools carry tool_choice auto; a Haiku request answered 500, 502, 503 or 529 is booked failed and sent again at '
         'most three times; a container lease that finds the memory reading stale but still this session\'s waits up '
         'to 30 seconds for a fresh one.',
    why='v3 (rsi_ladder_v3_20261113) is the frozen flow; the B line sends requests the same way.')
SCREEN = dict(
    date='2026-11-19', package=f'{c.HERE.name}, {FIRST_BATCH}, {BLINE_PACKAGE}, writer_concrete_v2_20261115',
    cells={c.CELL_ID: 1},
    what='A screen block: one round group of eight attempts, no exams (the B line\'s block with one part); the '
         'writer\'s check counts numbers or exact code and paths; the preflight checks this task\'s image and grades '
         'its untouched container twice (both 0). The cell, the gates and the round\'s caps are the first batch\'s.',
    why='The first batch took two tasks and the formal round needs three '
        '(task_screen_bline_v2_result_v1_20261118); the user answered 跑第二批吧 on 2026-11-19.')
EFFORT_NONE = dict(
    date='2026-11-19', package=c.HERE.name, cells={c.CELL_ID: 1},
    what='The Actor runs at reasoning effort none: in this cell\'s process "none" joins '
         'rsi_original_v1_20261109.protocol.EFFORTS (low to max), which the Luna client and the leg\'s effort gate '
         'check against. The writer stays at high and the Checker at Haiku high.',
    why='pytorch-model-cli was at the ceiling at low in the first batch (10 of 11 right without a note), so it is '
        'screened one effort lower. luna_effort_none_probe_v1_20261119: the provider takes the effort, echoes it '
        'and calls an offered tool at it.')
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
    """v2's freeze check with one lock file per cell: LOCK.<cell>.json matches the protocol, the packages are
    committed, Haiku's ceiling for this round holds, the cell has something to run."""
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
stale_wait.adopt()
base.verify_package = verify_package
pilot_preflight.run = preflight.run
pilot_runtime.create_clients = create_clients
fixes.FIXES = fixes.FIXES + (V3_SENDING, SCREEN) + ((EFFORT_NONE,) if c.CELL['effort'] == c.NEW_EFFORT else ())
PACKAGES = tuple(x for x in v2.PACKAGES if x != c.HERE.name) + (
    v2.__package__, cut_short.__name__, auto.__name__, haiku_resend.__name__, stale_wait.__name__, BLINE_PACKAGE,
    'writer_concrete_v2_20261115', FIRST_BATCH, c.HERE.name)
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

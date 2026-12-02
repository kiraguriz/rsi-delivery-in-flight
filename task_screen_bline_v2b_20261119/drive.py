"""Run this batch's cells one after another, in the order of rule.CANDIDATES: for each, the round's room (budget.py),
--check, launch, then wait for its runner to exit. Stops at the first leg that does not end cleanly (a FAILURE.json, a
terminal failure, a cleanup that did not pass, or a leg that did not reach the cell's last block) and leaves its
scene as it is. Reads no score.

    python -m task_screen_bline_v2b_20261119.drive [cell[:leg] ...]

A cell is named with a leg only to go on after a leg that stopped (the cell's next block; no block is run again).
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import budget, rule

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WAIT_SECONDS = 30
LEG_DEADLINE_SECONDS = (budget.CELL_WORK_HOURS + 1) * 3600


def say(*parts):
    print(time.strftime('%m/%d %H:%M:%S'), *parts, flush=True)


def env(cell, leg):
    out = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_'))}
    return dict(out, BLINE_CELL=cell, LADDER_LEG=str(leg), PYTHONDONTWRITEBYTECODE='1')


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def read(path):
    return json.loads(Path(path).read_text()) if Path(path).exists() else None


def ended(run):
    """How a leg ended, from its own records: clean (no failure, cleanup passed) and whether the cell's last block
    was run."""
    terminal, cleanup = read(run / 'TERMINAL.json'), read(run / 'CLEANUP.json')
    clean = (terminal is not None and terminal.get('failure') is None and not (run / 'FAILURE.json').exists()
             and cleanup is not None and cleanup.get('passed') is True)
    result = (terminal or {}).get('result') or {}
    return dict(clean=clean, last_block_run=result.get('next_block') == rule.BLOCKS + 1 and not result.get('not_started'),
                failure=(terminal or {}).get('failure'), cleanup_passed=(cleanup or {}).get('passed'),
                blocks=len(result.get('blocks') or []))


def leg(cell, number=1):
    run = budget.OUT_ROOT / rule.run_id(cell, number)
    short = budget.room(budget.round_use(), budget.cell_limits(cell))
    if short:
        say(cell, 'not started: the round\'s caps would not hold this cell\'s limits:', ', '.join(short))
        return False
    module = __package__ + '.runner'
    check = subprocess.run([sys.executable, '-B', '-m', module, '--check'], cwd=ROOT, env=env(cell, number),
                           capture_output=True, text=True)
    if check.returncode:
        say(cell, 'check failed', check.stderr[-2000:])
        return False
    say(cell, 'check', json.dumps(json.loads(check.stdout).get('leg_limits'), ensure_ascii=False))
    launched = subprocess.run([sys.executable, '-B', '-m', __package__ + '.launch', '--authorization',
                               str(HERE / f'AUTHORIZATION.{cell}.json')], cwd=ROOT, env=env(cell, number),
                              capture_output=True, text=True)
    if launched.returncode:
        say(cell, 'launch failed', launched.stderr[-2000:])
        return False
    pid = int(launched.stdout.split()[-1])
    say(cell, 'launched', pid, run)
    started = time.time()
    while alive(pid):
        if time.time() - started > LEG_DEADLINE_SECONDS:
            say(cell, 'still running past the driver deadline; the driver stops waiting', pid)
            return False
        time.sleep(WAIT_SECONDS)
    how = ended(run)
    ok = how['clean'] and how['last_block_run']
    say(cell, 'ended', 'clean' if ok else 'NOT clean', f'{(time.time() - started) / 60:.0f} min',
        json.dumps(how, ensure_ascii=False))
    return ok


def main(named):
    for cell, number in named:
        if not leg(cell, number):
            say('stopped at', cell)
            return 1
    say('all screen cells ran:', ', '.join(cell for cell, _ in named))
    return 0


def parse(args):
    named = []
    for arg in args or rule.CELLS:
        cell, _, number = arg.partition(':')
        if cell not in rule.CELLS:
            raise SystemExit('Not a screen cell: ' + cell)
        named.append((cell, int(number or 1)))
    return named


if __name__ == '__main__':
    raise SystemExit(main(parse(sys.argv[1:])))

"""Run unstarted cells in the frozen order, or the explicitly named cell[:leg] list."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

from . import budget, launch, plan


def ended(run, cell):
    terminal_path, cleanup_path = run / 'TERMINAL.json', run / 'CLEANUP.json'
    terminal = json.loads(terminal_path.read_text()) if terminal_path.is_file() else {}
    cleanup = json.loads(cleanup_path.read_text()) if cleanup_path.is_file() else {}
    result = terminal.get('result') or {}
    # A group with an attempt that ended on an unknown request is not whole, but the leg itself ended cleanly: the
    # group is reported as it is and the remaining cells still run (k1-mh on 2026-11-25: one attempt's Luna stream
    # broke four times in a row and the attempt ended unscored).
    return dict(clean=bool(terminal) and terminal.get('failure') is None and not (run / 'FAILURE.json').exists()
                and cleanup.get('passed') is True and not terminal.get('cleanup_errors'),
                last_block_run=result.get('next_block') == len(plan.schedule(cell)) + 1 and not result.get('not_started'),
                failure=terminal.get('failure'), cleanup_passed=cleanup.get('passed'),
                blocks=len(result.get('blocks') or []))


def parse(args):
    if not args:
        return [(cell, 1) for cell in plan.DRIVE_ORDER if not plan.runs(cell, budget.OUT_ROOT)]
    named = []
    for arg in args:
        cell, sep, suffix = arg.partition(':')
        if cell not in plan.POINTS or (sep and (not suffix.isascii() or not suffix.isdecimal() or int(suffix) < 1)):
            raise SystemExit('Invalid comparison cell or leg: ' + arg)
        plan.require_runnable(cell)
        named.append((cell, int(suffix) if sep else 1))
    if len({c for c, n in named}) != len(named):
        raise SystemExit('Each cell runs once in this list')
    return named


def say(message):
    print(datetime.now(timezone.utc).isoformat(timespec='seconds'), message, flush=True)


def leg(cell, number):
    plan.require_runnable(cell)
    check = [sys.executable, '-B', '-m', __package__ + '.runner', '--check']
    checked = subprocess.run(check, cwd=launch.HERE.parent, env=launch.environment(cell, number),
                             stdout=subprocess.PIPE, text=True)
    if checked.returncode:
        say(f'{cell} leg {number} check failed (exit {checked.returncode})')
        return False
    limits = json.loads(checked.stdout)['leg_limits']
    say(f'{cell} leg {number} leg_limits={json.dumps(limits, sort_keys=True)}')
    process = launch.start(cell, number, launch.HERE / f'AUTHORIZATION.{cell}.json')
    say(f'{cell} leg {number} launched, pid {process.pid}')
    status = process.wait()
    outcome = ended(budget.OUT_ROOT / plan.run_id(cell, number), cell)
    say(f'{cell} leg {number} ended, exit {status}, {outcome}')
    return status == 0 and outcome['clean'] and outcome['last_block_run']


def main(named):
    for cell, number in named:
        if not leg(cell, number):
            print(f'Stopped at {cell}:{number}', file=sys.stderr)
            return 1
    return 0


if __name__ == '__main__':
    if 'CLINE_CELL' in os.environ:
        plan.require_runnable(os.environ['CLINE_CELL'])
    raise SystemExit(main(parse(sys.argv[1:])))

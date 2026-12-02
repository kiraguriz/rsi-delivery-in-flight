"""Run the named selected cells in order. A cell:leg argument resumes at that leg."""
import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

from . import budget, launch, plan


def ended(run, cell):
    terminal_path, cleanup_path = run / 'TERMINAL.json', run / 'CLEANUP.json'
    terminal = json.loads(terminal_path.read_text()) if terminal_path.is_file() else {}
    cleanup = json.loads(cleanup_path.read_text()) if cleanup_path.is_file() else {}
    result = terminal.get('result') or {}
    return dict(clean=bool(terminal) and terminal.get('failure') is None and not (run / 'FAILURE.json').exists()
                and cleanup.get('passed') is True and not terminal.get('cleanup_errors'),
                last_block_run=result.get('next_block') == len(plan.schedule(cell)) + 1 and not result.get('not_started'),
                failure=terminal.get('failure'), cleanup_passed=cleanup.get('passed'),
                blocks=len(result.get('blocks') or []))


def parse(args):
    if not args:
        raise SystemExit('Specify the selected cells in run order: cell[:leg] ...')
    named = []
    for arg in args:
        cell, sep, suffix = arg.partition(':')
        if cell not in plan.POINTS or (sep and (not suffix.isascii() or not suffix.isdecimal() or int(suffix) < 1)):
            raise SystemExit('Invalid formal cell or leg: ' + arg)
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
    raise SystemExit(main(parse(sys.argv[1:])))

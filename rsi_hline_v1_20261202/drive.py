"""Run stage 0, the two-pass screen, or the selected formal units in order."""
import json
import os
import subprocess
import sys

from rsiagent_return_v3.records import utc

from . import budget, launch, plan, records


def cell_limit_stop(terminal):
    if (terminal.get('result') or {}).get('not_started'):
        return 'next block did not fit remaining clock'
    failure = terminal.get('failure') or {}
    detail = failure.get('detail')
    if failure.get('type') == 'BudgetError' and detail in (
            'Original combined deadline reached', 'Combined request/token/cost budget exhausted, including reservations',
            'Cash budget cannot admit this request including in-flight/unknown risk',
            'Request/token budget cannot admit this request'):
        return detail
    if detail in ("The cell's Haiku guard is used up", 'Provider guard is used up'):
        return detail
    return None


def ended(run, cell):
    terminal_path, cleanup_path = run / 'TERMINAL.json', run / 'CLEANUP.json'
    terminal = json.loads(terminal_path.read_text()) if terminal_path.is_file() else {}
    cleanup = json.loads(cleanup_path.read_text()) if cleanup_path.is_file() else {}
    result = terminal.get('result') or {}
    # Process completion is independent of any single attempt's ending or score.
    secured = bool(terminal) and cleanup.get('passed') is True and not terminal.get('cleanup_errors')
    return dict(clean=secured and terminal.get('failure') is None and not (run / 'FAILURE.json').exists(),
                last_block_run=result.get('next_block') == len(plan.schedule(cell)) + 1 and not result.get('not_started'),
                failure=terminal.get('failure'), secured=secured, cleanup_passed=cleanup.get('passed'),
                blocks=len(result.get('blocks') or []), not_started=result.get('not_started'), stop=cell_limit_stop(terminal))


def check_leg(cell, number):
    plan.run_id(cell, number)
    if (plan.HERE/'results'/cell/'UNIT_END.json').exists():
        raise RuntimeError(f'{cell}: UNIT_END.json already closed the cell')
    retries = 0
    for n in range(1, number):
        root = budget.OUT_ROOT / plan.run_id(cell, n)
        result = ended(root, cell)
        if not result['secured']:
            raise RuntimeError('Earlier leg not secured')
        fault = root / 'PREFLIGHT_FAULT.json'
        if fault.exists():
            kind = records.read(fault)['kind']
            if kind != 'retryable':
                raise RuntimeError('Preflight is terminal: '+kind)
            retries += 1
        elif result['stop'] or result['clean'] and result['last_block_run']:
            raise RuntimeError('Earlier leg already closed the cell')
        elif cell.startswith('gs-') and not any((root/'blocks').glob('*/START.json')):
            raise RuntimeError('Earlier failure is not a retryable preflight')
    if retries > plan.PREFLIGHT_RESTARTS:
        raise RuntimeError('Two preflight restarts already used')
    return retries


def run_cell(cell, *, screening=False, start_leg=None):
    from . import screen
    runs = plan.runs(cell, budget.OUT_ROOT)
    if runs != {plan.run_id(cell, n) for n in range(1, len(runs)+1)}:
        raise RuntimeError(f'{cell}: gap in numbered legs')
    number = max(1, len(runs))
    if start_leg is not None:
        if start_leg != len(runs)+1:
            raise RuntimeError(f'{cell}: next unused leg is {len(runs)+1}')
        number = start_leg
    while True:
        retries = check_leg(cell, number)
        root = budget.OUT_ROOT / plan.run_id(cell, number)
        if not root.exists():
            env = launch.environment(cell, number)
            check = subprocess.run([sys.executable, '-B', '-m', __package__+'.runner', '--check'],
                                   cwd=launch.HERE.parent, env=env, capture_output=True, text=True)
            if check.returncode:
                if screening and 'Screen limit:' in check.stderr:
                    raise screen.ScreenLimit(check.stderr.strip().splitlines()[-1])
                if not screening and number == 1 and 'Insufficient round budget:' in check.stderr:
                    records.once(plan.HERE/'results'/cell/'NOT_STARTED.json',
                                 dict(cell=cell, reason=check.stderr.strip().splitlines()[-1]))
                    return
                raise RuntimeError(f'{cell}: check failed: '+check.stderr[-1000:])
            auth = 'screen' if screening else cell
            status_code = launch.start(cell, number, plan.HERE/f'AUTHORIZATION.{auth}.json').wait()
            if status_code and screening and not root.exists():
                hits = screen.current_shortfalls(cell)
                if hits:
                    raise screen.ScreenLimit(', '.join(hits))
        status = ended(root, cell)
        if not status['secured']:
            if screening and (root/'ABANDONED.json').exists():
                return  # An externally secured reboot is classified from its public record.
            raise RuntimeError(f'{cell}: preserve unfinished leg {number}')
        fault = root/'PREFLIGHT_FAULT.json'
        if fault.is_file():
            kind = records.read(fault)['kind']
            if kind == 'retryable' and retries < plan.PREFLIGHT_RESTARTS:
                number += 1
                continue
            if screening or kind in ('false_positive', 'retryable'):
                return
            raise RuntimeError(f'{cell}: unknown preflight fault')
        if screening or status['stop'] or status['clean'] and status['last_block_run']:
            return
        raise RuntimeError(f'{cell}: stopped at leg {number}; preserve scene')


def end_unit(cell, reason):
    if cell not in plan.DRIVE_ORDER or not reason.strip() or len(reason.strip().splitlines()) != 1:
        raise ValueError('Expected a selected formal unit and a single-line reason')
    runs = plan.runs(cell, budget.OUT_ROOT)
    last = len(runs)
    if not last or runs != {plan.run_id(cell, n) for n in range(1, last+1)}:
        raise RuntimeError(f'{cell}: no contiguous set of started legs')
    if not ended(budget.OUT_ROOT/plan.run_id(cell, last), cell)['secured']:
        raise RuntimeError(f'{cell}: last leg not secured')
    return records.once(plan.HERE/'results'/cell/'UNIT_END.json',
                        dict(cell=cell, last_leg=last, reason=reason.strip(), utc=utc()))


def main():
    import argparse
    if 'CLINE_CELL' in os.environ:
        plan.require_runnable(os.environ['CLINE_CELL'])
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--stage0', action='store_true')
    modes.add_argument('--screen', action='store_true')
    modes.add_argument('--end', metavar='CELL')
    parser.add_argument('--reason')
    modes.add_argument('cell_leg', nargs='?', metavar='CELL:LEG')
    args = parser.parse_args()
    if (args.end is None) != (args.reason is None):
        parser.error('--end requires --reason')
    if args.stage0:
        from . import stage0
        return stage0.main()
    if args.screen:
        from . import screen
        return screen.main()
    selection = records.committed(plan.SELECTION)
    plan.configure_formal(selection)
    with records.exclusive(plan.HERE/'results'):
        if args.end is not None:
            return end_unit(args.end, args.reason)
        if args.cell_leg:
            cell, _, leg = args.cell_leg.partition(':')
            if cell not in plan.DRIVE_ORDER or not leg.isascii() or not leg.isdecimal() or int(leg) < 2:
                parser.error('Expected a selected formal CELL:LEG with a continuation leg of at least 2')
            if (plan.HERE/'results'/cell/'NOT_STARTED.json').exists():
                raise RuntimeError(f'{cell}: recorded as not started')
            return run_cell(cell, start_leg=int(leg))
        for cell in plan.DRIVE_ORDER:
            if not any((plan.HERE/'results'/cell/name).exists() for name in ('NOT_STARTED.json', 'UNIT_END.json')):
                run_cell(cell)


if __name__ == '__main__':
    main()

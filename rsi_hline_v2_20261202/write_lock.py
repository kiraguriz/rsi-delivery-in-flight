"""Seal H-line inputs. Each protocol is bound in a fresh interpreter."""
import argparse
import os
import subprocess
import sys
from . import plan, records


def write():
    from . import bind
    c = bind()
    if c.CELL_ID in plan.TRIALS:
        return records.once(c.HERE / f'LOCK.{c.CELL_ID}.json', c.lock())
    stage = records.committed(plan.STAGE0)
    if c.CELL_ID.startswith('h1-'):
        selection = records.committed(c.HERE / 'results' / 'SELECTION.json')
        from . import images
        if selection['environment'][c.CELL['short']] != records.digest(images.directory(c.CELL['short'])/'ENVIRONMENT.json'):
            raise ValueError('Selected environment changed')
        if selection['stage0_sha256'] != records.digest(plan.STAGE0):
            raise ValueError('Selected configurations refer to a different stage 0 record')
    else:
        from . import screen
        step = screen.replay(screen.stage0.snapshot(stage), screen.history())
        if not isinstance(step, screen.Step) or step.cell != c.CELL_ID:
            raise ValueError('Not the next screening group')
    return records.once(c.HERE / f'LOCK.{c.CELL_ID}.json', c.lock())


def child(cell, *args):
    from .launch import environment
    subprocess.run([sys.executable, '-B', '-m', __package__ + '.write_lock', *args],
                   cwd=plan.HERE.parent, env=environment(cell, 1), check=True, stdout=subprocess.DEVNULL)


def main():
    if 'CLINE_CELL' in os.environ:
        plan.require_runnable(os.environ['CLINE_CELL'])
    p = argparse.ArgumentParser()
    cmd = p.add_mutually_exclusive_group()
    cmd.add_argument('--trial', action='store_true')
    cmd.add_argument('--screen', action='store_true')
    cmd.add_argument('--cell', action='store_true')
    cmd.add_argument('--approval', action='store_true', help='Generate a formal approval draft for Claude')
    args = p.parse_args()
    if args.trial:
        for cell in plan.TRIALS:
            if not (plan.HERE / f'LOCK.{cell}.json').exists():
                child(cell, '--cell')
            if not (plan.HERE / f'AUTHORIZATION.{cell}.json').exists():
                child(cell, '--approval')
        return
    if args.screen:
        from . import stage0
        return records.once(plan.STAGE0, stage0.lock())
    if args.cell:
        return write()
    if args.approval:
        from . import bind
        c = bind()
        if c.CELL_ID not in (*plan.TRIALS, *plan.DRIVE_ORDER):
            raise ValueError('Expected a selected formal cell')
        lock = records.read(c.HERE / f'LOCK.{c.CELL_ID}.json')
        if c.CELL_ID not in plan.TRIALS and lock['selection_sha256'] != records.digest(plan.SELECTION):
            raise ValueError('Selection changed')
        limits = dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS)
        fields = (dict(cell_limits=limits) if c.CELL_ID in plan.TRIALS else
                  records.approval_fields(c.CELL_ID, c.HERE/f'LOCK.{c.CELL_ID}.json', limits))
        return records.once(c.HERE / f'AUTHORIZATION.{c.CELL_ID}.json',
                            dict(approved_by_user=False, run_family='rsi-ladder', cell_id=c.CELL_ID,
                                 user_approval_text='',
                                 **fields))
    selection = records.committed(plan.SELECTION)
    plan.configure_formal(selection)
    for cell in plan.DRIVE_ORDER:
        lock = plan.HERE / f'LOCK.{cell}.json'
        if not lock.exists():
            child(cell, '--cell')
        elif records.read(lock)['selection_sha256'] != records.digest(plan.SELECTION):
            raise ValueError('Selection changed')
        if not (plan.HERE / f'AUTHORIZATION.{cell}.json').exists():
            child(cell, '--approval')


if __name__ == '__main__':
    main()

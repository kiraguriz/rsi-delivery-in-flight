"""Start one leg in its own session, preserving the runner log."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from . import budget, plan

HERE = Path(__file__).resolve().parent


def paths(cell, number):
    run = plan.run_id(cell, number)
    return budget.OUT_ROOT / f'launch-{run}.log', budget.OUT_ROOT / f'RUNNER-{run}.pid'


def environment(cell, number):
    plan.run_id(cell, number)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LADDER_', 'BLINE_', 'CLINE_'))}
    return dict(env, CLINE_CELL=cell, LADDER_LEG=str(number), PYTHONDONTWRITEBYTECODE='1')


def start(cell, number, authorization):
    budget.configured(cell)
    log, pid = paths(cell, number)
    args = [sys.executable, '-B', '-m', __package__ + '.runner', '--authorization', str(authorization)]
    budget.OUT_ROOT.mkdir(parents=True, exist_ok=True)
    with log.open('a') as stream:
        process = subprocess.Popen(args, cwd=HERE.parent, env=environment(cell, number), start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
    pid.write_text(str(process.pid))
    return process


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorization', type=Path, required=True)
    args = parser.parse_args()
    cell = os.environ.get('CLINE_CELL', plan.DRIVE_ORDER[0])
    print(start(cell, int(os.environ.get('LADDER_LEG', '1')), args.authorization.resolve()).pid)

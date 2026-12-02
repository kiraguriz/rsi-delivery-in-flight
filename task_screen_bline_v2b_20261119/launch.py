"""Start a screen cell's leg in its own session, as rsi_bline_v1_20261114's launch.py does. The cell is BLINE_CELL and
the leg LADDER_LEG, both inherited by the runner; its log and pid file are named after the run.

    BLINE_CELL=s3-low-pmars LADDER_LEG=1 python -m task_screen_bline_v2b_20261119.launch --authorization <AUTHORIZATION.<cell>.json>
"""
import argparse
import os
import sys

from . import bind

c = bind()                                                    # first: the pilot's protocol runs this cell
from rsi_ladder_v1_20261109 import protocol as p              # noqa: E402


def paths():
    return p.OUT_ROOT / f'launch-{p.RUN_ID}.log', p.OUT_ROOT / f'RUNNER-{p.RUN_ID}.pid'


def main(authorization):
    p.OUT_ROOT.mkdir(parents=True, exist_ok=True)
    log, pid_file = paths()
    command = [sys.executable, '-B', '-m', __package__ + '.runner', '--authorization', authorization]
    if os.fork():
        os._exit(0)
    os.setsid()
    pid = os.fork()
    if pid:
        print(pid, flush=True)
        os._exit(0)
    fd = os.open(log, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    pid_file.write_text(str(os.getpid()))
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    os.execv(sys.executable, command)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorization', required=True)
    main(parser.parse_args().authorization)

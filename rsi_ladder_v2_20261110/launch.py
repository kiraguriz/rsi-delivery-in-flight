"""Start a leg of the cell in its own session, as the pilot's launch.py does. The leg is LADDER_LEG (default 1)."""
import argparse
import os
import sys

from . import protocol as c                                   # first: it sets the cell the pilot's protocol reads
from rsi_ladder_v1_20261109 import protocol as p


def main(authorization):
    p.OUT_ROOT.mkdir(parents=True, exist_ok=True)
    log = p.OUT_ROOT/f'launch{p.ATTEMPT}.log'
    command = [sys.executable, '-B', '-m', __package__+'.runner', '--authorization', authorization]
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
    (p.OUT_ROOT/f'RUNNER{p.ATTEMPT}.pid').write_text(str(os.getpid()))
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    os.execv(sys.executable, command)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorization', required=True)
    main(parser.parse_args().authorization)

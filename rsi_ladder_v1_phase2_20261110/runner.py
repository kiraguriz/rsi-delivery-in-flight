"""The pilot's owner path for this measurement: its runner, unchanged, pointed at block 2's original part.

Importing this module changes, in this process only: the block that runs (protocol.BLOCK), how the original part ends
at a phase (phases.original_part), the Haiku client (cache markers), Phase 2's ceiling, the limits and the clock, the
lock and the package list. Everything else (locks, host admission, VM, preflight, technical gate, exams, grading,
cleanup) is the pilot's code.
"""
import argparse
import json
from pathlib import Path
import subprocess

from . import protocol as c                                   # first: it sets the cell the pilot's protocol reads
from . import phases
from haiku_cache_v1_20261110 import adopt
from rsi_ladder_v1_20261109 import campaign, protocol as p, runner as base, runtime as pilot_runtime
from rsi_original_v1_20261109 import protocol as original

PACKAGES = base.PACKAGES + (c.HAIKU_CACHE, c.HERE.name)
PILOT_CLIENTS = pilot_runtime.create_clients
PILOT_RUN = campaign.run

original.PHASE2_CEILING_SECONDS = c.PHASE2_CEILING_SECONDS
p.LIMITS, p.WORK_SECONDS, p.BLOCK_WORST_SECONDS = dict(c.LIMITS), c.WORK_SECONDS, c.WORST_SECONDS


def lock():
    """The pilot's lock for this cell, these limits and this ceiling, and what the measurement is."""
    return dict(p.lock(), measurement=c.record())


def verify_package():
    """The commit is the freeze: LOCK.json matches the protocol; the pilot's packages, the cache's and this one are
    committed."""
    if p.read(c.HERE / 'LOCK.json') != json.loads(json.dumps(lock())):
        raise RuntimeError('LOCK.json differs from the protocol')

    def git(*args):
        return subprocess.run(['/usr/bin/git', '-C', str(p.ROOT), *args], capture_output=True, text=True,
                              check=True).stdout
    if git('status', '--porcelain', '--', *PACKAGES).strip():
        raise RuntimeError('Packages not committed; the rule must be committed before the first request')
    return git('rev-parse', 'HEAD').strip()


def create_clients(*args, **kwargs):
    """The pilot's clients; the Haiku one sends its generation requests with cache markers."""
    luna, haiku, combined = PILOT_CLIENTS(*args, **kwargs)
    adopt(haiku)
    return luna, haiku, combined


def run(ctx, blocks, parts=p.PARTS, *, fits=lambda block: True):
    """The pilot's run of one block, on this measurement's block."""
    if list(blocks) != [1]:
        raise RuntimeError('This run is one block')
    return PILOT_RUN(ctx, [c.BLOCK], parts, fits=fits)


base.PACKAGES, base.verify_package = PACKAGES, verify_package
pilot_runtime.create_clients = create_clients                 # the runner imports these when it starts
campaign.original_part = phases.original_part
campaign.run = run

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--authorization', type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(base.check(), ensure_ascii=False, indent=2))
    elif args.authorization:
        raise SystemExit(base.main(args.authorization))
    else:
        parser.error('Use --check or --authorization')

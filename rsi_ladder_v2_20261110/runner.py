"""A leg of a cell: the pilot's owner path, unchanged, around this version's blocks.

Importing this module changes, in this process only: which blocks run (run), how the original part ends at a phase
(rsi_ladder_v1_phase2_20261110.phases), the Haiku client (cache markers; a reply that ends at its output cap with
every block closed is a cap cut too), the Luna client (a refused connection is
tried again, a request that ended without a result is sent again; fixes.py), the leg's limits and clock (what the earlier legs left of the cell's), the lock, the approval
check, the package list, and which containers the memory monitor reads as this run's (fixes.py). Everything else (locks, host admission,
VM, preflight, technical gate, the parts of a block, exams, grading, cleanup) is the pilot's code.

A leg ends by itself when every judged comparison of the cell has its pairs, when the next block's worst case no longer fits the clock,
or after the block in which a file named PAUSE appears in its run directory. Launch the next leg with LADDER_LEG.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import time

from . import protocol as c                                   # first: it sets the cell the pilot's protocol reads
from . import cell, fixes
from haiku_cache_v1_20261110 import adopt
from haiku_cap_closed_v1_20261111 import adopt as closed
from original_curriculum_output_v1_20261111 import adopt as original_output
from luna_unsent_retry_v1_20261110 import adopt as patient
from luna_resend_v1_20261111 import adopt as resending
from opus_live_round_v1_20261109 import pressure
from rsi_ladder_v1_20261109 import campaign, protocol as p, runner as base, runtime as pilot_runtime
from rsi_ladder_v1_phase2_20261110 import phases
from rsiagent_return_v3.records import claim, event, utc

PACKAGES = base.PACKAGES + (c.HAIKU_CACHE, c.PHASES, fixes.UNSENT_RETRY, fixes.LEDGER_RELEASE, fixes.RESEND,
                            fixes.CAP_CLOSED, fixes.CURRICULUM_OUTPUT, c.HERE.name)
PILOT_CLIENTS = pilot_runtime.create_clients
CONTAINERS = 'rsi-' + p.RUN_ID + '-'                          # how rsiagent_return_v1.docker_vm names a run's containers
STATE = None


def state():
    """The cell before this leg, read once; the leg's limits and clock come from it."""
    global STATE
    if STATE is None:
        STATE = cell.before()
        p.LIMITS, p.WORK_SECONDS = dict(STATE['limits']), STATE['work_seconds']
    return STATE


def verify_package():
    """The commit is the freeze: LOCK.json matches the protocol; the pilot's packages, the cache's, the phase
    ending's and this one are committed; the cell still has something to run."""
    if p.read(c.HERE / 'LOCK.json') != json.loads(json.dumps(c.lock())):
        raise RuntimeError('LOCK.json differs from the protocol')

    def git(*args):
        return subprocess.run(['/usr/bin/git', '-C', str(p.ROOT), *args], capture_output=True, text=True,
                              check=True).stdout
    if git('status', '--porcelain', '--', *PACKAGES).strip():
        raise RuntimeError('Packages not committed; the rule must be committed before the first request')
    haiku_room(cell.check(state())['limits'])
    return git('rev-parse', 'HEAD').strip()


def haiku_room(limits, path=None):
    """Haiku's overall ceiling cannot be passed inside this leg: what the Haiku ledger already holds (known results
    as booked, everything else at its reservation) plus the leg's whole budget stays under it. Going past the ceiling
    needs the user's own word."""
    with sqlite3.connect(Path(path or p.LEDGERS['haiku']).as_uri() + '?mode=ro', uri=True) as db:
        held = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) FROM calls').fetchone()[0]
    if held + limits['budget_usd'] > c.HAIKU_CEILING_USD:
        raise RuntimeError(f'Haiku holds ${held:.2f}; with this leg\'s budget it could pass its ${c.HAIKU_CEILING_USD:.0f} ceiling')
    return held


def validate_approval(auth, ledger):
    """The approval names the cell and its limits (one approval for all its legs); the ledgers are clean."""
    if (auth.get('approved_by_user') is not True or auth.get('run_family') != 'rsi-ladder'
            or auth.get('cell_id') != c.CELL_ID or not auth.get('user_approval_text')
            or auth.get('cell_limits') != dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS)):
        raise RuntimeError('No approval on file for this cell and its limits')
    for provider, rows in ledger.items():
        if rows['own_calls']:
            raise RuntimeError('Run identity already used; no clock reset')
        for row in rows['unresolved']:
            raise RuntimeError('An open request on the shared ledger; preserve it and review: ' + row['id'])


def create_clients(output, **kwargs):
    """The pilot's clients; the Haiku one sends its generation requests with cache markers, reads a reply that
    ends at its output cap with every block closed as a cap cut, and sends the original's Curriculum with the
    original's own output limit; the Luna one waits and connects again when its
    connection to the local proxy is refused, and sends a request again that ended without a result (fixes.py)."""
    luna, haiku, combined = PILOT_CLIENTS(output, **kwargs)
    adopt(haiku)
    closed(haiku)
    original_output(haiku)
    patient(luna, Path(output) / 'LUNA_UNSENT_RETRIES.jsonl')
    resending(luna, Path(output) / 'LUNA_RESENDS.jsonl')
    return luna, haiku, combined


def run(ctx, blocks, parts=p.PARTS, *, fits=lambda block: True, before=None):
    """The leg's blocks, one after the other from the first block no earlier leg started, until every judged
    comparison of the cell has its pairs (protocol.enough). The pilot's runner passes its own list of blocks; the
    cell's state decides instead."""
    from llm.client import install_transport
    before = before or state()
    root = ctx.runtime.root
    claim(root / 'LEG.json', dict(utc=utc(), cell_id=c.CELL_ID, leg=c.LEG, before=before, pairs_needed=c.PAIRS_STOP,
                                  primary_pairs_count_from_block=c.DEFAULTS_FROM,
                                  blocks_max=c.BLOCKS_MAX, fixes=fixes.of(c.CELL_ID, c.LEG)))
    campaign.prepare(ctx.spec)
    done, not_started = [], []
    whole, block = list(before['whole']), before['next_block']
    pairs = {name: list(before['pairs'].get(name) or []) for name in c.COMPARISONS}
    try:
        with ThreadPoolExecutor(max_workers=16) as pool:
            ctx.pool = pool
            while not c.enough(pairs) and block <= c.BLOCKS_MAX:
                ctx.runtime.guard()
                if (root / 'PAUSE').exists():
                    event(ctx.schedule, 'leg_paused', next_block=block, epoch=time.time())
                    break
                if not fits(block):
                    not_started.append(block)
                    event(ctx.schedule, 'block_not_started', block=block, epoch=time.time(),
                          reason='Its worst case no longer fitted the clock')
                    break
                record = campaign.run_block(ctx, block, parts)
                done.append(record)
                groups = cell.groups_of(root, record)
                if c.whole(record, groups):
                    whole.append(block)
                for name in c.pairs_of(record, groups):
                    pairs[name].append(block)
                event(ctx.schedule, 'cell_progress', block=block, whole=list(whole),
                      pairs={name: list(blocks) for name, blocks in pairs.items()}, epoch=time.time())
                block += 1
    finally:
        install_transport(None)
    return dict(blocks=done, not_started=not_started, whole_blocks=whole, pairs=pairs, next_block=block)


def complete(result):
    """Whether every judged comparison of the cell has its pairs after this leg."""
    return c.enough(result.get('pairs') or {})


def check():
    """Read-only: takes no lock and starts nothing."""
    value = base.check()
    return dict(value, cell_id=c.CELL_ID, leg=c.LEG, before=state(), leg_limits=p.LIMITS, leg_work_seconds=p.WORK_SECONDS,
                haiku_held_usd=round(haiku_room(p.LIMITS), 2))


base.PACKAGES, base.verify_package, base.validate_approval, base.complete = PACKAGES, verify_package, validate_approval, complete
pilot_runtime.create_clients = create_clients                 # the runner imports these when it starts
campaign.original_part = phases.original_part
campaign.run = run
pressure.PREFIX = CONTAINERS                                  # the monitor's Policy reads it at every sample

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--authorization', type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check(), ensure_ascii=False, indent=2))
    elif args.authorization:
        raise SystemExit(base.main(args.authorization))
    else:
        parser.error('Use --check or --authorization')

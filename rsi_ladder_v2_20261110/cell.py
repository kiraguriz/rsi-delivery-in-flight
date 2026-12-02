"""What the earlier legs of the cell left: which blocks were started and which are whole, and how much of the cell's
clock and limits is used. Read-only; opens no score.

A leg that ended has TERMINAL.json (the runner's own ending) or ABANDONED.json (written by the reviewer of a process
that died without one, after the scene was secured: {"elapsed_seconds": ..., "reason": ...}). A later leg starts only
when every earlier one has ended.
"""
import json
import sqlite3
from pathlib import Path

from . import protocol as c
from rsi_ladder_v1_20261109 import protocol as p


def read(path):
    return json.loads(Path(path).read_text())


def groups_of(root, record):
    """{part name: GROUP.json's content} for our parts of a block's record."""
    out = {}
    for name in c.OURS:
        part = (record.get('parts') or {}).get(name)
        path = Path(root) / 'groups' / str((part or {}).get('group')) / 'GROUP.json'
        if part and path.exists():
            out[name] = read(path)
    return out


def blocks_in(root):
    """{block number: its record, or None when the block was started and has no BLOCK.json} of one leg."""
    out = {}
    folder = Path(root) / 'blocks'
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if (path / 'START.json').exists():
            out[int(path.name[1:])] = read(path / 'BLOCK.json') if (path / 'BLOCK.json').exists() else None
    return out


def ended(root):
    """How a leg ended: its elapsed seconds (work and cleanup), or an error if it has not."""
    root = Path(root)
    if (root / 'TERMINAL.json').exists() and (root / 'CLEANUP.json').exists():
        return float(read(root / 'CLEANUP.json')['elapsed_seconds'])
    if (root / 'ABANDONED.json').exists():
        return float(read(root / 'ABANDONED.json')['elapsed_seconds'])
    raise RuntimeError('An earlier leg of the cell has not ended: ' + root.name)


def ledger_use(run_ids, ledgers=None):
    """What these runs hold on the two ledgers, counted as the run's own budget counts it (known results as booked,
    everything else at its reservation)."""
    out = dict(budget_usd=0., max_requests=0, max_tokens=0)
    if not run_ids:
        return out
    marks = ','.join('?' * len(run_ids))
    for path in (ledgers or p.LEDGERS).values():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            n, usd, tokens = db.execute(
                'SELECT COUNT(*),COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0),'
                f'COALESCE(SUM(COALESCE(actual_tokens,reserved_tokens)),0) FROM calls WHERE run_id IN ({marks})',
                tuple(run_ids)).fetchone()
        out['budget_usd'] += usd
        out['max_requests'] += n
        out['max_tokens'] += tokens
    return out


def before(leg=c.LEG, *, roots=None, ledgers=None):
    """The cell before this leg. roots: {leg number: its run directory} (default: the real ones)."""
    roots = roots if roots is not None else {n: c.output(n) for n in range(1, leg)}
    started, whole, seconds, legs = {}, [], 0., []
    pairs = {name: [] for name in c.COMPARISONS}
    for n in sorted(roots):
        root = Path(roots[n])
        if not root.exists():
            raise RuntimeError('Legs run in order; this earlier leg never started: ' + root.name)
        elapsed = ended(root)
        seconds += elapsed
        mine = blocks_in(root)
        for block, record in mine.items():
            if block in started:
                raise RuntimeError(f'Block {block} was started by two legs')
            started[block] = n
            if record is not None:
                groups = groups_of(root, record)
                if c.whole(record, groups):
                    whole.append(block)
                for name in c.pairs_of(record, groups):
                    pairs[name].append(block)
        legs.append(dict(leg=n, run_id=root.name, elapsed_seconds=elapsed, blocks=sorted(mine)))
    used = ledger_use([Path(roots[n]).name for n in sorted(roots)], ledgers)
    left = {k: c.CELL_LIMITS[k] - used[k] for k in c.CELL_LIMITS}
    left['max_requests'], left['max_tokens'] = int(left['max_requests']), int(left['max_tokens'])
    return dict(leg=leg, earlier=legs, started=sorted(started), whole=sorted(whole),
                pairs={name: sorted(blocks) for name, blocks in pairs.items()},
                next_block=max(started, default=0) + 1, used=dict(used, work_seconds=seconds),
                limits=left, work_seconds=int(c.CELL_WORK_SECONDS - seconds))


def check(state):
    """Whether this leg has anything to do and room to do it; raises with the reason otherwise."""
    if c.enough(state['pairs']):
        raise RuntimeError('The cell already has its pairs')
    if state['next_block'] > c.BLOCKS_MAX:
        raise RuntimeError('The cell has started every block it may start')
    if state['work_seconds'] < c.BLOCK_WORST_SECONDS + p.FINAL_MARGIN_SECONDS + 1800:
        raise RuntimeError('The cell\'s clock no longer holds one block')
    if min(state['limits'].values()) <= 0:
        raise RuntimeError('The cell\'s limits are used up')
    return state

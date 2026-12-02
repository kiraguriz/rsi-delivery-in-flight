"""Frozen checker assignments. This module opens no task or runtime files."""
from pathlib import Path

PREFIX = 'rsi-ckcmp1-'
NEW = 'new_only'
NEW_FREE = 'new_only_free'
PARTS = FREE = (NEW_FREE,)
SHORT = {NEW_FREE: 'nx'}
MODE = {'nx': NEW_FREE}
ARMS = {'h': ('haiku', 'high'), 'ml': ('muse', 'low'),
        'mh': ('muse', 'high'), 'mx': ('muse', 'max')}
MUSE_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
# random.Random(2026112500).shuffle(design_rows), frozen before the run.
ORDERS = (('h', 'ml', 'mh', 'mx'), ('ml', 'mx', 'h', 'mh'),
          ('mx', 'mh', 'ml', 'h'), ('mh', 'h', 'mx', 'ml'))
DRIVE_ORDER = tuple(f'k{block}-{arm}' for block, row in enumerate(ORDERS, 1) for arm in row)
POINTS = {f'k{block}-{arm}': dict(task='largest-eigenval', effort='low', kind='compare',
                                  checker=provider, checker_effort=effort, block=block, arm=arm,
                                  ran_in=__package__, seed=2026112500 + 10 * block + index)
          for block in range(1, 5) for index, (arm, (provider, effort)) in enumerate(ARMS.items())}


def require_runnable(cell):
    if cell not in POINTS:
        raise ValueError(f'Unknown comparison cell: {cell}')


def schedule(cell):
    require_runnable(cell)
    return ((NEW_FREE,),)


def run_id(cell, leg=1):
    require_runnable(cell)
    if type(leg) is not int or leg < 1:
        raise ValueError(f'Invalid leg: {leg}')
    return f'{PREFIX}{cell}-{leg}'


def runs(cell, root):
    """Only numbered run directories, excluding admission directories and launch logs."""
    prefix = run_id(cell).rsplit('-', 1)[0] + '-'
    return {p.name for p in Path(root).glob(prefix + '*') if p.is_dir()
            and p.name.removeprefix(prefix).isascii() and p.name.removeprefix(prefix).isdecimal()}

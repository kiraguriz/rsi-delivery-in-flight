"""Frozen D-line assignments. Importing the plan opens no task or runtime files."""
import random
from pathlib import Path

PREFIX = 'rsi-dline1-'
NEW, FINISH = 'new_only', 'on_finish'
PARTS = NEW, FINISH
SHORT = {NEW: 'nw', FINISH: 'of'}
MODE = {short: name for name, short in SHORT.items()}
PAIRS = {'stop': (FINISH, NEW)}

POINTS = {
    'd1-none-kvgrpc': dict(task='kv-store-grpc', effort='none', kind='unused', blocks=8,
                           seed=2026112601, folder='continuous-memory-v1/tasks/kv-store-grpc'),
    'd1-low-chess': dict(task='chess-best-move', effort='low', kind='unused', blocks=8,
                         seed=2026112602, folder='cline-v1-tasks/chess-best-move'),
    'd1-low-eig': dict(task='largest-eigenval', effort='low', kind='seen', blocks=6,
                       seed=2026112603, folder='tb2-screen15-preparation/tasks/largest-eigenval'),
    'd1-medium-lste': dict(task='large-scale-text-editing', effort='medium', kind='seen', blocks=6,
                           seed=2026112604, folder='cline-v1-tasks/large-scale-text-editing'),
}
DRIVE_ORDER = tuple(POINTS)
PREDICTIONS = (
    '四个点合起来，B 每组比 A 多做对，约 1–1.5 次。',
    '看到过差别的两个点各多 1.5–2.5 次。',
    '没比过的两个点差别更小，约 0.5–1 次，原因是来源常常是错的，笔记救不了“交了卷但其实做错”的同伴。Claude 的估计是第二步多半因为精度不够而过不了。',
)


def require_runnable(cell):
    if cell not in POINTS:
        raise ValueError(f'Unknown D-line cell: {cell}')


def schedule(cell):
    require_runnable(cell)
    point = POINTS[cell]
    half = point['blocks'] // 2
    rows = [(NEW, FINISH)] * half + [(FINISH, NEW)] * half
    random.Random(point['seed']).shuffle(rows)
    return tuple(rows)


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

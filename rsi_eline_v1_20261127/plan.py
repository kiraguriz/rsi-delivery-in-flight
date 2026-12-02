"""Frozen E-line assignments; importing the plan does no I/O."""
import random
from pathlib import Path

PREFIX = 'rsi-eline1-'
SPLIT = 'split'
PARTS = (SPLIT,)
SHORT = {SPLIT: 'sp'}
MODE = {'sp': SPLIT}

POINTS = {
    'e1-low-sched': dict(task='llm-inference-batching-scheduler', effort='low', blocks=14, seed=2026112711,
                         folder='nonsecurity-screen2/tasks/llm-inference-batching-scheduler'),
    'e1-low-eig': dict(task='largest-eigenval', effort='low', blocks=14, seed=2026112712,
                       folder='tb2-screen15-preparation/tasks/largest-eigenval'),
    'e1-low-chess': dict(task='chess-best-move', effort='low', blocks=14, seed=2026112713,
                         folder='cline-v1-tasks/chess-best-move'),
}
DRIVE_ORDER = tuple(POINTS)
PREDICTIONS = (
    '三个点合起来：“不送”的同伴做对约 45%–55%，“送”的约 75%–85%，差 0.20–0.35。',
    '各点的差：scheduler 最大（0.30–0.45），largest-eigenval 0.20–0.40，chess-best-move 0.10–0.30。',
    '收尾用的时间：scheduler 和 largest-eigenval 上“送”的更短（0.5–0.8 倍），chess-best-move 上差不多。',
    '写手修补后，没有笔记的组从约六分之一降到十二分之一以下。',
    'Claude 的估计：第一步多半能过（约七成半），第二步一半一半。',
)
SEED_FORMAT = '{seed}/split/{group}'
ASSIGNMENT = ('At note publication, sort registered starts without registered ends by attempt number, shuffle '
              'with Random(seed_label), then draw random() < 0.5 even at even sizes. Deliver to the first half '
              '(rounded up at odd sizes if the coin is true). Later starts receive the note on their first request.')


def number(position):
    return int(position.rsplit('-a', 1)[1].split('-')[0])


def seed_label(cell, group):
    return SEED_FORMAT.format(seed=POINTS[cell]['seed'], group=group)


def draw(cell, group, in_flight):
    rng = random.Random(seed_label(cell, group))
    order = sorted(in_flight, key=number)
    rng.shuffle(order)
    coin = rng.random() < 0.5
    m = len(order) // 2 + int(len(order) % 2 and coin)
    return dict(order=order, coin=coin, deliver=sorted(order[:m], key=number),
                withhold=sorted(order[m:], key=number))


def require_runnable(cell):
    if cell not in POINTS:
        raise ValueError(f'Unknown E-line cell: {cell}')


def schedule(cell):
    require_runnable(cell)
    return (PARTS,) * POINTS[cell]['blocks']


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

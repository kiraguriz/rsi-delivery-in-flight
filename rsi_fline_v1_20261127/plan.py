"""Frozen F-line assignments; importing the plan does no I/O."""
import random
from pathlib import Path

PREFIX = 'rsi-fline1-'
SPLIT = 'split_free'
PARTS = (SPLIT,)
SHORT = {SPLIT: 'sx'}
MODE = {'sx': SPLIT}

WAIT_SECONDS = 60
BARRIER_RULE = dict(wait_seconds=WAIT_SECONDS, deadline='registered_monotonic + wait_seconds',
                    clock='time.monotonic under group.cond', public_deadline='registered_epoch + wait_seconds (wall projection)',
                    release=['note', 'no_note', 'timeout'],
                    late='Timeout is final. Discard late notes and stop before the next writer request.')

POINTS = {
    'f1-low-eig': dict(task='largest-eigenval', effort='low', blocks=20, seed=2026112752,
                       folder='tb2-screen15-preparation/tasks/largest-eigenval'),
    'f1-low-sched': dict(task='llm-inference-batching-scheduler', effort='low', blocks=20, seed=2026112751,
                         folder='nonsecurity-screen2/tasks/llm-inference-batching-scheduler'),
}
DRIVE_ORDER = tuple(POINTS)
PREDICTIONS = (
    '两个点等权：“不送”的同伴做对约 55%–75%，“送”的约 88%–98%，差 0.18–0.35（比 E 线同两点的 0.47 小）。',
    '各点的差：largest-eigenval 0.20–0.40，scheduler 0.15–0.35。',
    '收尾用的时间：scheduler 上“送”的是“不送”的 0.3–0.6 倍，largest-eigenval 上 0.5–0.9 倍（E 线里全部同伴是 1.67 倍、做到一半的同伴是 2.82 倍，这里预测它反过来），两个点几何平均 0.4–0.7 倍。',
    '随机分过的同伴一共 95–115 人；等写手到 60 秒的组不超过 1 个。',
    'Claude 的估计：做对那一项通过约六成半，时间那一项约七成，至少一项通过约八成。真差小于 15 个百分点时这一轮多半测不出来；时间那一项没先过的话，做对要按 0.025 判，把握更小。',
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
        raise ValueError(f'Unknown F-line cell: {cell}')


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

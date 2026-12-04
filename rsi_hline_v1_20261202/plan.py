"""H-line trial and inherited G-line assignments; importing the plan does no I/O."""
import random
from pathlib import Path

PREFIX = 'rsi-hline1-'
SPLIT = 'split_free'
HOLD = 'screen_hold'
PARTS = (SPLIT,)
SHORT = {SPLIT: 'sx', HOLD: 'sh'}
MODE = {v: k for k, v in SHORT.items()}

WAIT_SECONDS = 60
PREFLIGHT_RESTARTS = 2
BARRIER_RULE = dict(wait_seconds=WAIT_SECONDS, deadline='registered_monotonic + wait_seconds',
                    clock='time.monotonic under group.cond', public_deadline='registered_epoch + wait_seconds (wall projection)',
                    release=['note', 'no_note', 'timeout'],
                    late='Timeout is final. Discard late notes and stop before the next writer request.')

HERE = Path(__file__).resolve().parent
STAGE0 = HERE / 'STAGE0.json'
SELECTION = HERE / 'results' / 'SELECTION.json'
CANDIDATES = (
    ('custom-memory-heap-crash', 'cmhc', 1800),
    ('mteb-retrieve', 'mteb', 1800),
    ('extract-moves-from-video', 'emv', 1800),
    ('prove-plus-comm', 'ppc', 900),
    ('caffe-cifar-10', 'caffe', 1200),
    ('cobol-modernization', 'cobol', 900),
    ('hf-model-inference', 'hfmi', 900),
    ('mailman', 'mail', 1800),
    ('adaptive-rejection-sampler', 'ars', 900),
)
EFFORTS = ('none', 'low', 'medium')
SEEDS = (2026112951, 2026112952, 2026112953)
HOLD_ASSIGNMENT = 'Record all registered in-flight peers at publication. Never expose the note to any attempt.'


def point(task, short, seconds, effort, blocks, seed):
    return dict(task=task, short=short, seconds=seconds, effort=effort, blocks=blocks,
                folder='gline-v1-tasks/' + task, seed=seed)


POINTS = {f'gs-{effort}-{short}-{i}': point(task, short, seconds, effort, 1, None)
          for task, short, seconds in CANDIDATES for effort in EFFORTS for i in range(1, 4)}
TRIALS = {}
for effort, offset in [('low', 0), ('high', 2)]:
    for i, (task, short, seconds, folder) in enumerate((
            ('llm-inference-batching-scheduler', 'sched', 1800, 'nonsecurity-screen2/tasks/'),
            ('largest-eigenval', 'eig', 900, 'tb2-screen15-preparation/tasks/')), 1):
        name = f'h0-{effort}-{short}'
        TRIALS[name] = dict(task=task, short=short, seconds=seconds, effort=effort, blocks=1,
                            folder=folder + task, seed=2026120200 + offset + i)
POINTS.update(TRIALS)
DRIVE_ORDER = ()


def configure(selected):
    global DRIVE_ORDER, POINTS
    if len(selected) > 3:
        raise ValueError('Too many selected configurations')
    catalog = {short: (task, short, sec) for task, short, sec in CANDIDATES}
    formal, seen = {}, set()
    for i, row in enumerate(selected):
        task, short, seconds = catalog[row['short']]
        effort = row['effort']
        if task != row['task'] or short in seen or effort not in EFFORTS:
            raise ValueError('Invalid selected configuration')
        seen.add(short)
        if len(selected) >= 2:
            formal[f'g1-{effort}-{short}'] = point(task, short, seconds, effort,
                                                    20 if len(selected) == 3 else 24, SEEDS[i])
    POINTS = {**{c: p for c, p in POINTS.items() if c.startswith('gs-')}, **TRIALS, **formal}
    DRIVE_ORDER = tuple(formal)


def configure_formal(selection):
    count = len(selection['selected'])
    if (selection.get('open_formal') is not True or count not in (2, 3)
            or selection.get('K') != count or selection['M'] < count):
        raise ValueError('Selection does not open a two- or three-configuration formal round')
    configure(selection['selected'])


def task_spec(name):
    from rsi_bline_v1_20261114 import tasks
    for trial in TRIALS.values():
        if trial['task'] == name:
            spec = tasks.task(name)
            if spec['agent_seconds'] != trial['seconds'] or tasks.TASKS[name][0] != trial['folder']:
                raise ValueError('Trial task or clock changed')
            return spec
    task, short, seconds = next(row for row in CANDIDATES if row[0] == name)
    tasks.TASKS[name] = ('gline-v1-tasks/' + name, short, {})
    tasks.SHORT[name] = short
    spec = tasks.task(name)
    meta = spec.get('metadata', {})
    if spec['agent_seconds'] != seconds or any(meta[k]['timeout_sec'] != seconds for k in ('agent','verifier') if k in meta):
        raise ValueError('Unexpected task.toml time limit: ' + name)
    return spec


PREDICTIONS = (
    '**第 0 步**：9 道里 1–3 道不过，最可能是 extract-moves-from-video、custom-memory-heap-crash、mteb-retrieve 里的。',
    '**筛查**：\n   - 两遍合计入选 0–3 个，最可能 1–2 个。\n   - **不到 2 个、第二阶段不开的可能约一半。** Astra 的情景估计是六到七成多，Neon 是四到五成半。',
    '**正式**（开了的话）：\n   - 配置等权，不送的同伴做对约 50%–80%，送的约 80%–97%。\n   - 差 0.10–0.30，比 F 线的 0.38 小，因为这次没有按送达的成绩挑。',
    '**收尾用的时间**（开了的话）：几何平均 0.4–0.8 倍。',
    '**Claude 的主观估计，以第二阶段开了为条件**：\n   - 做对那一项通过约六成。真差 0.15 时把握不到六成，0.10 时约三成。\n   - 时间那一项约六成半。\n   - 至少一项约七成半。\n   - 不加条件的话，至少一项通过约四成。',
)
SEED_FORMAT = '{seed}/split/{group}'
ASSIGNMENT = ('At note publication, sort registered starts without registered ends by attempt number, shuffle '
              'with Random(seed_label), then draw random() < 0.5 even at even sizes. Deliver to the first half '
              '(rounded up at odd sizes if the coin is true). Later starts receive the note on their first request.')


def check_environment():
    import os
    if 'CLINE_CELL' in os.environ:
        require_runnable(os.environ['CLINE_CELL'])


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
    if cell not in POINTS and cell.startswith('g1-') and SELECTION.is_file():
        from . import records
        configure_formal(records.committed(SELECTION))
    if cell not in POINTS:
        raise ValueError(f'Unknown G-line cell: {cell}')


def schedule(cell):
    require_runnable(cell)
    return ((HOLD,),) if cell.startswith('gs-') else (PARTS,) * POINTS[cell]['blocks']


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

"""C-line points, orders and selection criteria. No task files are opened here."""
import random

NEW, FINISH, NEW_FREE, FINISH_FREE = 'new_only', 'on_finish', 'new_only_free', 'on_finish_free'
PARTS = NEW, FINISH, NEW_FREE, FINISH_FREE
SHORT = dict(zip(PARTS, ('nw', 'of', 'nx', 'fx')))
MODE = {s: m for m, s in SHORT.items()}
FREE = (NEW_FREE, FINISH_FREE)
PAIRS = {'free': (FINISH_FREE, NEW_FREE), 'stop': (FINISH, NEW)}
V1_PREFIX = 'rsi-cline1-'
PREFIX = 'rsi-cline2-'
EIG = 'c1-low-eig'
# Task folders are relative to tasks.BASE.
CANDIDATES = (
    ('regex-log', 'relog', 'real-pilot01/tasks/regex-log', 'none'),
    ('large-scale-text-editing', 'lste', 'cline-v1-tasks/large-scale-text-editing', 'medium'),
    ('headless-terminal', 'hterm', 'cline-v1-tasks/headless-terminal', 'none'),
    ('sqlite-with-gcov', 'gcov', 'continuous-memory-v1/tasks/sqlite-with-gcov', 'medium'),
    ('fix-git', 'fixgit', 'continuous-memory-v1/tasks/fix-git', 'none'),
    ('write-compressor', 'wcomp', 'cline-v1-tasks/write-compressor', 'medium'),
    ('kv-store-grpc', 'kvgrpc', 'continuous-memory-v1/tasks/kv-store-grpc', 'none'),
    ('constraints-scheduling', 'constr', 'cline-v1-tasks/constraints-scheduling', 'none'),
    ('modernize-scientific-stack', 'modsci', 'continuous-memory-v1/tasks/modernize-scientific-stack', 'none'),
)
PROBES = [f'cq-{effort}-{short}' for _, short, _, effort in CANDIDATES]
SELECTION = dict(order=PROBES, fixed=EIG, used_before=True, take_first=3, minimum_tasks=2, batch=2,
                 conditions=['clean and eight first scores', 'accepted note', 'at least two no-note-start stops',
                             'source first grade correct', 'checker cost at most 0.25 USD'])
POINTS = {EIG: dict(task='largest-eigenval', effort='low', seed=2026112300, kind='formal',
                    package='rsi_cline_v1_20261123')}
for i, (task, short, _, effort) in enumerate(CANDIDATES, 1):
    for prefix, kind, offset in [('cq', 'probe', 30), ('c2', 'formal', 0)]:
        POINTS[f'{prefix}-{effort}-{short}'] = dict(task=task, effort=effort, seed=2026112400+i+offset, kind=kind)

ORDERS = tuple(tuple(PARTS['ABCD'.index(letter)] for letter in row)
               for row in ('ABDC', 'BCAD', 'CDBA', 'DACB', 'BACD', 'DCAB'))


def schedule(cell):
    point = POINTS[cell]
    if point['kind'] == 'probe':
        return ((NEW,),)
    rows = list(ORDERS)
    random.Random(point['seed']).shuffle(rows)
    return tuple(rows)


def run_id(cell, leg=1):
    if cell not in POINTS or type(leg) is not int or leg < 1:
        raise ValueError(f'Invalid C-line cell or leg: {cell}/{leg}')
    return f'{V1_PREFIX if cell == EIG else PREFIX}{cell}-{leg}'


def require_runnable(cell):
    if cell == EIG:
        raise ValueError(f'{cell} was run by the first C-line package and is for analysis only')

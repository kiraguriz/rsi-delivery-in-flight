"""C-line points, orders and selection criteria. No task files are opened here."""
import random

NEW, FINISH, NEW_FREE, FINISH_FREE = 'new_only', 'on_finish', 'new_only_free', 'on_finish_free'
PARTS = NEW, FINISH, NEW_FREE, FINISH_FREE
SHORT = dict(zip(PARTS, ('nw', 'of', 'nx', 'fx')))
MODE = {s: m for m, s in SHORT.items()}
FREE = (NEW_FREE, FINISH_FREE)
PAIRS = {'free': (FINISH_FREE, NEW_FREE), 'stop': (FINISH, NEW)}
V1_PREFIX = 'rsi-cline1-'
V2_PREFIX = 'rsi-cline2-'
PREFIX = 'rsi-cline3-'
V1 = 'rsi_cline_v1_20261123'
V2 = 'rsi_cline_v2_20261124'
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
                    package=V1, checker='haiku', ran_in=V1)}
for i, (task, short, _, effort) in enumerate(CANDIDATES, 1):
    for prefix, kind, offset in [('cq', 'probe', 30), ('c2', 'formal', 0), ('mq', 'probe', 30), ('m2', 'formal', 0)]:
        muse = prefix.startswith('m')
        POINTS[f'{prefix}-{effort}-{short}'] = dict(task=task, effort=effort, seed=2026112400+i+offset, kind=kind,
            checker='muse' if muse else 'haiku', ran_in=__package__ if muse else V2)

MUSE_PROBES = [cell.replace('cq-', 'mq-', 1) for cell in PROBES]
TRIALS = {'mt-low-eig-a': NEW, 'mt-low-eig-c': NEW_FREE}
for cell in TRIALS:
    POINTS[cell] = dict(task='largest-eigenval', effort='low', seed=POINTS[EIG]['seed'],
                        kind='trial', checker='muse', ran_in=__package__)

ORDERS = tuple(tuple(PARTS['ABCD'.index(letter)] for letter in row)
               for row in ('ABDC', 'BCAD', 'CDBA', 'DACB', 'BACD', 'DCAB'))


def schedule(cell):
    point = POINTS[cell]
    if cell in TRIALS:
        return ((TRIALS[cell],),)
    if point['kind'] == 'probe':
        return ((NEW,),)
    rows = list(ORDERS)
    random.Random(point['seed']).shuffle(rows)
    return tuple(rows)


def run_id(cell, leg=1):
    if cell not in POINTS or type(leg) is not int or leg < 1:
        raise ValueError(f'Invalid C-line cell or leg: {cell}/{leg}')
    prefix = {V1: V1_PREFIX, V2: V2_PREFIX, __package__: PREFIX}[POINTS[cell]['ran_in']]
    return f'{prefix}{cell}-{leg}'


def require_runnable(cell):
    if cell not in POINTS:
        raise ValueError(f'Unknown C-line cell: {cell}')
    if POINTS[cell]['ran_in'] != __package__:
        raise ValueError(f'{cell} belongs to {POINTS[cell]["ran_in"]} and is for analysis only')

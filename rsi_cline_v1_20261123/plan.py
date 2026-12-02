"""C-line points, orders and selection criteria. No task files are opened here."""
import random

NEW, FINISH, NEW_FREE, FINISH_FREE = 'new_only', 'on_finish', 'new_only_free', 'on_finish_free'
PARTS = NEW, FINISH, NEW_FREE, FINISH_FREE
SHORT = dict(zip(PARTS, ('nw', 'of', 'nx', 'fx')))
MODE = {s: m for m, s in SHORT.items()}
FREE = (NEW_FREE, FINISH_FREE)
PAIRS = {'free': (FINISH_FREE, NEW_FREE), 'stop': (FINISH, NEW)}
PREFIX = 'rsi-cline1-'
EIG = 'c1-low-eig'
TRIAL = 'ct-low-eig'
# Relative to tasks.BASE. Fill only the third column after obtaining a missing task.
CANDIDATES = (
    ('regex-log', 'relog', 'real-pilot01/tasks/regex-log'),
    ('kv-store-grpc', 'kvgrpc', 'continuous-memory-v1/tasks/kv-store-grpc'),
    ('query-optimize', 'qopt', 'continuous-memory-v1/tasks/query-optimize'),
    ('sqlite-with-gcov', 'gcov', 'continuous-memory-v1/tasks/sqlite-with-gcov'),
    ('modernize-scientific-stack', 'modsci', 'continuous-memory-v1/tasks/modernize-scientific-stack'),
    ('fix-git', 'fixgit', 'continuous-memory-v1/tasks/fix-git'),
    ('chess-best-move', 'chess', 'cline-v1-tasks/chess-best-move'),
    ('constraints-scheduling', 'constr', 'cline-v1-tasks/constraints-scheduling'),
    ('gcode-to-text', 'gcode', 'cline-v1-tasks/gcode-to-text'),
    ('headless-terminal', 'hterm', 'cline-v1-tasks/headless-terminal'),
    ('large-scale-text-editing', 'lste', 'cline-v1-tasks/large-scale-text-editing'),
    ('write-compressor', 'wcomp', 'cline-v1-tasks/write-compressor'),
)
PROBES = ['cp-low-' + short for _, short, _ in CANDIDATES]
SELECTION = dict(order=PROBES, fixed=EIG, used_before=True, take_first=3, minimum_tasks=2,
                 conditions=['clean and eight first scores', 'accepted note', 'at least two no-note-start stops',
                             'source first grade correct', 'checker cost at most 0.25 USD'])
POINTS = {EIG: dict(task='largest-eigenval', effort='low', seed=2026112300, kind='formal'),
          TRIAL: dict(task='largest-eigenval', effort='low', seed=2026112399, kind='trial')}
for i, (task, short, _) in enumerate(CANDIDATES, 1):
    for prefix, kind, offset in [('cp', 'probe', 30), ('c1', 'formal', 0)]:
        POINTS[f'{prefix}-low-{short}'] = dict(task=task, effort='low', seed=2026112300+i+offset, kind=kind)

ORDERS = tuple(tuple(PARTS['ABCD'.index(letter)] for letter in row)
               for row in ('ABDC', 'BCAD', 'CDBA', 'DACB', 'BACD', 'DCAB'))


def schedule(cell):
    point = POINTS[cell]
    if point['kind'] == 'probe':
        return ((NEW,),)
    if point['kind'] == 'trial':
        return ((NEW_FREE,),)
    rows = list(ORDERS)
    random.Random(point['seed']).shuffle(rows)
    return tuple(rows)


def run_id(cell, leg=1):
    if cell not in POINTS or type(leg) is not int or leg < 1:
        raise ValueError(f'Invalid C-line cell or leg: {cell}/{leg}')
    return f'{PREFIX}{cell}-{leg}'

"""The B line's screen, second batch: which further candidate points enter the formal round. Written and committed
before this batch's first model request; nothing here changes after a result of this batch is seen.

Why a second batch. The first batch (task_screen_bline_v2_20261118; its result is
task_screen_bline_v2_result_v1_20261118) took two tasks, FIRST_TAKEN, and its rule starts the formal round only with
three. The user was told and answered on 2026-11-19: 跑第二批吧 (to three points named to them: tune-mjcf at medium,
build-pmars at low, pytorch-model-cli at none; the gates and the cell unchanged).

What is the first batch's, unchanged (imported from its rule.py): the cell (three blocks, each one round group of
eight attempts: four without a note, then four that start with the block's note), the four gates and their numbers,
one effort a task, TASKS_MAX tasks at most over both batches, TASKS_MIN to start the formal round, and that a cell
that breaks is reported as it stands with no block run again and none added.

What is this batch's:
  the candidates. The 11/07 screen (opus_effort_screen_v1_20261106, four attempts a point without a note) left three
      points between 25% and 75% that the first batch did not run: tune-mjcf at medium (3/4), build-pmars at low
      (2/4) and qemu-startup at low (2/4). qemu-startup is left out: its container is set at 4G of memory (it boots
      a virtual machine inside), and the layout here is 2G a container, four at once in an 8 GiB VM on a 16 GB
      machine. pytorch-model-cli was at the ceiling at low in
      the first batch (10/11 right without a note), so it is run one effort lower, at none, an effort no run of ours
      has used (luna_effort_none_probe_v1_20261119: the provider takes it, echoes it and calls a tool at it).
  the order they are taken in. The first batch's two taken tasks stand. Then this batch's points in the order of
      CANDIDATES: the two tasks no earlier round of ours has run on first (build-pmars, then pytorch-model-cli at
      the effort that is new), tune-mjcf (USED_BEFORE) last. With TASKS_MAX of four, at most two of the three are
      taken. No point of this batch is on a task the first batch took.
  the decision. The formal round starts when the first batch's two and this batch's taken points are at least
      TASKS_MIN tasks, that is when at least one point of this batch is eligible. With none, it does not start: the
      screen is reported and the user is told.

Reported for every candidate, whatever the gates say, as in the first batch. A screen attempt is never pooled into a
judgment.
"""
from task_screen_bline_v2_20261118 import rule as first

FIRST_TAKEN = (                                  # the first batch's SELECTION.json, in its order
    ('s2-medium-eig', 'largest-eigenval', 'medium'),
    ('s2-high-sparql', 'sparql-university', 'high'),
)
CANDIDATES = (                                   # (cell, task, Actor effort), in the order they are taken
    ('s3-low-pmars', 'build-pmars', 'low'),
    ('s3-none-ptcli', 'pytorch-model-cli', 'none'),
    ('s3-medium-mjcf', 'tune-mjcf', 'medium'),
)
CELLS = tuple(cell for cell, _, _ in CANDIDATES)
SHORT = dict(first.SHORT, **{'build-pmars': 'pmars'})
USED_BEFORE = first.USED_BEFORE
BLOCKS, GROUP_ATTEMPTS, WAVE = first.BLOCKS, first.GROUP_ATTEMPTS, first.WAVE
TASKS_MAX, TASKS_MIN = first.TASKS_MAX, first.TASKS_MIN
gates, eligible = first.gates, first.eligible
RULE = dict(
    cell=first.RULE['cell'], gates=first.RULE['gates'],
    first_batch=dict(package='task_screen_bline_v2_20261118', taken=[list(c) for c in FIRST_TAKEN],
                     stands='its selection is not read again and not changed'),
    order=[list(c) for c in CANDIDATES], one_effort_a_task=True, tasks_max=TASKS_MAX, tasks_min=TASKS_MIN,
    taken_from_this_batch_at_most=TASKS_MAX - len(FIRST_TAKEN),
    fewer='with fewer tasks than tasks_min over both batches (no point of this batch eligible) the formal round '
          'does not start; the screen is reported and the user told',
    used_before=USED_BEFORE,
    broken=first.RULE['broken'], pooled=first.RULE['pooled'])


def run_id(cell, leg=1):
    task, effort = next((t, e) for c, t, e in CANDIDATES if c == cell)
    return f'rsi-bscreen-{effort}-{SHORT[task]}{leg}'


def choose(results):
    """results: {cell: counts} of this batch. The cells taken from it, in order, the tasks of both batches, and
    whether the formal round starts."""
    taken, tasks = [], {task for _, task, _ in FIRST_TAKEN}
    for cell, task, _ in CANDIDATES:
        if (len(FIRST_TAKEN) + len(taken) < TASKS_MAX and task not in tasks and cell in results
                and eligible(results[cell])):
            taken.append(cell)
            tasks.add(task)
    every = [cell for cell, _, _ in FIRST_TAKEN] + taken
    task_of = {cell: task for cell, task, _ in FIRST_TAKEN + CANDIDATES}
    return dict(taken=taken, first_batch=[cell for cell, _, _ in FIRST_TAKEN], all_taken=every,
                formal_round=len(every) >= TASKS_MIN, used_before=[c for c in every if task_of[c] in USED_BEFORE])

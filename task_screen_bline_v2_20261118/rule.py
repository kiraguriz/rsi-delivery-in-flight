"""The B line's screen: which candidate points enter the formal round (rsi_bline_design_v2_20261118/FINAL_PLAN.zh-CN.md,
step 0). Written and committed before the screen's first model request; nothing here changes after a result is seen.

Seven candidate points (a task at one Actor effort), in the order they are taken. Each runs as one screen cell
(protocol.py): three blocks, each one ordinary round group of our framework on the task. A round group is eight
attempts: the first wave of four starts without a note; when all four have ended, the writer turns the first of them
that ended done into the note, and the second wave of four starts with it. The stop tool, the Verifier (Haiku high),
the writer (Luna high, checked by writer_concrete_v2_20261115) and every fix are those of every practice group. The
native grader decides what is right.

A point is eligible when all four gates hold:
  1. of its 12 first-wave attempts at least 10 are graded, and of the graded at least 3 are right and at least 3
     wrong (with all 12 graded: 3 to 9 right);
  2. of its graded first-wave attempts that ended done, at least half are right (with none this holds);
  3. in at least 2 of its 3 blocks the writer gave a note that passed its check;
  4. at least 6 graded second-wave attempts started with their block's note, and the share of them that are right is
     not below the share of the graded first-wave attempts that are right.
The second half of gate 4 is Claude's. The reviewer (GPT 6.2 Astra) agreed to its first half and holds that how much
a note helps is to be reported, not gated on (rsi_bline_design_v2_20261118/DEBATE_RECORD.zh-CN.md). It only keeps
out a point whose notes visibly do not help; it is no evidence that notes help.

Points are taken in the order of CANDIDATES. A task is taken at one effort only (its first eligible point). At most
TASKS_MAX tasks are taken. With fewer than TASKS_MIN the formal round does not start: the screen is reported and the
user is told.

Reported for every candidate, whatever the gates say: each gate's numbers, how much the note raised the share right
and shortened the attempts, and per block whether the attempt that became the source was right. A screen attempt is
never pooled into a judgment. Two tasks were used before (USED_BEFORE): if one is taken it is marked, and the formal
round is also reported without it.

A cell that breaks is reported as it stands. Its three blocks are all it gets: a block that broke is not run again,
a leg that stopped is followed by the cell's next block, and the gates read what there is.
"""

CANDIDATES = (                                   # (cell, task, Actor effort), in the order they are taken
    ('s2-low-mjcf', 'tune-mjcf', 'low'),
    ('s2-low-ptcli', 'pytorch-model-cli', 'low'),
    ('s2-medium-eig', 'largest-eigenval', 'medium'),
    ('s2-medium-cfi', 'code-from-image', 'medium'),
    ('s2-low-eig', 'largest-eigenval', 'low'),
    ('s2-low-gitmb', 'git-multibranch', 'low'),
    ('s2-high-sparql', 'sparql-university', 'high'),
)
CELLS = tuple(cell for cell, _, _ in CANDIDATES)
SHORT = {'tune-mjcf': 'mjcf', 'pytorch-model-cli': 'ptcli', 'largest-eigenval': 'eig', 'code-from-image': 'cfi',
         'git-multibranch': 'gitmb', 'sparql-university': 'sparql'}
USED_BEFORE = {'tune-mjcf': 'an earlier round on delayed delivery ran on it',
               'sparql-university': 'the writer\'s check was widened on it (writer_concrete_v2_20261115)'}
BLOCKS = 3
GROUP_ATTEMPTS = 8
WAVE = 4                                         # attempts 1-4 of a group are its first wave, 5-8 its second
GRADED_MIN = 10                                  # of the 12 first-wave attempts
RIGHT_MIN = 3
WRONG_MIN = 3
DONE_RIGHT_SHARE_MIN = .5
NOTE_BLOCKS_MIN = 2
WITH_NOTE_MIN = 6
TASKS_MAX = 4
TASKS_MIN = 3
RULE = dict(
    cell='three blocks, each one round group of eight attempts: four without a note, then four that start with the '
         'block\'s note when the writer gave one',
    gates={
        '1': f'of the 12 first-wave attempts at least {GRADED_MIN} graded; of the graded at least {RIGHT_MIN} right '
             f'and at least {WRONG_MIN} wrong',
        '2': f'of the graded first-wave attempts that ended done, at least {DONE_RIGHT_SHARE_MIN:.0%} right '
             '(holds with none)',
        '3': f'a note that passed the writer\'s check in at least {NOTE_BLOCKS_MIN} of the 3 blocks',
        '4': f'at least {WITH_NOTE_MIN} graded second-wave attempts that started with the note, and their share '
             'right not below the graded first-wave attempts\' share right'},
    order=[list(c) for c in CANDIDATES], one_effort_a_task=True, tasks_max=TASKS_MAX, tasks_min=TASKS_MIN,
    fewer='with fewer tasks than tasks_min the formal round does not start; the screen is reported and the user told',
    used_before=USED_BEFORE,
    broken='a cell that breaks is reported as it stands; no block is run again and none is added',
    pooled='never: a screen attempt is in no judgment')


def run_id(cell, leg=1):
    task, effort = next((t, e) for c, t, e in CANDIDATES if c == cell)
    return f'rsi-bscreen-{effort}-{SHORT[task]}{leg}'


def gates(result):
    """result: first = dict(graded, right, done, done_right) over the first-wave attempts (done: graded ones that
    ended done); note_blocks = blocks whose group has a note; with_note = dict(graded, right) over the second-wave
    attempts that started with the note. Returns {gate: bool}."""
    first, noted = result['first'], result['with_note']
    wrong = first['graded'] - first['right']
    return {
        '1': first['graded'] >= GRADED_MIN and first['right'] >= RIGHT_MIN and wrong >= WRONG_MIN,
        '2': first['done_right'] >= DONE_RIGHT_SHARE_MIN * first['done'],
        '3': result['note_blocks'] >= NOTE_BLOCKS_MIN,
        '4': (noted['graded'] >= WITH_NOTE_MIN and first['graded'] > 0
              and noted['right'] * first['graded'] >= first['right'] * noted['graded']),
    }


def eligible(result):
    return all(gates(result).values())


def choose(results):
    """results: {cell: counts}. The cells taken, in order, and whether the formal round starts."""
    taken, tasks = [], set()
    for cell, task, _ in CANDIDATES:
        if len(taken) < TASKS_MAX and task not in tasks and cell in results and eligible(results[cell]):
            taken.append(cell)
            tasks.add(task)
    return dict(taken=taken, formal_round=len(taken) >= TASKS_MIN,
                used_before=[c for c in taken if next(t for x, t, _ in CANDIDATES if x == c) in USED_BEFORE])

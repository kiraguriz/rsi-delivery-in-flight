"""A cell of the screen's second batch: one candidate task at one Actor effort, three blocks, each one round group of
eight attempts; no original, no exams, no comparison (rule.py holds what the batch decides and how).

It is the first batch's protocol (task_screen_bline_v2_20261118.protocol) with this batch's candidates, written again
here because that package's cells are fixed: rsi_ladder_v2_20261110's runner and cell run it (this package's __init__
binds their 'protocol' to this module), and rsi_ladder_v1_20261109's protocol, imported with the scheduler as a
stand-in, is set to this cell (rebind_pilot). The task table, the groups without exams and the preflight are
rsi_bline_v1_20261114's (tasks, modes, preflight), unchanged.

Two things join in this process only (no earlier file is touched):
  build-pmars joins the task table (adopt_tasks), with its folder as the 11/07 screen used it;
  for the cell at none, 'none' joins the list of Actor efforts (adopt_effort). rsi_original_v1_20261109 lists low to
      max; nothing else in the chain depends on the list (no table is keyed by effort). The Actor's requests then
      carry reasoning effort none; the writer stays at high and the Checker is Haiku high, as in every cell. A cell
      at another effort runs with the list as it was.
"""
import dataclasses
import os
from pathlib import Path

from rsi_bline_v1_20261114 import tasks
from . import budget, rule

HERE = Path(__file__).resolve().parent
OUT_ROOT = budget.OUT_ROOT
# Its folder as opus_effort_screen_v1_20261106 used it on 2026-11-07 (2/4 right at low, 4/4 at medium, no note)
BUILD_PMARS = ('nonsecurity-screen2/tasks/build-pmars', rule.SHORT['build-pmars'], dict(low='2/4', medium='4/4'))
NEW_EFFORT = 'none'


def adopt_tasks():
    """build-pmars joins rsi_bline_v1_20261114's task table in this process (its file is not touched); tasks.task
    still checks it against the shared exclusion list and the machine layout."""
    tasks.TASKS.setdefault('build-pmars', BUILD_PMARS)
    tasks.SHORT.setdefault('build-pmars', BUILD_PMARS[1])


adopt_tasks()
# The round's caps and a cell's own guard are budget.py's (set before the batch's first request).
ROUND_CAPS, HAIKU_BEFORE_USD = budget.ROUND_CAPS, budget.HAIKU_BEFORE_USD
CELLS = {cell: dict(task=task, effort=effort, seed=2026111900 + n, work_hours=budget.CELL_WORK_HOURS,
                    limits=budget.cell_limits(cell))
         for n, (cell, task, effort) in enumerate(rule.CANDIDATES, 1)}
CELL_ID = os.environ.get('BLINE_CELL', rule.CELLS[0])
LEG = int(os.environ.get('LADDER_LEG', '1'))
if CELL_ID not in CELLS or LEG < 1:
    raise ValueError('Not a cell or a leg of the screen\'s second batch')
CELL = CELLS[CELL_ID]
SCREEN = True
SPEC = tasks.task(CELL['task'])
PARTS = ('round',)
OURS = PARTS
GROUP_ATTEMPTS = rule.GROUP_ATTEMPTS
WAVES = GROUP_ATTEMPTS // rule.WAVE              # two: four at once
BLOCKS = BLOCKS_MAX = rule.BLOCKS
DEFAULTS_FROM = 1
SEED = CELL['seed']
CELL_WORK_SECONDS = CELL['work_hours'] * 3600
CELL_LIMITS = dict(CELL['limits'])
# One block, worst case: its waves of attempts at the task's limit plus the stop-tool overrun and grading, and the
# writer.
BLOCK_WORST_SECONDS = WAVES * (SPEC['agent_seconds'] + 600) + 300
UNKNOWN_POSITIONS_MAX = 24
DOCKER_POSITIONS_MAX = 4
HAIKU_CACHE = 'haiku_cache_v1_20261110'
HAIKU_CEILING_USD = round(HAIKU_BEFORE_USD + ROUND_CAPS['haiku_usd'], 2)   # under the overall $100
PHASES = 'rsi_ladder_v1_phase2_20261110'         # named by v2's package list; no original runs here
REVERSE = {CELL['task']: {'empty': 'true'}}      # the task's container as it starts: the grader must give 0


def attempt_of(leg):
    return leg


def run_id(leg=LEG):
    return rule.run_id(CELL_ID, attempt_of(leg))


def output(leg=LEG):
    return OUT_ROOT / run_id(leg)


# ---- the pilot's protocol, with this cell --------------------------------------------------------------------------
_STAND_IN = dict(LADDER_TASK='llm-inference-batching-scheduler', LADDER_EFFORT=CELL['effort'],
                 LADDER_BLOCKS=str(BLOCKS), LADDER_PARTS='on_finish,round', LADDER_ATTEMPT=str(attempt_of(LEG)))
for _name, _value in _STAND_IN.items():
    if os.environ.setdefault(_name, _value) != _value:
        raise RuntimeError('This process is one leg of one screen cell; unset ' + _name)

from rsi_original_v1_20261109 import protocol as original     # noqa: E402


def adopt_effort():
    """For the cell at none: 'none' joins the original's list of Actor efforts in this process."""
    if CELL['effort'] == NEW_EFFORT and NEW_EFFORT not in original.EFFORTS:
        original.EFFORTS = (NEW_EFFORT,) + tuple(original.EFFORTS)
    return original.effort_check(CELL['effort'])


adopt_effort()                                                # before the pilot's protocol checks the stand-in
from rsi_ladder_v1_20261109 import protocol as pilot          # noqa: E402  (reads the stand-in from the environment)


@dataclasses.dataclass(frozen=True)
class Cell(pilot.Cell):
    @property
    def run_id(self):
        return run_id(self.attempt)


def rebind_pilot():
    """The pilot's cell and everything it derived from it, set to this cell."""
    cell = Cell(task=CELL['task'], effort=CELL['effort'], blocks=BLOCKS, parts=PARTS, attempt=attempt_of(LEG))
    pilot.CELL, pilot.ATTEMPT, pilot.RUN_ID = cell, cell.attempt, cell.run_id
    pilot.OUT_ROOT = OUT_ROOT
    pilot.OUTPUT, pilot.ADMISSION_ROOT = OUT_ROOT / cell.run_id, OUT_ROOT / (cell.run_id + '-admission')
    pilot.TASKS, pilot.REVERSE, pilot.PILOT = (cell.task,), REVERSE, False
    pilot.SHORT = dict(pilot.SHORT, **tasks.SHORT)
    pilot.task = lambda name=None: tasks.task(name or cell.task)
    pilot.SEED, pilot.BLOCK_WORST_SECONDS = SEED, BLOCK_WORST_SECONDS
    pilot.UNKNOWN_POSITIONS_MAX, pilot.DOCKER_POSITIONS_MAX = UNKNOWN_POSITIONS_MAX, DOCKER_POSITIONS_MAX
    pilot.ours.GROUP_ATTEMPTS = GROUP_ATTEMPTS


rebind_pilot()
import writer_concrete_v2_20261115 as writer_concrete         # noqa: E402
writer_concrete.activate()                                    # the writer's check of the formal round

# ---- whole blocks; a screen cell compares nothing -------------------------------------------------------------------
SCORED = ('completed', 'interrupted_known')
COMPARISONS = {}
PAIRS_STOP = {}


def clean(name, part, group=None):
    """A group ran to its end with its practice fully known: all its attempts scored, no unknown writer request."""
    if part is None:
        return False
    states = list((part.get('attempts') or {}).values())
    writer = (group or {}).get('writer') or {}
    return (len(states) == pilot.ours.GROUP_ATTEMPTS and all(s in SCORED for s in states)
            and writer.get('state') != 'unknown')


def whole(record, groups):
    parts = record.get('parts') or {}
    return set(parts) == set(PARTS) and all(clean(name, parts[name], groups.get(name)) for name in PARTS)


def pairs_of(record, groups):
    return []


def counted(name, blocks):
    return list(blocks)


def enough(pairs):
    """A screen cell has no comparison: it runs its blocks and stops at blocks_max."""
    return False


def lock():
    """What is fixed before the cell's first model request; LOCK.<cell>.json is this, committed with the package."""
    from rsi_bline_v1_20261114 import modes
    modes.adopt()
    first = pilot.lock()
    return dict(
        {k: first[k] for k in ('ours', 'machine', 'ceilings', 'provider_seed_sent', 'scores')},
        schema='rsi-bline-screen/2b-lock', written_before_any_model_request=True, cell_id=CELL_ID, kind='screen',
        purpose='A cell of the screen\'s second batch: three blocks, each one round group of eight attempts on one '
                'task at one Actor effort (four without a note, then four that start with the block\'s note), run as '
                'the first batch\'s cells were. rule.py decides from this batch\'s three cells, with the first '
                'batch\'s two taken tasks standing, which points enter the formal round.',
        cell=dict(task=CELL['task'], effort=CELL['effort'], blocks=BLOCKS, blocks_max=BLOCKS_MAX, parts=list(PARTS),
                  first_run=run_id(1), seed=SEED, agent_seconds=SPEC['agent_seconds'], image=SPEC['image']),
        actor_efforts=dict(listed=list(original.EFFORTS),
                           note='none joins the list only in the process of the cell at none (adopt_effort)'),
        block=dict(order=[list(PARTS) for _ in range(BLOCKS_MAX)], group_attempts=GROUP_ATTEMPTS, waves=WAVES,
                   exams='none: a screen block is practice only'),
        rule=rule.RULE,
        whole=f'A block is whole when its group has {GROUP_ATTEMPTS} scored attempts and no unknown writer request. A '
              'block that is not whole is reported as it stands; nothing is added for it.',
        stopping='The cell starts blocks 1 to blocks_max and stops after the last, or earlier only when its clock or '
                 'limits no longer hold a block.',
        resent_requests='As v3: a Luna request sent and ended without a result is booked failed and sent again (at most '
                        'three times, once after a cut at its deadline); a Luna reply cut short is sent again at most '
                        'twice; a Haiku request answered 500, 502, 503 or 529 is booked failed and sent again at most '
                        'three times. Every one is counted and reported.',
        judgment='None: a screen cell is never pooled into a judgment of the B line; rule.py applies its own rule once, '
                 'after every cell\'s public record is locked',
        tool_choice='auto, as v3', writer_check=writer_concrete.RULE,
        haiku_cache=HAIKU_CACHE, haiku_ceiling_usd=HAIKU_CEILING_USD, round_caps=ROUND_CAPS,
        limits=dict(CELL_LIMITS, of='the cell, over all its legs'), work_seconds=CELL_WORK_SECONDS,
        block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS)

"""The selected cell as seen by the shared ladder runner and its public review."""
import dataclasses
import os
from pathlib import Path

import writer_concrete_v2_20261115 as writer_concrete
from rsi_bline_v1_20261114 import tasks
from . import budget, judgment, plan

HERE = Path(__file__).resolve().parent
CELL_ID = os.environ.get('BLINE_CELL', next(iter(plan.POINTS)))
if CELL_ID not in plan.POINTS:
    raise ValueError(f'Unknown BLINE_CELL {CELL_ID!r}. Choose one of {", ".join(plan.POINTS)}')
try:
    LEG = int(os.environ.get('LADDER_LEG', '1'))
except ValueError:
    raise ValueError('LADDER_LEG must be a positive integer starting at 1') from None
if LEG < 1:
    raise ValueError('LADDER_LEG must be a positive integer starting at 1')
CELL = plan.POINTS[CELL_ID]
OUT_ROOT = budget.OUT_ROOT
BLOCKS = BLOCKS_MAX = plan.BLOCKS
PARTS = OURS = plan.PARTS
GROUP_ATTEMPTS = 8
SEED = CELL['seed']
SCHEDULE = plan.schedule(SEED)
CELL_LIMITS = budget.CELL_LIMITS[CELL_ID]
CELL_WORK_SECONDS = int(budget.CELL_WORK_HOURS[CELL_ID] * 3600)
CELL_HAIKU_USD = budget.CELL_HAIKU_USD[CELL_ID]
HAIKU_CEILING_USD = budget.HAIKU_CEILING_USD
HAIKU_CACHE = 'haiku_cache_v1_20261110'
PHASES = 'rsi_ladder_v1_phase2_20261110'
DEFAULTS_FROM = 1
COMPARISONS = judgment.COMPARISONS
PAIRS_STOP = {}  # comparisons do not decide when to stop

# As in the screen, the B-line task accessor checks exclusions before opening public task files.
tasks.TASKS.setdefault('git-multibranch', ('continuous-memory-v2-live4/tasks/git-multibranch', 'gitmb',
                                           dict(low='2/3', medium='4/4')))
tasks.SHORT.setdefault('git-multibranch', 'gitmb')
# The second batch's new task, with the folder task_screen_bline_v2b_20261119.protocol.BUILD_PMARS gives it (that module
# binds a screen cell at import, so the entry is repeated here).
tasks.TASKS.setdefault('build-pmars', ('nonsecurity-screen2/tasks/build-pmars', 'pmars', dict(low='2/4', medium='4/4')))
tasks.SHORT.setdefault('build-pmars', 'pmars')
SPEC = tasks.task(CELL['task'])
REVERSE = {CELL['task']: {'empty': 'true'}}
# Three pairs of parallel waves, eight serial attempts, one writer allowance per group.
BLOCK_WORST_SECONDS = (3 * 2 + GROUP_ATTEMPTS) * (SPEC['agent_seconds'] + 600) + 4 * 300


def order(block):
    if not 1 <= block <= BLOCKS:
        raise ValueError(f'Block outside the fixed schedule: {block}')
    return SCHEDULE[block - 1]


def run_id(leg=LEG):
    return plan.run_id(CELL_ID, leg)


def output(leg=LEG):
    return OUT_ROOT / run_id(leg)


stand_in = dict(LADDER_TASK='llm-inference-batching-scheduler', LADDER_EFFORT=CELL['effort'],
                LADDER_BLOCKS=str(BLOCKS), LADDER_PARTS='on_finish,round', LADDER_ATTEMPT=str(LEG))
for key, value in stand_in.items():
    if os.environ.setdefault(key, value) != value:
        raise RuntimeError('This process is bound to another leg: ' + key)

from rsi_original_v1_20261109 import protocol as original

NEW_EFFORT = 'none'
# As in the second batch (adopt_effort): 'none' joins the Actor efforts only in the process of a cell at none.
if CELL['effort'] == NEW_EFFORT and NEW_EFFORT not in original.EFFORTS:
    original.EFFORTS = (NEW_EFFORT,) + tuple(original.EFFORTS)
original.effort_check(CELL['effort'])

from rsi_ladder_v1_20261109 import protocol as pilot


@dataclasses.dataclass(frozen=True)
class Cell(pilot.Cell):
    @property
    def run_id(self):
        return run_id(self.attempt)


def rebind_pilot():
    cell = Cell(CELL['task'], CELL['effort'], BLOCKS, PARTS, LEG)
    pilot.CELL, pilot.ATTEMPT, pilot.RUN_ID = cell, LEG, cell.run_id
    pilot.OUT_ROOT, pilot.OUTPUT = OUT_ROOT, output()
    pilot.ADMISSION_ROOT = OUT_ROOT / (cell.run_id + '-admission')
    pilot.TASKS, pilot.REVERSE, pilot.PILOT = (cell.task,), REVERSE, False
    pilot.PARTS = PARTS  # the ladder captures this as campaign.run's default
    pilot.SHORT = dict(pilot.SHORT, **tasks.SHORT)
    pilot.task = lambda name=None: tasks.task(name or cell.task)
    pilot.SEED, pilot.BLOCK_WORST_SECONDS = SEED, BLOCK_WORST_SECONDS
    pilot.UNKNOWN_POSITIONS_MAX, pilot.DOCKER_POSITIONS_MAX = 24, 4
    pilot.ours.GROUP_ATTEMPTS = GROUP_ATTEMPTS


rebind_pilot()
writer_concrete.activate()


def clean(name, part, group=None):
    if not part or not group or (group.get('mode') or {}).get('name') != name:
        return False
    states = part.get('attempts') or {}
    expected = {f"{group['group']}-a{k}" for k in range(1, GROUP_ATTEMPTS + 1)}
    writer = group.get('writer') or {}
    return (set(states) == expected and all(s in ('completed', 'interrupted_known') for s in states.values())
            and writer.get('state') not in ('error', 'unknown'))


def whole(record, groups):
    planned = order(record['block'])
    parts = record.get('parts') or {}
    return (tuple(record.get('order') or ()) == planned and set(parts) == set(planned)
            and all(clean(name, parts[name], groups.get(name)) for name in planned))


def pairs_of(record, groups):
    parts = record.get('parts') or {}
    ok = {name for name in order(record['block']) if clean(name, parts.get(name), groups.get(name))}
    return [name for name, pair in COMPARISONS.items() if ok.issuperset(pair)]


def counted(name, blocks):
    return list(blocks)


def enough(pairs):
    return False


def lock():
    from . import modes
    modes.adopt()
    first = pilot.lock()
    first['ours']['modes'] = {m: first['ours']['modes'][m] for m in PARTS}
    first['ours']['slots_by_mode'] = {m: 1 if m == plan.SERIAL else pilot.ours.GROUP_SLOTS for m in PARTS}
    return dict(schema='rsi-bline/2-lock', written_before_any_model_request=True, cell_id=CELL_ID,
                kind='development' if CELL['dev'] else 'formal',
                cell=dict(CELL, blocks=BLOCKS, blocks_max=BLOCKS, parts=list(PARTS), first_run=run_id(1),
                          agent_seconds=SPEC['agent_seconds'], image=SPEC['image']),
                block=dict(order=list(map(list, SCHEDULE)), group_attempts=GROUP_ATTEMPTS, exams='none',
                           assignment='Uniform shuffle of the eight fixed orders with the cell seed',
                           sequential='One active Actor, wait for its end and its writer before the next start'),
                comparisons=COMPARISONS, stopping='Eight started blocks across all legs. No replacement.',
                judgment=judgment.RULE,
                purpose='Compare immediate delivery to active peers with delivery only to later starts, '
                        'over eight attempts on the same task with identical refill scheduling.',
                resent_requests='Luna upstream errors before output and broken streams: at most three resends; '
                                'deadline: one. Report gateway 504 without a stream separately. '
                                'Known incomplete Luna replies and Haiku output-cap cuts: at most two resends. Haiku 500/502/503/529: '
                                'at most three resends. Retain failed reservations and elapsed time. '
                                'Other unresolved Haiku requests stay unknown.',
                faults='Report broken blocks without replacement. Stop on a new fault, apply the smallest repair '
                       'preserving attempt conditions, and continue at the next block. Report any change to '
                       'delivery, accounting or stopping conditions as a separate version.',
                whole='A whole block has all scheduled groups clean. A pair requires only its own two clean groups, '
                      'even if the block ended early. Cross-check group cleanliness in finished blocks.',
                writer_check=writer_concrete.RULE, haiku_cache=HAIKU_CACHE, tool_choice='auto',
                limits=dict(CELL_LIMITS), work_seconds=CELL_WORK_SECONDS, round_caps=budget.ROUND_CAPS,
                haiku_guard_usd=CELL_HAIKU_USD,
                budget_pending=min(CELL_LIMITS.values()) <= 0 or CELL_WORK_SECONDS <= 0 or CELL_HAIKU_USD <= 0,
                actor_efforts=list(original.EFFORTS),
                unknown_haiku='Ends only the attempt that sent it (haiku_unknown.py), as an unknown Luna request.',
                block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS,
                haiku_ceiling_usd=HAIKU_CEILING_USD,
                **{k: first[k] for k in ('machine', 'ours', 'scores', 'provider_seed_sent', 'ceilings')})

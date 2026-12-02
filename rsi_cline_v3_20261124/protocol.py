"""The selected cell as seen by the shared ladder runner and its public review."""
import dataclasses
import os
from pathlib import Path

import writer_concrete_v2_20261115 as writer_concrete
from rsi_bline_v1_20261114 import tasks
from . import budget, judgment, plan

HERE = Path(__file__).resolve().parent
CELL_ID = os.environ.get('CLINE_CELL', plan.MUSE_PROBES[0])
plan.require_runnable(CELL_ID)
try:
    LEG = int(os.environ.get('LADDER_LEG', '1'))
except ValueError:
    raise ValueError('LADDER_LEG must be a positive integer starting at 1') from None
if LEG < 1:
    raise ValueError('LADDER_LEG must be a positive integer starting at 1')
CELL = plan.POINTS[CELL_ID]
OUT_ROOT = budget.OUT_ROOT
SCHEDULE = plan.schedule(CELL_ID)
BLOCKS = BLOCKS_MAX = len(SCHEDULE)
PARTS = OURS = plan.PARTS if CELL['kind'] == 'formal' else SCHEDULE[0]
GROUP_ATTEMPTS = 8
SEED = CELL['seed']
CELL_LIMITS = budget.CELL_LIMITS[CELL_ID]
CELL_CLOCK_SECONDS = int(budget.CELL_WORK_HOURS[CELL_ID] * 3600)
CELL_MUSE_USD = budget.CELL_MUSE_USD[CELL_ID]
CHECKER = budget.CHECKER
HAIKU_CACHE = 'haiku_cache_v1_20261110'
PHASES = 'rsi_ladder_v1_phase2_20261110'
DEFAULTS_FROM = 1
COMPARISONS = plan.PAIRS if CELL['kind'] == 'formal' else {}
PAIRS_STOP = {}  # comparisons do not decide when to stop

for name, short, folder, _ in plan.CANDIDATES:
    if folder:
        tasks.TASKS.setdefault(name, (folder, short, {}))
        tasks.SHORT.setdefault(name, short)
    elif CELL['task'] == name:
        raise ValueError(f'{CELL_ID}: fill the task folder for {name} in plan.CANDIDATES before binding')
SPEC = tasks.task(CELL['task'])
REVERSE = {CELL['task']: {'empty': 'true'}}
# Two waves can both reach the full Actor limit; retain the ladder's overhead per wave and writer.
BLOCK_WORST_SECONDS = len(PARTS) * (2 * (SPEC['agent_seconds'] + 600) + 300)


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
if CELL['effort'] == NEW_EFFORT and NEW_EFFORT not in original.EFFORTS:
    # Only in the process of a cell at none, as rsi_bline_v2_20261118.protocol and task_screen_bline_v2b_20261119 did:
    # the original's list names low to max, and the Luna client and the leg's effort gate check against it.
    original.EFFORTS = (NEW_EFFORT,) + tuple(original.EFFORTS)
original.effort_check(CELL['effort'])

from rsi_ladder_v1_20261109 import protocol as pilot

CELL_WORK_SECONDS = max(0, CELL_CLOCK_SECONDS - pilot.CLEANUP_SECONDS)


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
    pilot.LEDGERS = {name: budget.LEDGERS[name] for name in ('luna', 'muse')}
    pilot.HISTORICAL_UNKNOWN_IDS = dict(luna=pilot.HISTORICAL_UNKNOWN_IDS['luna'], muse=None)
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


def partial(root, block):
    """Recover finished pairs after a leg died before BLOCK.json. Only inspect marker names."""
    root = Path(root)
    parts, groups = {}, {}
    for mode in order(block):
        group_id = f'b{block:02d}-{plan.SHORT[mode]}'
        path = root / 'groups' / group_id / 'GROUP.json'
        if not path.is_file():
            continue
        groups[mode] = pilot.read(path)
        states = {}
        for k in range(1, GROUP_ATTEMPTS + 1):
            name = f'{group_id}-a{k}'
            pos = root / 'positions' / name
            if not (pos / 'START.json').is_file():
                continue
            bad = any((pos / (mark + '.json')).is_file() for mark in
                      ('INTERRUPTED_UNKNOWN', 'INTERRUPTED_DOCKER', 'GRADE_FAILED'))
            if bad or not (pos / 'RESULT.json').is_file():
                states[name] = 'unsettled'
            else:
                states[name] = 'interrupted_known' if (pos / 'INTERRUPTED_KNOWN.json').is_file() else 'completed'
        parts[mode] = dict(group=group_id, attempts=states)
    return dict(block=block, parts=parts), groups


def counted(name, blocks):
    return list(blocks)


def enough(pairs):
    return False


def lock():
    from . import modes
    modes.adopt()
    first = pilot.lock()
    first['ours']['modes'] = {m: first['ours']['modes'][m] for m in PARTS}
    first['ours']['slots_by_mode'] = {m: pilot.ours.GROUP_SLOTS for m in PARTS}
    return dict(schema='rsi-cline/3-lock', written_before_any_model_request=True, cell_id=CELL_ID,
                kind=CELL['kind'], checker=CHECKER, selection=plan.SELECTION,
                cell=dict(CELL, blocks=BLOCKS, blocks_max=BLOCKS, parts=list(PARTS), first_run=run_id(1),
                          agent_seconds=SPEC['agent_seconds'], image=SPEC['image']),
                block=dict(order=list(map(list, SCHEDULE)), group_attempts=GROUP_ATTEMPTS, exams='none',
                           assignment='Formal cells shuffle the six fixed orders uniformly with the cell seed',
                           stop_tool={m: m not in plan.FREE for m in PARTS}),
                comparisons=COMPARISONS, stopping=f'{BLOCKS} started blocks across all legs. No replacement.',
                judgment=judgment.RULE,
                purpose={'trial': 'Check the Muse transport and compare checker behavior; excluded from judgments.',
                         'probe': 'Recheck the five probe gates with Muse; excluded from formal judgments.',
                         'formal': 'Compare delivery to active peers with delivery only to later starts.'}[CELL['kind']],
                resent_requests='Luna upstream errors before output and broken streams: at most three resends; '
                                'deadline: one. Report gateway 504 without a stream separately. '
                                'Known incomplete Luna replies and Muse output-cap cuts: at most two resends. '
                                'Retain failed reservations and elapsed time. '
                                'Muse 500/502/503/529: at most three resends, the failed request booked at its '
                                'reservation (user, 2026-11-24, as for Haiku). Other unresolved Muse requests stay '
                                'unknown without resend.',
                faults='Report broken blocks without replacement. Stop on a new fault, apply the smallest repair '
                       'preserving attempt conditions, and continue at the next block. Report any change to '
                       'delivery, accounting or stopping conditions as a separate version.',
                whole='A whole block has all scheduled groups clean. A pair requires only its own two clean groups, '
                      'even if the block ended early. Cross-check group cleanliness in finished blocks.',
                writer_check=writer_concrete.RULE, tool_choice='auto',
                limits=dict(CELL_LIMITS), cell_clock_seconds=CELL_CLOCK_SECONDS, work_seconds=CELL_WORK_SECONDS, round_caps=budget.ROUND_CAPS,
                checker_guard_usd=CELL_MUSE_USD,
                budget_pending=min(CELL_LIMITS.values()) <= 0 or CELL_WORK_SECONDS <= 0 or CELL_MUSE_USD <= 0,
                actor_efforts=list(original.EFFORTS),
                unknown_muse='Ends only the attempt that sent it (muse_unknown.py), as an unknown Luna request.',
                block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS,
                muse_ceiling_usd=budget.MUSE_CEILING_USD, ceilings='Luna unlimited; Muse $140 overall',
                **{k: first[k] for k in ('machine', 'ours', 'scores', 'provider_seed_sent')})

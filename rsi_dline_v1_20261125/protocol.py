"""The selected cell as seen by the shared ladder runner and its public review."""
import dataclasses
import os
from pathlib import Path

import writer_concrete_v3_20261124 as writer_concrete
from rsi_bline_v1_20261114 import tasks
from . import budget, judgment, plan

HERE = Path(__file__).resolve().parent
CELL_ID = os.environ.get('CLINE_CELL', plan.DRIVE_ORDER[0])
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
PARTS = OURS = plan.PARTS
GROUP_ATTEMPTS = 8
SEED = CELL['seed']
CELL_LIMITS = budget.CELL_LIMITS[CELL_ID]
CELL_HAIKU_USD = budget.CELL_HAIKU_USD[CELL_ID]
HAIKU_CEILING_USD = budget.HAIKU_CEILING_USD
HAIKU_CACHE = 'haiku_cache_v1_20261110'
PHASES = 'rsi_ladder_v1_phase2_20261110'
DEFAULTS_FROM = 1
COMPARISONS = plan.PAIRS
PAIRS_STOP = {}  # comparisons do not decide when to stop

short = CELL_ID.rsplit('-', 1)[1]
tasks.TASKS[CELL['task']] = (CELL['folder'], short, {})
tasks.SHORT[CELL['task']] = short
SPEC = tasks.task(CELL['task'])
REVERSE = {CELL['task']: {'empty': 'true'}}
# Two waves can both reach the full Actor limit; retain the ladder's overhead per wave and writer.
BLOCK_WORST_SECONDS = budget.block_seconds(SPEC['agent_seconds'])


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

CELL_WORK_SECONDS = BLOCKS * BLOCK_WORST_SECONDS
CELL_CLOCK_SECONDS = CELL_WORK_SECONDS + pilot.CLEANUP_SECONDS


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
    pilot.LEDGERS = budget.LEDGERS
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


CELL_FIXES = (dict(date='2026-11-25', cells={CELL_ID: 1}, package=HERE.name,
                     what='D-line A/B schedule with the C-line stop tool and verifier cleanup diagnostics.'),)
CELL_FIXES += (dict(date='2026-11-24', cells={CELL_ID: 1}, package='ledger_read_wait_v1_20261124',
                     what='A sqlite connection opened without a wait of its own waits 60 seconds for a busy database '
                          'instead of five. Nothing is retried; no statement, ledger or attempt condition changes.',
                     why="rsi-cline1-c1-low-eig-1 (leg 1 of c1-low-eig) stopped in block 1 on 2026-11-24 at 02:13: the "
                         "read of the run's unsettled requests at the end of position b01-nw-a1 gave up on a busy "
                         "ledger after sqlite's default five seconds ('database is locked'); the ledger's writers wait "
                         "30. The position ended ungraded and the block's last two groups did not start. Block 1 "
                         "stays as it is. No score of the cell had been read."),)
CELL_FIXES += (dict(date='2026-11-24', cells={CELL_ID: 1}, package='writer_concrete_v3_20261124',
                     what='Keep v2 specifics and also compare code spans and paths with backslashes removed from '
                          'the note, source files and task statement.',
                     why='In rsi-cline2-cq-medium-lste-1 group b01-nw, all three writer replies repeated the Vim '
                         'macros but were rejected with only 2 specifics each. The Python program that wrote the '
                         'source Vim script added an extra layer of escaping.'),)

EFFORT_NONE = dict(
    date='2026-11-25', package=HERE.name, cells={CELL_ID: 1},
    what='The Actor runs at reasoning effort none: in this cell\'s process "none" joins '
         'rsi_original_v1_20261109.protocol.EFFORTS (low to max), which the Luna client and the leg\'s effort gate '
         'check against. The writer stays at high and the Checker at Haiku high.',
    why='The D line runs kv-store-grpc at none, the effort of its probe of 2026-11-24 (cq-none-kvgrpc of '
        'rsi_cline_v2_20261124, where this handling comes from). luna_effort_none_probe_v1_20261119 and the cell '
        's3-none-ptcli of task_screen_bline_v2b_20261119 showed that the provider takes the effort, echoes it and '
        'calls tools.')
if CELL['effort'] == NEW_EFFORT:
    CELL_FIXES += (EFFORT_NONE,)


def lock():
    from . import modes
    modes.adopt()
    first = pilot.lock()
    first['ours']['modes'] = {m: first['ours']['modes'][m] for m in PARTS}
    first['ours']['slots_by_mode'] = {m: pilot.ours.GROUP_SLOTS for m in PARTS}
    return dict(schema='rsi-dline/1-lock', written_before_any_model_request=True, cell_id=CELL_ID,
                kind=CELL['kind'], drive_order=list(plan.DRIVE_ORDER), predictions=list(plan.PREDICTIONS),
                cell=dict(CELL, blocks=BLOCKS, blocks_max=BLOCKS, parts=list(PARTS), first_run=run_id(1),
                          agent_seconds=SPEC['agent_seconds'], image=SPEC['image']),
                block=dict(order=list(map(list, SCHEDULE)), group_attempts=GROUP_ATTEMPTS, exams='none',
                           assignment='Shuffle equal counts of AB and BA once with the cell seed',
                           stop_tool=dict.fromkeys(PARTS, True)),
                comparisons=COMPARISONS, stopping=f'{BLOCKS} started blocks across all legs. No replacement.',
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
                limits=dict(CELL_LIMITS), cell_clock_seconds=CELL_CLOCK_SECONDS, work_seconds=CELL_WORK_SECONDS, round_caps=budget.ROUND_CAPS,
                haiku_guard_usd=CELL_HAIKU_USD,
                budget_pending=min(CELL_LIMITS.values()) <= 0 or CELL_WORK_SECONDS <= 0 or CELL_HAIKU_USD <= 0,
                fixes=list(CELL_FIXES), actor_efforts=list(original.EFFORTS),
                unknown_haiku='Ends only the attempt that sent it (haiku_unknown.py), as an unknown Luna request.',
                block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS,
                haiku_ceiling_usd=HAIKU_CEILING_USD,
                haiku_profile_sha256=pilot.sha(budget.HAIKU_CONFIG),
                ceilings=f"Haiku profile ${budget.HAIKU_BUDGET['ceiling_usd']:g}, D-line ledger ceiling ${HAIKU_CEILING_USD:g}",
                **{k: first[k] for k in ('machine', 'ours', 'scores', 'provider_seed_sent')})

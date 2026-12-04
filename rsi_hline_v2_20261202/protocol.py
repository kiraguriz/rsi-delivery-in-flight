"""The selected cell as seen by the shared ladder runner and its public review."""
import dataclasses
import os
from pathlib import Path

import writer_concrete_v3_20261124 as writer_concrete
from rsi_bline_v1_20261114 import tasks
from . import budget, judgment, plan

HERE = Path(__file__).resolve().parent
CELL_ID = os.environ.get('CLINE_CELL', 'h0-low-sched-2')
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
PARTS = OURS = SCHEDULE[0]
GROUP_ATTEMPTS = 8
SEED = CELL['seed']  # The screen has no assignment seed.
CELL_LIMITS = budget.cell_limits(CELL_ID)
CELL_HAIKU_USD = budget.haiku_cap(CELL_ID)
HAIKU_CEILING_USD = budget.HAIKU_CEILING_USD
HAIKU_CACHE = 'haiku_cache_v1_20261110'
PHASES = 'rsi_ladder_v1_phase2_20261110'
DEFAULTS_FROM = 1
COMPARISONS = {}
PAIRS_STOP = {}  # comparisons do not decide when to stop

SPEC = plan.task_spec(CELL['task'])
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

if CELL['effort'] == 'none' and 'none' not in original.EFFORTS:
    original.EFFORTS = ('none', *original.EFFORTS)
original.effort_check(CELL['effort'])

from rsi_ladder_v1_20261109 import protocol as pilot

CELL_WORK_SECONDS = budget.work_seconds(CELL_ID)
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
    pilot.HISTORICAL_UNKNOWN_IDS = {'haiku': pilot.HISTORICAL_UNKNOWN_IDS['haiku'], 'muse': None}
    pilot.TASKS, pilot.REVERSE, pilot.PILOT = (cell.task,), REVERSE, False
    pilot.PARTS = PARTS  # the ladder captures this as campaign.run's default
    pilot.SHORT = dict(pilot.SHORT, **tasks.SHORT)
    pilot.task = lambda name=None: tasks.task(name or cell.task)
    pilot.SEED, pilot.BLOCK_WORST_SECONDS = SEED, BLOCK_WORST_SECONDS
    pilot.UNKNOWN_POSITIONS_MAX, pilot.DOCKER_POSITIONS_MAX = plan.UNKNOWN_POSITIONS_MAX, 4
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
    # Compatibility with the shared ladder loop. G-line has no paired groups.
    return []


def partial(root, block):
    """Recover public group states after a leg died before BLOCK.json. Only inspect marker names."""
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


CELL_FIXES = (dict(date='2026-11-27', cells={CELL_ID: 1}, package=HERE.name,
                     what='An empty writer note is a rejected reply. Ask again within the same three-reply limit.'),)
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

CELL_FIXES += (dict(date='2026-11-26', cells={CELL_ID: 1}, package='task_limit_stall_v1_20261126',
                    what='Apply the D-line memory monitor rule for stalls caused by an owned container at its limit.',
                    why='Retain the D-line repair from the first leg of every G-line cell.'),)

CELL_FIXES += (
    dict(date='2026-11-27', cells={CELL_ID: 1}, package=HERE.name,
         what='Actors have only program and done, with the full native Messages history.'),
    dict(date='2026-11-27', cells={CELL_ID: 1}, package=HERE.name,
         what='Hold refills at source registration until publication, writer completion or the 60-second deadline. '
              'Discard late notes.'),
)


def lock():
    from . import modes
    modes.adopt()
    first = pilot.lock()
    first['ours']['modes'] = {m: first['ours']['modes'][m] for m in PARTS}
    first['ours']['slots_by_mode'] = {m: pilot.ours.GROUP_SLOTS for m in PARTS}
    first['ours']['stop_tool'] = dict.fromkeys(PARTS, False)
    from .records import digest
    trial = CELL_ID in plan.TRIALS
    from . import images, records
    folder = images.directory(CELL['short'])
    if not trial:
        ready = records.read(folder/'ENVIRONMENT.json')
        if (ready['status'] != 'pass' or ready['image_sha256'] != digest(folder/'IMAGE.json')
                or ready['lock_sha256'] != digest(plan.STAGE0) or ready['task'] != CELL['task']):
            raise ValueError('Task environment has not passed with this image')
        first['machine']['image'] = records.read(folder/'IMAGE.json')['id']
    return dict(stage0_sha256=None if trial else digest(plan.STAGE0),
                environment_sha256=None if trial else digest(folder/'ENVIRONMENT.json'),
                image_lock=None if trial else records.read(folder/'IMAGE.json'),
                pool_sha256=digest(plan.POOL), group_requests=budget.GROUP_REQUESTS,
                group_tokens=budget.GROUP_TOKENS, group_provider_usd=budget.GROUP_USD,
                local_count='known blocks; final cached UTF-8 JSON <= min(input_hard_cap,context_window-output_cap)//2',

                selection_sha256=digest(HERE / 'results' / 'SELECTION.json') if CELL_ID.startswith('h1-') else None,
                screen_caps=None if trial else budget.SCREEN_CAPS, muse_guard_usd=budget.muse_cap(CELL_ID),
                trial_caps=budget.TRIAL_CAPS if trial else None, muse_profile_sha256=budget.MUSE['sha256'],
                muse_ceiling_usd=budget.MUSE_CEILING_USD, model=budget.MUSE['model'],
                actor_provider='muse', writer_provider='muse', checker_provider='haiku', checker_effort='high',
                output_cap=budget.MUSE['max_output_tokens'], input_hard_cap=budget.MUSE['input_hard_cap'],
                context='full history; log skipped compaction', trial_order=list(plan.TRIALS) if trial else None,
                schema='rsi-hline/2-lock', written_before_any_model_request=True, cell_id=CELL_ID,
                drive_order=list(plan.DRIVE_ORDER) if CELL_ID.startswith('h1-') else [],
                split_seeds=[p['seed'] for p in plan.TRIALS.values()] if trial else plan.SEEDS, predictions=[] if trial else list(plan.PREDICTIONS),
                cell=dict(CELL, blocks=BLOCKS, blocks_max=BLOCKS, parts=list(PARTS), first_run=run_id(1),
                          agent_seconds=SPEC['agent_seconds'], image=SPEC['image']),
                block=dict(order=list(map(list, SCHEDULE)), group_attempts=GROUP_ATTEMPTS, exams='none',
                           assignment=plan.HOLD_ASSIGNMENT if PARTS == (plan.HOLD,) else plan.ASSIGNMENT, seed_label_format=plan.SEED_FORMAT,
                           barrier=plan.BARRIER_RULE, stop_tool=dict.fromkeys(PARTS, False)),
                stopping=('One screening group in this cell; at most one infrastructure replacement per task across both passes.'
                          if CELL_ID.startswith('hs-') else f'{BLOCKS} started blocks across all legs. No replacement.'),
                judgment='开发数据，只作描述' if trial else judgment.RULE,
                purpose='开发数据，量出每组用时、请求、token 和花费。' if trial else 'Compare randomized peers in flight at note publication within the same group.',
                resent_requests='Muse: explicit HTTP 500/502/503/529 at most three resends, 429 per client. '
                                'All other ambiguous outcomes end the sending attempt without replay. '
                                'Haiku retains its cache, cap and server-error resend rules.',
                faults='Report broken blocks without replacement. Stop on a new fault, apply the smallest repair '
                       'preserving attempt conditions, and continue at the next block. Report any change to '
                       'delivery, accounting or stopping conditions as a separate version.',
                whole='Public analysis requires a completed group, eight public attempt locks with delivery audits, '
                      'and a reproducible split for every posted note.',
                empty_writer_note='Retry within the original three replies, with the verified-source reminder.',
                writer_check=writer_concrete.RULE, haiku_cache=HAIKU_CACHE, tool_choice='auto',
                limits=dict(CELL_LIMITS), cell_clock_seconds=CELL_CLOCK_SECONDS, work_seconds=CELL_WORK_SECONDS, round_caps=budget.ROUND_CAPS,
                haiku_guard_usd=CELL_HAIKU_USD,
                budget_pending=min(CELL_LIMITS.values()) <= 0 or CELL_WORK_SECONDS <= 0 or CELL_HAIKU_USD <= 0,
                fixes=list(CELL_FIXES), actor_efforts=['low','medium','high','xhigh','max'],
                unknown_haiku='Ends only the attempt that sent it (haiku_unknown.py), with its reservation retained.',
                block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS,
                haiku_ceiling_usd=HAIKU_CEILING_USD,
                haiku_profile_sha256=pilot.sha(budget.HAIKU_CONFIG),
                ceilings=f"Haiku profile ${budget.HAIKU_BUDGET['ceiling_usd']:g}, H-line ledger ceiling ${HAIKU_CEILING_USD:g}",
                **{k: first[k] for k in ('machine', 'ours', 'scores', 'provider_seed_sent')})

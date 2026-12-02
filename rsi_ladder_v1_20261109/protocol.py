"""One cell of the effort ladder: one Terminal-Bench 2 task at one Actor effort, block by block.

A block is one seed. Its parts, each followed by its own exams on the target task:

  none        4 exams without any memory (their success rate is the cell's p)
  original    the original RSIAgent: Phase 1, 4 exams on its memory, Phase 2, 4 exams on the final memory
              (rsi_original_v1_20261109; the comparison uses the final exams, the first ones are reported beside)
  on_finish   our version: a group of 8 attempts at the task, sharing when a peer finishes; 4 exams on the group's note
  live        the same, and before the note peers' rejections and stops are passed on; 4 exams on the note
  round       the ablation: our framework sharing only at the end of a round; 4 exams on the note

Every exam is the original's own evaluation, the same for all parts (rsi_original_v1_20261109.exam); a group that
produced no note is examined without memory. 'none' runs first; the other parts follow in an order that rotates
with the block. Nothing here reads a score.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path

from rsi_original_v1_20261109 import protocol as original
from rsi_ours_v1_20261109 import protocol as ours

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/effort-ladder-v1')
PARTS = ('none', 'original', 'on_finish', 'live', 'round')
ROTATED = PARTS[1:]
EXAMS = original.EXAMS                 # 4 per set
EXAM_SLOTS = 4                         # exams of one set run together, started STAGGER_SECONDS apart like attempts
EXAM_KINDS = {'none': 'none', 'phase1': 'phase1', 'phase2': 'phase2',
              'on_finish': ours.MODES['on_finish'].short, 'live': ours.MODES['live'].short,
              'round': ours.MODES['round'].short}
SHORT = {'llm-inference-batching-scheduler': 'sched'}
SEED = 2026110902
UNKNOWN_POSITIONS_MAX = 4              # positions that may end with an unknown Luna request before the run stops
DOCKER_POSITIONS_MAX = 2


@dataclass(frozen=True)
class Cell:
    task: str
    effort: str
    blocks: int
    parts: tuple
    attempt: int = 1

    @property
    def run_id(self):
        return f'rsi-ladder-{self.effort}-{SHORT[self.task]}{self.attempt}'


def cell(env=os.environ):
    """The cell of this process, from LADDER_TASK, LADDER_EFFORT, LADDER_BLOCKS, LADDER_PARTS, LADDER_ATTEMPT."""
    parts = tuple(x for x in env.get('LADDER_PARTS', ','.join(PARTS)).split(',') if x)
    value = Cell(task=env.get('LADDER_TASK', 'llm-inference-batching-scheduler'),
                 effort=original.effort_check(env.get('LADDER_EFFORT', 'low')),
                 blocks=int(env.get('LADDER_BLOCKS', '1')), parts=parts, attempt=int(env.get('LADDER_ATTEMPT', '1')))
    if value.task not in SHORT or value.task not in original.TASKS:
        raise ValueError('Not a task of the ladder: ' + value.task)
    if not parts or any(x not in PARTS for x in parts) or len(set(parts)) != len(parts) or value.blocks < 1:
        raise ValueError('A cell needs known parts and at least one block')
    return value


def order(block, parts=PARTS):
    """The parts of a block in the order they run: 'none' first, the rest rotated by the block's number."""
    turn = (block - 1) % len(ROTATED)
    rotated = ROTATED[turn:] + ROTATED[:turn]
    return tuple(x for x in ('none',) + rotated if x in parts)


def seed_of(*parts):
    return int.from_bytes(hashlib.sha256(':'.join(map(str, parts)).encode()).digest()[:4], 'big') & 0x7fffffff


def block_seed(block):
    return seed_of(SEED, 'block', block)


def exam_rows(block, kind, task, count=EXAMS):
    """One set of exams: kind is none, phase1, phase2 or a mode's short name."""
    if kind not in EXAM_KINDS.values():
        raise ValueError('Not a kind of exam: ' + str(kind))
    return [dict(id=f'b{block:02d}-{kind}-e{k}', kind=kind, block=block, task=task, test=k,
                 seed=seed_of(block_seed(block), 'exam', kind, k)) for k in range(1, count + 1)]


def lane_name(block, phase):
    return f'b{block:02d}-{phase}'


# ---- the machine and the run (opus-live-round1's values unless said otherwise) --------------------------------------
from opus_live_round_v1_20261109 import protocol as live          # noqa: E402

CELL = cell()
ATTEMPT = CELL.attempt
RUN_ID = CELL.run_id
OUTPUT = OUT_ROOT / RUN_ID
ADMISSION_ROOT = OUT_ROOT / (RUN_ID + '-admission')
TASKS = (CELL.task,)
IMAGE = live.IMAGE                      # the scheduler's pinned image id
REVERSE = live.REVERSE                  # wrong candidates the grader must give 0, checked before the first request
VM_CPUS, VM_GIB, MIN_FREE_GIB = live.VM_CPUS, live.VM_GIB, live.MIN_FREE_GIB
START_MIN_AVAILABLE_MIB = live.START_MIN_AVAILABLE_MIB
VERIFIER_OUTPUT_CAP = live.VERIFIER_OUTPUT_CAP
TECHNICAL_GENERATIONS = live.TECHNICAL_GENERATIONS
HOST_ADMISSION_MAX_WAIT = live.HOST_ADMISSION_MAX_WAIT
LEDGERS = live.LEDGERS
HISTORICAL_UNKNOWN_IDS = live.HISTORICAL_UNKNOWN_IDS
GRADE_WINDOW_SECONDS = live.GRADE_WINDOW_SECONDS
EFFORT_GATE = (('effort-gate-actor', 'technical', CELL.effort), ('effort-gate-writer', 'writer', ours.WRITER_EFFORT))
# A first run of a cell is a pilot of one block: it measures how long each part takes and shows whether the original
# and the practice containers run on this machine. How many blocks a cell gets, and the cell's judgments, are fixed
# after it (design: "每格几块在试跑后定"), so only a pilot can be launched from this version of the package.
PILOT = CELL.blocks == 1
LIMITS = dict(budget_usd=10., max_requests=20000, max_tokens=300_000_000)
WORK_SECONDS = 12 * 3600
CLEANUP_SECONDS = 1800
FINAL_MARGIN_SECONDS = 900
BLOCK_WORST_SECONDS = 10 * 3600         # a block starts only if this much of the clock is left


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    import json
    return json.loads(Path(path).read_text())


def task(name=None):
    """The public side of the cell's task (rsi_original_v1_20261109.protocol.task), checked against what the machine
    layout assumes."""
    spec = original.task(name or CELL.task)
    meta = spec['metadata']
    if (spec['agent_seconds'] != 1800 or meta['verifier']['timeout_sec'] != 1800 or meta['environment'].get('cpus') != 1
            or meta['environment']['memory'] != '2G'):
        raise ValueError('Task limits are not what this run assumes: ' + spec['task'])
    return spec


def lock():
    """What is fixed before the first model request; LOCK.json is this, committed with the package."""
    modes = {name: {f: getattr(mode, f) for f in ours.B_FIELDS} for name, mode in ours.MODES.items()}
    return dict(
        schema='rsi-ladder/1-lock', written_before_any_model_request=True, run_id=RUN_ID, pilot=PILOT,
        purpose=('Pilot of one block: how long each part takes on this machine, and whether the original pipeline, '
                 'the practice containers and the exams run for real. Descriptive only; never pooled with a later '
                 'run of the cell.'),
        cell=dict(task=CELL.task, effort=CELL.effort, blocks=CELL.blocks, parts=list(CELL.parts)),
        block=dict(order=[list(order(b, CELL.parts)) for b in range(1, CELL.blocks + 1)], exams_per_set=EXAMS,
                   exam_slots=EXAM_SLOTS, exam='rsi_original_v1_20261109.exam: the original\'s own evaluation, no stop '
                   'tool; the same for every part; a group without a note is examined without memory'),
        original=dict(upstream_commit=original.UPSTREAM_COMMIT, project_budget=original.PROJECT_BUDGET,
                      max_parallel=original.MAX_PARALLEL, actor_turns=original.ACTOR_TURNS,
                      phase2_ceiling_seconds=original.PHASE2_CEILING_SECONDS, providers=original.PROVIDER,
                      haiku_effort=original.HAIKU_EFFORT, inspect_at_time_limit=original.INSPECT_AT_TIME_LIMIT,
                      target_inputs=list(task()['target_inputs']), changes='rsi_original_v1_20261109/CHANGES.zh-CN.md'),
        ours=dict(modes=modes, attempts=ours.GROUP_ATTEMPTS, at_once=ours.GROUP_SLOTS, round=ours.ROUND,
                  stagger_seconds=ours.STAGGER_SECONDS, source=ours.TRIGGER_STATUS, writer_effort=ours.WRITER_EFFORT,
                  writer_system=ours.WRITER_SYSTEM, note_cap=ours.NOTE_CAP, delivery_header=ours.DELIVERY_HEADER,
                  stop_refusal=dict(fraction=ours.STOP_REFUSAL_FRACTION, most=ours.STOP_REFUSALS_MAX),
                  early=dict(kinds=list(ours.EARLY_KINDS), items_per_attempt=ours.EARLY_ITEMS_MAX,
                             chars=ours.EARLY_CHARS, headers=ours.EARLY_HEADERS), note_file=ours.NOTE_FILE),
        endings=dict(known='graded as it stands', unknown=f'unscored, never resent; more than {UNKNOWN_POSITIONS_MAX} '
                     'stop the run', docker=f'unscored; more than {DOCKER_POSITIONS_MAX} stop the run',
                     grading='one at a time, each candidate twice; the first is the native score',
                     original_phase='one of these endings inside a phase ends the block\'s original part there; '
                                    'anything else stops the run'),
        judgments='none in a pilot',
        machine=dict(vm=dict(cpus=VM_CPUS, memory_gib=VM_GIB), image=IMAGE, reverse_check=REVERSE),
        limits=LIMITS, work_seconds=WORK_SECONDS, block_worst_seconds=BLOCK_WORST_SECONDS,
        ceilings='No Luna ceiling (user 2026-11-07); Haiku $100 overall', seed=SEED, provider_seed_sent=False,
        scores='not read by the run; a review locks the public record before any analysis')

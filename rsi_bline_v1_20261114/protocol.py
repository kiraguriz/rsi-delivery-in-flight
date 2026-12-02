"""The B line's cell: one task at one Actor effort, blocks of three groups, no original, no exams (draft, 2026-11-14).

Design: research_plan_v3_20261113/B_LINE_DRAFT.zh-CN.md. A block is three groups of our framework on the same task,
in an order drawn from the block's seed (modes.py): round (rd), on_finish (of) and new_only (nw: the note only for
attempts that start after it). Each group is eight attempts, at most four at once, 40 s between starts, the stop tool,
the writer at high: everything of rsi_ours_v1_20261109 and v3's fixes, unchanged. Nothing is examined: the comparisons
are about practice (time, in-group successes), and practice is all a B-line block runs.

rsi_ladder_v2_20261110's runner and cell run a B-line cell, as they run v3's (this package's __init__ binds their
'protocol' to this module). rsi_ladder_v1_20261109's protocol checks its cell against its own table, which knows the
scheduler only, when it is imported; so it is imported with the scheduler as a stand-in and its cell is then set to
this one (rebind_pilot): the cell, the run id and its folders, the task's public side, the reverse check. Each of
these is a test.

Judgments are not made per cell: every B-line cell is one point, and one analysis over all of them judges once
(analyze.py, written before the first cell). A cell stops after its blocks; nothing is added for a broken block.
"""
import dataclasses
import math
import os
from pathlib import Path

from . import tasks

HERE = Path(__file__).resolve().parent
OUT_ROOT = Path('/Volumes/Apple/ResearchRuntime/bline-v1')
# Candidates from the 11/07 screen (B_LINE_DRAFT). Seeds, blocks and limits are drafts until the design is final.
_LIMITS = dict(budget_usd=20., max_requests=15000, max_tokens=200_000_000)
CELLS = {
    'b1-low-eig': dict(task='largest-eigenval', effort='low', seed=2026111401, work_hours=24, limits=_LIMITS),
    'b1-medium-eig': dict(task='largest-eigenval', effort='medium', seed=2026111402, work_hours=24, limits=_LIMITS),
    'b1-low-mjcf': dict(task='tune-mjcf', effort='low', seed=2026111403, work_hours=24, limits=_LIMITS),
    'b1-medium-cfi': dict(task='code-from-image', effort='medium', seed=2026111404, work_hours=28, limits=_LIMITS),
    'b1-low-ptcli': dict(task='pytorch-model-cli', effort='low', seed=2026111405, work_hours=24, limits=_LIMITS),
}
# The max screen (task_screen_max_v1_20261115): a cell of one block, one round group of four attempts, so all four run
# at once and none sees a note. Each candidate task at Luna max, practice as in every other cell.
_SCREEN_LIMITS = dict(budget_usd=10., max_requests=4000, max_tokens=150_000_000)
for _n, (_task, _short) in enumerate((('sparql-university', 'sparql'), ('raman-fitting', 'raman'),
                                      ('polyglot-c-py', 'poly'), ('make-doom-for-mips', 'doom'),
                                      ('path-tracing', 'path')), 1):
    CELLS[f's-max-{_short}'] = dict(task=_task, effort='max', seed=2026111500 + _n, work_hours=3, limits=_SCREEN_LIMITS,
                                    kind='screen', parts=('round',), group_attempts=4, blocks=1)
CELL_ID = os.environ.get('BLINE_CELL', 'b1-low-eig')
LEG = int(os.environ.get('LADDER_LEG', '1'))
if CELL_ID not in CELLS or LEG < 1:
    raise ValueError('Not a cell or a leg of the B line')
CELL = CELLS[CELL_ID]
SCREEN = CELL.get('kind') == 'screen'
SPEC = tasks.task(CELL['task'])
PARTS = tuple(CELL.get('parts', ('round', 'on_finish', 'new_only')))
OURS = PARTS
GROUP_ATTEMPTS = CELL.get('group_attempts', 8)
WAVES = math.ceil(GROUP_ATTEMPTS / 4)         # four at once
BLOCKS = CELL.get('blocks', 8)
BLOCKS_MAX = CELL.get('blocks_max', BLOCKS)
DEFAULTS_FROM = 1
SEED = CELL['seed']
CELL_WORK_SECONDS = CELL['work_hours'] * 3600
CELL_LIMITS = dict(CELL['limits'])
# One block, worst case: each group its waves of attempts at the task's limit plus the stop-tool overrun and grading,
# and the writer.
BLOCK_WORST_SECONDS = len(PARTS) * (WAVES * (SPEC['agent_seconds'] + 600) + 300)
UNKNOWN_POSITIONS_MAX = 24
DOCKER_POSITIONS_MAX = 4
HAIKU_CACHE = 'haiku_cache_v1_20261110'
HAIKU_CEILING_USD = 100.
PHASES = 'rsi_ladder_v1_phase2_20261110'      # named by v2's package list; no original runs here
REVERSE = {CELL['task']: {'empty': 'true'}}   # the task's container as it starts: the grader must give 0


def attempt_of(leg):
    return leg


def run_id(leg=LEG):
    return f"rsi-bline-{CELL['effort']}-{tasks.SHORT[CELL['task']]}{attempt_of(leg)}"


def output(leg=LEG):
    return OUT_ROOT / run_id(leg)


# ---- the pilot's protocol, with this cell --------------------------------------------------------------------------
_STAND_IN = dict(LADDER_TASK='llm-inference-batching-scheduler', LADDER_EFFORT=CELL['effort'],
                 LADDER_BLOCKS=str(BLOCKS), LADDER_PARTS='on_finish,round', LADDER_ATTEMPT=str(attempt_of(LEG)))
for _name, _value in _STAND_IN.items():
    if os.environ.setdefault(_name, _value) != _value:
        raise RuntimeError('This process is one leg of one B-line cell; unset ' + _name)

from rsi_ladder_v1_20261109 import protocol as pilot          # noqa: E402  (reads the stand-in from the environment)
from opus_live_round_v1_20261109.protocol import signed_rank_p  # noqa: E402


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
    pilot.ours.GROUP_ATTEMPTS = GROUP_ATTEMPTS        # a group's size (eight, or four in a screen cell)


rebind_pilot()
if not SCREEN:                                        # the five screen cells ran with the numbers-only check
    import writer_concrete_v2_20261115 as writer_concrete  # noqa: E402
    writer_concrete.activate()

# ---- whole blocks and pairs ------------------------------------------------------------------------------------------
SCORED = ('completed', 'interrupted_known')
COMPARISONS = {} if SCREEN else dict(ablation=('on_finish', 'round'), in_flight=('on_finish', 'new_only'))
PAIRS_STOP = {name: BLOCKS for name in COMPARISONS}       # a pair from every block: the cell never stops early


def clean(name, part, group=None):
    """A group ran to its end with its practice fully known: all its attempts scored, no unknown writer request. name:
    the group's mode (v2's review passes it; every part of a B-line block is a group of ours)."""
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
    parts = record.get('parts') or {}
    ok = {name: clean(name, parts.get(name), groups.get(name)) for name in parts}
    return [name for name, (a, b) in COMPARISONS.items() if ok.get(a) and ok.get(b)]


def counted(name, blocks):
    """Every pair of a B-line cell counts (v2's review asks)."""
    return list(blocks)


def enough(pairs):
    """A screen cell has no comparison: it runs its one block and stops at blocks_max."""
    return bool(PAIRS_STOP) and all(len(pairs.get(name) or []) >= need for name, need in PAIRS_STOP.items())


# ---- the one judgment over every B-line cell (analyze.py gathers the blocks) ------------------------------------------
ALPHA = .05
PAIRS_MIN = 24              # pairs over all cells, for each comparison; with fewer, nothing passes
FAMILIES = dict(thesis=('on_finish', 'round'), in_flight=('on_finish', 'new_only'))


def ratio_test(pairs, ours_name, other, key):
    """One-sided exact Wilcoxon signed-rank on log(other / ours) over the pairs: ours tends to be the smaller (v2)."""
    d = sorted(math.log(b[other][key] / b[ours_name][key]) for b in pairs)
    n = len(d)
    median = None if not n else d[n // 2] if n % 2 else (d[n // 2 - 1] + d[n // 2]) / 2
    return dict(pairs=n, ours_smaller=sum(x > 0 for x in d), other_smaller=sum(x < 0 for x in d), p=signed_rank_p(d),
                median_ratio_ours_over_other=None if median is None else math.exp(-median),
                pooled_ratio_ours_over_other=(sum(b[ours_name][key] for b in pairs)
                                              / sum(b[other][key] for b in pairs)) if pairs else None)


def success_test(pairs, ours_name, other):
    """One-sided exact Wilcoxon signed-rank on ours' successes minus the other group's (v2's ablation)."""
    d = [b[ours_name]['successes'] - b[other]['successes'] for b in pairs]
    return dict(pairs=len(d), ours_more=sum(x > 0 for x in d), other_more=sum(x < 0 for x in d),
                ours=sum(b[ours_name]['successes'] for b in pairs), other=sum(b[other]['successes'] for b in pairs),
                p=signed_rank_p(d))


def holm(tests, enough):
    """Holm at ALPHA over tests ({name: {'p': ...}}), in place; without enough pairs nothing passes (v2)."""
    ranked = sorted(tests, key=lambda k: tests[k]['p'])
    stop = False
    for i, k in enumerate(ranked):
        level = ALPHA / (len(ranked) - i)
        ok = (not stop) and enough and tests[k]['p'] <= level + 1e-12
        tests[k].update(holm_level=level, passed=ok, verdict='incomplete' if not enough else 'passed' if ok else 'not_passed')
        stop = stop or not ok
    return tests


def judge(blocks):
    """The B line's judgments. blocks: every started block of every B-line cell, each with 'cell' and with a group's
    mode as a key only where the group counts (analyze.py: the block ran to its end, the group is clean and no
    request of its practice is unknown on a ledger), its value holding seconds (the group's first start to its last
    Actor end and its note written) and successes (attempts with native reward 1).

    Two families, each over the blocks of all cells where both of its groups count, each Holm at ALPHA over its two
    tests, each needing at least PAIRS_MIN pairs:
      thesis     on_finish against round: time, one-sided exact signed-rank on log(round / on_finish); successes,
                 one-sided exact signed-rank on on_finish's successes minus round's
      in_flight  on_finish against new_only, the same two tests: what handing the note to attempts already running
                 adds to handing it only to attempts that start after it
    Tokens are reported, not judged."""
    out = {}
    for family, (ours_name, other) in FAMILIES.items():
        both = [b for b in blocks if b.get(ours_name) and b.get(other)]
        tests = dict(time=ratio_test(both, ours_name, other, 'seconds'), successes=success_test(both, ours_name, other))
        complete = len(both) >= PAIRS_MIN
        holm(tests, complete)
        t, s = tests['time']['passed'], tests['successes']['passed']
        out[family] = dict(pairs=len(both), cells=sorted({b['cell'] for b in both}),
                           blocks=[[b['cell'], b['block']] for b in both], **tests,
                           tokens_reported=ratio_test(both, ours_name, other, 'tokens'),
                           reading='incomplete' if not complete else 'faster_and_more_successes' if t and s
                           else 'faster_only' if t else 'more_successes_only' if s else 'neither')
    return out


READINGS = dict(
    thesis=dict(
        faster_and_more_successes='Sharing when a peer finishes was clearly faster than sharing at the end of a round '
                                  'and gave clearly more successes inside the group, over the B line\'s cells together',
        faster_only='Sharing when a peer finishes was clearly faster; more successes inside the group was not shown',
        more_successes_only='Clearly more successes inside the group; less time was not shown',
        neither='Neither less time nor more successes inside the group was shown',
        incomplete='Too few blocks in which both groups count'),
    in_flight=dict(
        faster_and_more_successes='Handing the note to attempts already running was clearly faster and gave clearly '
                                  'more successes than handing it only to attempts that start after it',
        faster_only='Handing the note to running attempts was clearly faster; more successes was not shown',
        more_successes_only='Clearly more successes; less time was not shown',
        neither='Neither less time nor more successes was shown',
        incomplete='Too few blocks in which both groups count'))


def lock():
    """What is fixed before the cell's first model request; LOCK.json is this, committed with the package."""
    from . import modes
    modes.adopt()                                     # the lock lists new_only among the modes
    first = pilot.lock()
    return dict(
        {k: first[k] for k in ('ours', 'machine', 'ceilings', 'provider_seed_sent', 'scores')},
        schema='rsi-bline/1-lock', written_before_any_model_request=True, cell_id=CELL_ID,
        kind=CELL.get('kind', 'point'),
        purpose=('A screen cell: four attempts at once on one task at one Actor effort, none of them with a note; the '
                 "task's no-note result at this effort (task_screen_max_v1_20261115 holds the rule that uses it)"
                 if SCREEN else
                 'One point of the B line: our framework only, three sharing timings on one task at one Actor effort, '
                 'practice only. One analysis over every B-line cell judges once (analyze.py).'),
        cell=dict(task=CELL['task'], effort=CELL['effort'], blocks=BLOCKS, blocks_max=BLOCKS_MAX, parts=list(PARTS),
                  first_run=run_id(1), seed=SEED, agent_seconds=SPEC['agent_seconds'], image=SPEC['image']),
        block=dict(order=[[x for x in modes.order(b, pilot.block_seed(b)) if x in PARTS]
                          for b in range(1, BLOCKS_MAX + 1)], group_attempts=GROUP_ATTEMPTS,
                   exams='none: a B-line block is practice only'),
        new_only='on_finish in every way but one: the note reaches only attempts that start after it is ready',
        whole=f'A block is whole when each of its {len(PARTS)} group(s) has {GROUP_ATTEMPTS} scored attempts and no '
              'unknown writer request. A block that is not whole is reported as it stands; nothing is added for it.',
        stopping='The cell starts blocks 1 to blocks_max and stops after the last, or earlier only when its clock or '
                 'limits no longer hold a block. Whether a block gives a pair depends on the infrastructure only.',
        resent_requests='As v3: a Luna request sent and ended without a result is booked failed and sent again (at most '
                        'three times, once after a cut at its deadline); a Luna reply cut short is sent again at most '
                        'twice; a Haiku request answered 500, 502, 503 or 529 is booked failed and sent again at most '
                        'three times. Every one is counted and reported.',
        judgment=('None here: a screen cell is not a point of the B line and is never pooled into its judgment; '
                  'task_screen_max_v1_20261115 applies its own locked rule' if SCREEN else
                  dict(families={k: list(v) for k, v in FAMILIES.items()}, alpha=ALPHA, pairs_min=PAIRS_MIN,
                       tests='time: one-sided exact signed-rank on log(other / on_finish); successes: one-sided '
                             'exact signed-rank on the difference; Holm within each family; tokens reported',
                       over='every B-line cell together, once, after the last cell')),
        tool_choice='auto, as v3',
        **({} if SCREEN else dict(writer_check=writer_concrete.RULE)),
        haiku_cache=HAIKU_CACHE, haiku_ceiling_usd=HAIKU_CEILING_USD,
        limits=dict(CELL_LIMITS, of='the cell, over all its legs'), work_seconds=CELL_WORK_SECONDS,
        block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS)

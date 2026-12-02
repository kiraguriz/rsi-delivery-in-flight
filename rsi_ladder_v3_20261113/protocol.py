"""Version 3 of the effort ladder's run package: the frozen flow every formal cell runs with (2026-11-13).

rsi_ladder_v2_20261110's protocol, by way of the xhigh trial's copy (rsi_ladder_xhigh_trial_v1_20261112). The block,
its five parts, every rule of a position and the judgments are v2's, unchanged; v2's runner, cell, review and analyze
modules run the cell (this package's __init__ binds them to this protocol). What version 3 fixes:

  fixes         every fix the low cell and the xhigh trial gathered, from the first request of every cell: v2's
                fixes.py (resends, the Haiku cap cut with every block closed, the original's Curriculum at 65,536,
                the memory monitor's own containers, the wider guards) and the trial's three (a Luna reply cut short is
                sent again; Luna may end a reply without a tool call, tool_choice "auto"; an unknown Haiku request ends
                only the original's part). Block 4 of the xhigh trial ran whole with all of them.
  eight blocks  a cell is eight blocks in all (the user, 2026-11-11). A block that is not whole is reported as it
                stands; nothing is added for it, and the cell does not stop before its eighth block.
  cells         a cell has its own id, seed and limits (CELLS). The ids are not v2's, so v2's fixes run from leg 1.

Why a new version: from the trial's leg 3 on, every Luna request that offers tools is sent with tool_choice "auto", in
every part. Under the design's freeze rule (effort_ladder_design_20261109) a change to how every part sends its
requests makes a new version, reported apart; the low cell of v2 ran without it and stays development data.
"""
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = ('none', 'original', 'on_finish', 'live', 'round')
OURS = ('on_finish', 'live', 'round')
# first_attempt: the number in the cell's first run name (rsi-ladder-<effort>-<task><n>); low/scheduler starts at 11
# because v2's low cell used 1 to 10.
CELLS = {'v3-low-sched': dict(task='llm-inference-batching-scheduler', effort='low', first_attempt=11, seed=2026111301,
                              # 80 at the lock. 120 from leg 3 on: blocks 3 and 4 ran 10 hours each (the original's
                              # Phase 2 practised long), so block 9 might not have fitted the 80 hours; told so, the
                              # user said "放开 80 小时的上限，正常跑完" (2026-11-14). Leg 2 keeps the deadline it started
                              # with. 120 leaves leg 3 two blocks' worst case even if leg 2 used its whole clock.
                              work_hours=120, limits=dict(budget_usd=40., max_requests=40000, max_tokens=800_000_000),
                              # 8 at the lock. 9 from leg 3 on: leg 1 stopped in block 1's Phase 1 (the Verifier's wall
                              # ceiling), so block 1 is not whole; asked "这一格要不要总共跑到第 9 块？", the user said
                              # "可以跑到第九块" (2026-11-13). Leg 2 started with 8 and stops after block 8.
                              blocks_max=9)}
# Cells on other tasks (2026-11-15): the max screen's candidates (task_screen_max_v1_20261115) at Luna max. Only the
# one the screen chooses is locked and run; its limits are set at its lock from the screen's timing. Two things differ
# from v3-low-sched, both fixed before any of these cells ran (the 11/15 review of the audit; the user then made the
# timing ablation the paper's main evidence and kept the original at two ends only):
#   primary 'unpaired'  ours against the original without pairing by block (method_checks_v1_20261114/unpaired.py):
#                       a block whose original broke no longer takes our whole groups in it out; paired reported
#   order 'williams'    the four rotated parts in two 4x4 Williams squares over the eight blocks: each part in each
#                       place twice and after each other part twice (the rotation always ran them in one cycle)
for _n, (_task, _short) in enumerate((('sparql-university', 'sparql'), ('raman-fitting', 'raman'),
                                      ('polyglot-c-py', 'poly'), ('make-doom-for-mips', 'doom'),
                                      ('path-tracing', 'path')), 1):
    CELLS[f'v3-max-{_short}'] = dict(task=_task, effort='max', first_attempt=1, seed=2026111510 + _n, work_hours=120,
                                     limits=dict(budget_usd=40., max_requests=40000, max_tokens=1_200_000_000),
                                     primary='unpaired', order='williams')
# The screen chose sparql (its result: task_screen_max_result_v1_20261115). Its limits, set at its lock from the screen:
# four sparql attempts at max cost $0.096 Luna and $0.039 Haiku, so a block of about 74 attempts' worth (none's four
# exams, the original's practice as in the xhigh trial's block 4 and its eight exams, three groups of eight with four
# exams each) is about $2.5, near the xhigh block's $2.79; eight such blocks are about $20-25 for both providers. $36
# keeps the Haiku ledger (about $62.07 held) under its $100 ceiling even if all of it went to Haiku. 800 million tokens
# as v3-low-sched (it used about 495 million over nine blocks; the xhigh block used about 39 million).
CELLS['v3-max-sparql']['limits'] = dict(budget_usd=36., max_requests=40000, max_tokens=800_000_000)
# $42 from leg 8 on, for blocks 11 and 12 (below): blocks 3 and 4 used about $3.6 and $2.9 (block 4 without two
# groups), so the $28.61 left at leg 7's start was about $3.6 for each of eight more blocks. $42 leaves about $4.2. The
# Haiku ledger then held $64.55 and the cell $33.82 more: $98.37, under the $100 ceiling, and the sum only falls as
# the cell spends.
CELLS['v3-max-sparql']['limits'] = dict(budget_usd=42., max_requests=40000, max_tokens=800_000_000)
# 8 at the lock. 10 from leg 6 on: leg 1 ended with the host's freeze in block 1, leg 4 stopped in block 2 on a stale
# memory reading, so blocks 1 and 2 are not whole; told so ("第 1、2 块都坏了，这一格最多还能有 6 块完整的"), the user
# said "第 1 2 块都坏了就补两块到结尾" (2026-11-15). Leg 5 started with 8 and stops after block 8. Blocks 9 and 10
# run Williams rows 1 and 2 again. The clock (120 hours) and $36 hold ten blocks of about 6-8 hours and $2.5.
CELLS['v3-max-sparql']['blocks_max'] = 10
# 12 from leg 8 on: leg 5 stopped in block 3 (an unsettled Haiku request), leg 6 in block 4 (the original refusing to
# resume a spent Actor), so blocks 1-4 are not whole; told so ("消融至少要 6 块，所以这 6 块一块都不能再坏"; "我的建议是
# 总共跑到第 12 块"), the user said "再加两块吧，检查问题，别再坏了" (2026-11-16). Leg 7 started with 10 and stops after
# block 10; leg 8 runs blocks 11 and 12 (Williams rows 3 and 4 again). The clock stays 120 hours.
CELLS['v3-max-sparql']['blocks_max'] = 12
CELL_ID = os.environ.get('LADDER_CELL', 'v3-low-sched')
LEG = int(os.environ.get('LADDER_LEG', '1'))
if CELL_ID not in CELLS or LEG < 1:
    raise ValueError('Not a cell or a leg of this package')
CELL = CELLS[CELL_ID]
BLOCKS = 8                              # a cell is eight blocks in all (the user, 2026-11-11)
BLOCKS_MAX = CELL.get('blocks_max', BLOCKS)   # none is added for a broken block without the user's word
DEFAULTS_FROM = 1                       # the original's Curriculum at its own output limit from block 1
SEED = CELL['seed']
PRIMARY_TEST = CELL.get('primary', 'paired')
ORDER = CELL.get('order', 'rotation')

from . import tasks as task_table                             # noqa: E402  (no cell, nothing bound)
# A cell on another task imports the pilot with the scheduler as a stand-in, then sets the pilot's task (rebind_pilot)
NEW_TASK = CELL['task'] != task_table.SCHEDULER
LOCK_FILE = HERE / ('LOCK.json' if CELL_ID == 'v3-low-sched' else f'LOCK.{CELL_ID}.json')
CELL_ENV = dict(LADDER_TASK=task_table.SCHEDULER if NEW_TASK else CELL['task'], LADDER_EFFORT=CELL['effort'],
                LADDER_BLOCKS=str(BLOCKS),
                LADDER_PARTS=','.join(PARTS), LADDER_ATTEMPT=str(CELL['first_attempt'] + LEG - 1))
for _name, _value in CELL_ENV.items():
    if os.environ.setdefault(_name, _value) != _value:
        raise RuntimeError('This process is one leg of one cell; unset ' + _name)

from rsi_ladder_v1_20261109 import protocol as pilot          # noqa: E402  (it reads its cell from the environment)
from rsi_original_v1_20261109 import protocol as original     # noqa: E402
from opus_live_round_v1_20261109.protocol import signed_rank_p  # noqa: E402

# ---- the original's Phase 2 ------------------------------------------------------------------------------------------
# rsi-ladder-low-sched4 measured Phase 2 under a 6-hour ceiling (rsi_ladder_v1_phase2_review_20261110): it ended by
# itself after 36 minutes (a rejected target attempt, two practice projects, a passed one, no further practice). In
# the pilot it was still practising at 52 minutes after a pass at 5.4. Three hours is a safety net well above both,
# not a cut; a block records whether it was reached. Decided from the public record, before that run's scores.
PHASE2_CEILING_SECONDS = 3 * 3600

# ---- the machine's ceilings ------------------------------------------------------------------------------------------
# One block, worst case: exams without memory 40 min; Phase 1 75; its exams 40; Phase 2 its ceiling plus the round of
# practice in flight (90: the ceiling is looked at only between rounds); its exams 40; each of our three groups 75
# and its exams 40.
BLOCK_WORST_SECONDS = PHASE2_CEILING_SECONDS + int(10.5 * 3600)
# The cell, over all its legs. Block 9 of v2's low cell (every fix in place) used 6.4 hours, $2.87, 2,585 ledger rows
# and 55 million tokens; block 4 of the xhigh trial 6.0 hours, $2.79, 1,644 rows and 39 million tokens. Eight such
# blocks are about 51 hours: the clock leaves room for them and for the last block's worst case at its start; cash,
# rows and tokens allow about 1.7, 2 and 1.8 times eight blocks like those. Cash is kept so that the whole budget
# charged to Haiku would stay under its $100 ceiling (it held $53.54 before this cell).
CELL_WORK_SECONDS = CELL['work_hours'] * 3600
CELL_LIMITS = dict(CELL['limits'])
# In one leg: positions that may end with an unknown Luna request, or with a Docker failure, before the leg stops;
# the low cell's widened values (rsi_ladder_v2_20261110/fixes.py).
UNKNOWN_POSITIONS_MAX = 24
DOCKER_POSITIONS_MAX = 4
HAIKU_CACHE = 'haiku_cache_v1_20261110'
HAIKU_CEILING_USD = 100.                # the Haiku ledger's overall ceiling (user 2026-11-09)
PHASES = 'rsi_ladder_v1_phase2_20261110'      # how the original part ends at a phase (its phases.py)

pilot.SEED = SEED
pilot.BLOCK_WORST_SECONDS = BLOCK_WORST_SECONDS
pilot.UNKNOWN_POSITIONS_MAX, pilot.DOCKER_POSITIONS_MAX = UNKNOWN_POSITIONS_MAX, DOCKER_POSITIONS_MAX
original.PHASE2_CEILING_SECONDS = PHASE2_CEILING_SECONDS


def attempt_of(leg):
    return CELL['first_attempt'] + leg - 1


def run_id(leg=LEG):
    return f"rsi-ladder-{CELL['effort']}-{pilot.SHORT[CELL['task']]}{attempt_of(leg)}"


def output(leg=LEG):
    return pilot.OUT_ROOT / run_id(leg)


def rebind_pilot():
    """A cell on another task: the pilot's cell and what it derived from it, set to this task (as the B line does);
    its reverse check grades the task's container as it starts (every grade must be 0)."""
    cell = pilot.Cell(task=CELL['task'], effort=CELL['effort'], blocks=BLOCKS, parts=PARTS, attempt=attempt_of(LEG))
    pilot.SHORT = dict(pilot.SHORT, **task_table.SHORT)
    pilot.CELL, pilot.ATTEMPT, pilot.RUN_ID = cell, cell.attempt, cell.run_id
    pilot.OUTPUT, pilot.ADMISSION_ROOT = pilot.OUT_ROOT / cell.run_id, pilot.OUT_ROOT / (cell.run_id + '-admission')
    pilot.TASKS, pilot.REVERSE = (cell.task,), {cell.task: {'empty': 'true'}}
    pilot.task = lambda name=None: task_table.task(name or cell.task)


if NEW_TASK:
    rebind_pilot()
    import writer_concrete_v2_20261115 as writer_concrete  # noqa: E402  (every cell started after 11/15)
    writer_concrete.activate()

# Rows of a 4x4 Williams square over pilot.ROTATED (original, on_finish, live, round): every part once in each place,
# every ordered pair of parts once. Blocks 1-4 and 5-8 each run the four rows.
WILLIAMS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))


def williams_order(block, parts=PARTS):
    """The parts of a block in the order they run: 'none' first, then the block's Williams row."""
    row = WILLIAMS[(block - 1) % len(WILLIAMS)]
    return tuple(x for x in ('none',) + tuple(pilot.ROTATED[i] for i in row) if x in parts)


if ORDER == 'williams':
    pilot.order = williams_order
if (pilot.RUN_ID, pilot.CELL.parts, pilot.CELL.blocks) != (run_id(), PARTS, BLOCKS):
    raise RuntimeError("The pilot's protocol was loaded for another cell")

# ---- whole blocks ----------------------------------------------------------------------------------------------------
SCORED = ('completed', 'interrupted_known')     # end states of a position that has a native score


def clean(name, part, group=None):
    """Whether a part of a finished block ran to its end with its practice fully known, from the block's own record
    (BLOCK.json) and, for one of our groups, its GROUP.json.

      none        its exams ran
      original    both phases finished by themselves or at the ceiling, and both sets of exams ran
      ours        all eight attempts have a native score, and the writer's request, if any, has a known result
    An exam that ended without a score does not make a part unclean: judge() counts it against our side.
    """
    if part is None:
        return False
    if name == 'none':
        return bool(part.get('positions'))
    if name == 'original':
        return all(key in part for key in ('phase1', 'exams_phase1', 'phase2', 'exams_phase2'))
    states = list((part.get('attempts') or {}).values())
    writer = (group or {}).get('writer') or {}
    return (len(states) == pilot.ours.GROUP_ATTEMPTS and all(s in SCORED for s in states)
            and 'exams' in part and writer.get('state') != 'unknown')


def whole(record, groups):
    """Whether a finished block is whole: every part clean. groups: {part name: GROUP.json's content}."""
    parts = record.get('parts') or {}
    return set(parts) == set(PARTS) and all(clean(name, parts[name], groups.get(name)) for name in PARTS)


# ---- judgments -------------------------------------------------------------------------------------------------------
ALPHA = .05
PRIMARY = (('on_finish', 'time'), ('on_finish', 'tokens'), ('live', 'time'), ('live', 'tokens'))
ABLATION = ('time', 'successes')
PAIRS_MIN = dict(primary=7, ablation=6)         # fewer pairs cannot pass Holm at ALPHA even when every pair agrees
KEYS = dict(time='seconds', tokens='tokens')

# ---- when the cell stops ---------------------------------------------------------------------------------------------
# The cell runs its eight blocks. PAIRS_STOP asks for a pair from every block, so the cell never stops early: it stops
# after block BLOCKS_MAX (the runner's status says complete when all eight gave every comparison its pair, and asks
# for review otherwise), or when its clock or limits no longer hold a block.
COMPARISONS = dict(on_finish=('on_finish', 'original'), live=('live', 'original'), ablation=('on_finish', 'round'))
PAIRS_STOP = dict(on_finish=BLOCKS, live=BLOCKS, ablation=BLOCKS)
ALL_BLOCKS = ('ablation',)                      # comparisons whose pairs count from the cell's first block


def pairs_of(record, groups):
    """The comparisons a finished block gives a pair to."""
    parts = record.get('parts') or {}
    ok = {name: clean(name, parts.get(name), groups.get(name)) for name in parts}
    return [name for name, (a, b) in COMPARISONS.items() if ok.get(a) and ok.get(b)]


def counted(name, blocks):
    """The pairs of a comparison that count towards the stop."""
    return [b for b in blocks if name in ALL_BLOCKS or b >= DEFAULTS_FROM]


def enough(pairs):
    """Whether every judged comparison has its pairs. pairs: {comparison: [blocks]}."""
    return all(len(counted(name, pairs.get(name) or [])) >= need for name, need in PAIRS_STOP.items())


def ratio_test(pairs, ours_name, other, key, other_key=None):
    """One-sided exact Wilcoxon signed-rank on log(other / ours) over the pairs: ours tends to be the smaller."""
    other_key = other_key or key
    d = sorted(math.log(b[other][other_key] / b[ours_name][key]) for b in pairs)
    n = len(d)
    median = None if not n else d[n // 2] if n % 2 else (d[n // 2 - 1] + d[n // 2]) / 2
    return dict(pairs=n, ours_smaller=sum(x > 0 for x in d), other_smaller=sum(x < 0 for x in d), p=signed_rank_p(d),
                median_ratio_ours_over_other=None if median is None else math.exp(-median),
                pooled_ratio_ours_over_other=(sum(b[ours_name][key] for b in pairs)
                                              / sum(b[other][other_key] for b in pairs)) if pairs else None)


def holm(tests, enough):
    """Holm at ALPHA over tests ({name: {'p': ...}}), in place; without enough pairs nothing passes."""
    ranked = sorted(tests, key=lambda k: tests[k]['p'])
    stop = False
    for i, k in enumerate(ranked):
        level = ALPHA / (len(ranked) - i)
        ok = (not stop) and enough and tests[k]['p'] <= level + 1e-12
        tests[k].update(holm_level=level, passed=ok, verdict='incomplete' if not enough else 'passed' if ok else 'not_passed')
        stop = stop or not ok
    return tests


def judge_paired(blocks):
    """The cell's judgments, pairing by block (v3-low-sched's, as locked). blocks: one dict per started block, with a part's name as a key only where that part
    counts in the block (analyze.py: the block ran to its end, the part is clean and no request of its practice is
    unknown on a ledger):

      original   seconds (Phase 1 plus Phase 2, each from its start to its end), tokens (every request of both phases),
                 phase2_seconds and phase2_tokens (Phase 2's share of them), exam_successes and exam_unscored (the 4
                 exams after Phase 2)
      ours       seconds (the group's first start to its last Actor end and its note written), tokens (the eight
                 attempts and the writer), successes (attempts with native reward 1), exam_successes, exam_unscored

    Primary, for on_finish and for live, each against the original, over the blocks where both count:
      same exams   our exam successes summed are at least the original's, an unscored exam of the original counted
                   as a success and an unscored exam of ours as a failure
      time, tokens one-sided exact Wilcoxon signed-rank on log(original / ours)
    The four tests (two versions, time and tokens) are one family: Holm at ALPHA; at least PAIRS_MIN['primary'] pairs.

    Secondary, the same four tests against the original's Phase 2 alone (its own seconds and tokens, Phase 1 left
    out), a family of its own. Phase 2 ran on Phase 1's memory, so this is not the original without Phase 1; it
    answers how our practice compares with the stretch in which the original works on the target itself.

    Ablation, on_finish against round, over the blocks where both count: time as above; successes, one-sided exact
    signed-rank on the difference of the groups' successes; Holm over the two; at least PAIRS_MIN['ablation'] pairs.
    Tokens are reported, not judged (opus-live-round1 needed 20 pairs for them).
    """
    tests, guards, pairs = {}, {}, {}
    for version in ('on_finish', 'live'):
        mine = pairs[version] = [b for b in blocks if b.get(version) and b.get('original')]
        for name in ('time', 'tokens'):
            tests[(version, name)] = ratio_test(mine, version, 'original', KEYS[name])
        ours_sum = sum(b[version]['exam_successes'] for b in mine)
        other_sum = sum(b['original']['exam_successes'] + b['original']['exam_unscored'] for b in mine)
        guards[version] = dict(ours=ours_sum, original_with_unscored=other_sum, holds=ours_sum >= other_sum,
                               original=sum(b['original']['exam_successes'] for b in mine))
    enough = all(len(pairs[v]) >= PAIRS_MIN['primary'] for v in pairs)
    holm(tests, enough)
    primary = {}
    for version in ('on_finish', 'live'):
        t, c = tests[(version, 'time')], tests[(version, 'tokens')]
        if not enough:
            reading = 'incomplete'
        elif not guards[version]['holds']:
            reading = 'fewer_exam_successes'
        else:
            reading = ('faster_and_cheaper' if t['passed'] and c['passed'] else 'faster_only' if t['passed']
                       else 'cheaper_only' if c['passed'] else 'neither')
        primary[version] = dict(pairs=len(pairs[version]), blocks=[b['block'] for b in pairs[version]],
                                same_exams=guards[version], time=t, tokens=c, reading=reading)
    second = {(v, name): ratio_test(pairs[v], v, 'original', KEYS[name], 'phase2_' + KEYS[name])
              for v in ('on_finish', 'live') for name in ('time', 'tokens')}
    holm(second, enough)
    phase2_alone = {v: dict(time=second[(v, 'time')], tokens=second[(v, 'tokens')]) for v in ('on_finish', 'live')}
    both = [b for b in blocks if b.get('on_finish') and b.get('round')]
    d = [b['on_finish']['successes'] - b['round']['successes'] for b in both]
    ablation = dict(time=ratio_test(both, 'on_finish', 'round', 'seconds'),
                    successes=dict(pairs=len(d), on_finish_more=sum(x > 0 for x in d), round_more=sum(x < 0 for x in d),
                                   on_finish=sum(b['on_finish']['successes'] for b in both),
                                   round=sum(b['round']['successes'] for b in both), p=signed_rank_p(d)))
    complete = len(both) >= PAIRS_MIN['ablation']
    holm(ablation, complete)
    t, s = ablation['time']['passed'], ablation['successes']['passed']
    reading = ('incomplete' if not complete else 'faster_and_more_successes' if t and s else 'faster_only' if t
               else 'more_successes_only' if s else 'neither')
    return dict(primary=primary, phase2_alone=phase2_alone,
                ablation=dict(pairs=len(both), blocks=[b['block'] for b in both], **ablation,
                              tokens_reported=ratio_test(both, 'on_finish', 'round', 'tokens'), reading=reading))


def judge(blocks):
    """The cell's judgments. A cell with primary 'paired' (v3-low-sched): judge_paired, as locked. A cell with
    primary 'unpaired': the primary and the Phase-2-alone families without pairing by block (unpaired.py's tests:
    one-sided exact rank-sum, Hodges-Lehmann ratio, Holm over the four), each side every block where it counts; the
    exam guard per set of four. Such a family is incomplete when even the most separated data could not pass Holm with
    its sides' sizes. The paired results are reported beside them; the ablation (both groups in every block) stays
    paired."""
    paired = judge_paired(blocks)
    if PRIMARY_TEST == 'paired':
        return paired
    return dict(primary=unpaired_family(blocks, KEYS), phase2_alone=unpaired_family(blocks, KEYS, phase2=True),
                ablation=paired['ablation'], primary_paired=paired['primary'],
                phase2_alone_paired=paired['phase2_alone'], primary_test='unpaired')


def unpaired_family(blocks, keys, phase2=False):
    """on_finish and live against the original, unpaired: time and tokens, Holm over the four."""
    import statistics
    from method_checks_v1_20261114 import unpaired
    original = [b['original'] for b in blocks if b.get('original')]
    tests, sides, guards = {}, {}, {}
    for version in ('on_finish', 'live'):
        ours = sides[version] = [b[version] for b in blocks if b.get(version)]
        for name in ('time', 'tokens'):
            a = [x[keys[name]] for x in ours]
            b = [x[('phase2_' if phase2 else '') + keys[name]] for x in original]
            test = dict(ours=len(a), original=len(b))
            if a and b:
                test.update(p=unpaired.rank_sum_p(a, b), smallest_possible_p=1 / math.comb(len(a) + len(b), len(a)),
                            pooled_mean_ratio_ours_over_other=statistics.mean(a) / statistics.mean(b),
                            **unpaired.ratio_interval(a, b))
            else:
                test.update(p=1., smallest_possible_p=1.)
            tests[(version, name)] = test
        if ours and original:
            mine = statistics.mean(x['exam_successes'] for x in ours)
            theirs = statistics.mean(x['exam_successes'] + x['exam_unscored'] for x in original)
            guards[version] = dict(ours_per_set=mine, original_per_set_with_unscored=theirs, holds=mine >= theirs,
                                   original_per_set=statistics.mean(x['exam_successes'] for x in original))
        else:
            guards[version] = dict(holds=False)
    best = {k: dict(p=v['smallest_possible_p']) for k, v in tests.items()}
    enough = all(x['passed'] for x in holm(best, True).values())
    holm(tests, enough)
    out = {}
    for version in ('on_finish', 'live'):
        t, c = tests[(version, 'time')], tests[(version, 'tokens')]
        reading = ('incomplete' if not enough else 'fewer_exam_successes' if not guards[version]['holds']
                   else 'faster_and_cheaper' if t['passed'] and c['passed'] else 'faster_only' if t['passed']
                   else 'cheaper_only' if c['passed'] else 'neither')
        out[version] = dict(blocks_ours=[b['block'] for b in blocks if b.get(version)],
                            blocks_original=[b['block'] for b in blocks if b.get('original')],
                            same_exams=guards[version], time=t, tokens=c, reading=reading)
    return out


READINGS = dict(
    primary=dict(
        faster_and_cheaper='At least the original\'s exam successes, with clearly less practice time and clearly fewer '
                           'practice tokens: the claim holds in this cell',
        faster_only='At least the original\'s exam successes in clearly less practice time; fewer tokens was not shown',
        cheaper_only='At least the original\'s exam successes with clearly fewer practice tokens; less time was not '
                     'shown',
        neither='At least the original\'s exam successes, but neither less time nor fewer tokens was shown',
        fewer_exam_successes='Fewer exam successes than the original: not the same ability, whatever it cost',
        incomplete='Too few blocks in which both sides count'),
    ablation=dict(
        faster_and_more_successes='Sharing when a peer finishes was clearly faster than sharing at the end of a round '
                                  'and gave clearly more successes inside the group',
        faster_only='Sharing when a peer finishes was clearly faster; more successes inside the group was not shown',
        more_successes_only='Clearly more successes inside the group; less time was not shown',
        neither='Neither less time nor more successes inside the group was shown',
        incomplete='Too few blocks in which both groups count'))


def lock():
    """What is fixed before the cell's first model request; LOCK.json is this, committed with the package. The same
    for every leg: a leg's own limits are what the earlier legs left of the cell's."""
    first = pilot.lock()
    value = {k: first[k] for k in ('original', 'ours', 'machine', 'ceilings', 'provider_seed_sent', 'scores')}
    value.update(
        schema='rsi-ladder/3-lock', written_before_any_model_request=True, cell_id=CELL_ID,
        purpose='One cell of the effort ladder for the paper, run with version 3 of the package: the original RSIAgent '
                'against our on_finish and live versions, with the round-end ablation, on one task at one Actor effort. '
                'Version 3 is the flow of the xhigh trial\'s whole block 4 with every fix from the first request; the '
                'design\'s freeze rule makes it a version of its own, reported apart from v2.',
        version=dict(number=3, why='From the xhigh trial\'s leg 3 on every Luna request that offers tools is sent with '
                     'tool_choice auto, in every part; a change to how every part sends its requests is a new version '
                     '(effort_ladder_design_20261109, 冻结). v2\'s low cell ran without it and is development data.',
                     fixes='Every fix of rsi_ladder_v2_20261110/fixes.py and of rsi_ladder_xhigh_trial_v1_20261112/'
                           'runner.py runs from the first request of every cell (LEG.json lists them).'),
        cell=dict(task=CELL['task'], effort=CELL['effort'], whole_blocks=BLOCKS, blocks_max=BLOCKS_MAX,
                  parts=list(PARTS), first_run=run_id(1), writer_effort=pilot.ours.WRITER_EFFORT, seed=SEED),
        block=dict(first['block'], order=[list(pilot.order(b, PARTS)) for b in range(1, BLOCKS_MAX + 1)]),
        whole='A block is whole when every part ran to its end and every practice in it is fully known: the original\'s '
              'two phases finished and both sets of exams ran; each of our groups has eight scored attempts and no '
              'unknown writer request. A block that is not whole is reported as it stands; nothing is added for it (the user, 2026-11-11: a cell is '
              'eight blocks in all, broken ones reported, none added).',
        stopping=f'The cell starts blocks 1 to blocks_max and stops after the last of them, or earlier only when its '
                 'clock or limits no longer hold a block, or when every comparison has eight pairs. It never adds a '
                 'block on its own. blocks_max is 8 at the lock; for v3-low-sched 9 from leg 3 on, after block 1 was '
                 'broken (the user, 2026-11-13: 可以跑到第九块). The cell\'s clock is 80 hours at the lock; for '
                 'v3-low-sched 120 from leg 3 on, so that the clock does not stop it before block 9 (the user, '
                 '2026-11-14: 放开 80 小时的上限，正常跑完). Whether a block gives a pair depends on failures of '
                 'the infrastructure only, never on a score.' + (
                     ' For v3-max-sparql blocks_max is 10 from leg 6 on, after blocks 1 and 2 were broken (the user, '
                     '2026-11-15: 第 1 2 块都坏了就补两块到结尾); blocks 9 and 10 run Williams rows 1 and 2 again. '
                     'blocks_max is 12 from leg 8 on, after blocks 3 and 4 were broken too (the user, 2026-11-16: '
                     '再加两块吧，检查问题，别再坏了); blocks 11 and 12 run Williams rows 3 and 4 again. The cell\'s '
                     'cash is $42 from leg 8 on (Claude, for the two blocks; Haiku\'s ceiling still holds).'
                     if CELL_ID == 'v3-max-sparql' else ''),
        original_defaults=dict(
            from_block=DEFAULTS_FROM,
            rule='The original\'s Curriculum is sent with the original\'s own output limit (65,536 tokens) from the '
                 'first block; the checker\'s cap, the same in every arm, stays at 32,000. Every primary pair counts.'),
        legs='The cell is run by one process after the other (legs). A leg starts at the first block no earlier leg '
             'started, with what the earlier legs left of the cell\'s limits; a block cut by the end of a leg is not '
             'whole and is reported as it stands. Claude starts each leg under the standing delegation of 2026-11-10; '
             'a leg never starts a block beyond blocks_max.',
        endings=dict(first['endings'], original_phase='An unknown request, a known interruption or a Docker failure '
                     'inside a phase (also when the original\'s practice loop reports it as an infrastructure stop) '
                     'ends the block\'s original part there; anything else stops the leg (' + PHASES + ').'),
        haiku_cache=HAIKU_CACHE, haiku_ceiling_usd=HAIKU_CEILING_USD,
        resent_requests='From the first request (the user\'s decisions of 2026-11-10 and 2026-11-11): a '
                        'Luna request that was sent and ended without a result is booked as failed at its '
                        'reservation and sent again, at most three times, at most once after a cut at its '
                        'deadline. It does not make a part unknown; its time stays in the part\'s time; in a '
                        'part\'s tokens it counts at its input bound, and is also reported at its input bound plus '
                        'the output cap.',
        haiku_resent_requests='From leg 2 of v3-low-sched on, and from the first request of every later cell (the '
                              'user, 2026-11-13: 能): a Haiku request the server answers with HTTP 500, 502, 503 or 529 '
                              'is booked as failed at its reservation, its slot freed, and sent again, at most three '
                              'times. Any other Haiku request without a result stays unknown and is not resent.',
        original_verifier_ceiling='From leg 2 of v3-low-sched on, and from the first request of every later cell: '
                                  'the original\'s Verifier Agent reaching its wall ceiling inside a phase is a known '
                                  'interruption of the phase; the original\'s part ends there and the block goes on.',
        judgments=dict(
            alpha=ALPHA, pairs_min=PAIRS_MIN, counts='A part counts in a block when the block ran to its end, the part is '
            'clean (see whole) and no request of its practice is unknown on a ledger.',
            primary=dict(family=[list(x) for x in PRIMARY], against='original (Phase 1 plus Phase 2; exams after Phase 2)',
                         same_exams='our exam successes summed over the paired blocks are at least the original\'s; '
                                    'an unscored exam of the original counts as a success, one of ours as a failure',
                         tests='one-sided exact Wilcoxon signed-rank on log(original / ours) over the paired blocks, '
                               'Holm over the four tests',
                         time='original: Phase 1 plus Phase 2, each from its start to its end; ours: the group\'s '
                              'first start to its last Actor end and its note written',
                         tokens='every model request of the practice: all roles of both phases; the eight attempts '
                                'and the writer. Known tokens as booked; cache reads and writes count as input.'),
            phase2_alone='Secondary: the same four tests against the original\'s Phase 2 alone (its own seconds and '
                         'tokens), Holm over the four as a family of its own. Phase 2 ran on Phase 1\'s memory, so '
                         'this is not the original without Phase 1.',
            ablation=dict(pair='on_finish against round', judged=list(ABLATION), reported=['tokens'],
                          tests='time as in the primary; successes: one-sided exact signed-rank on the difference of '
                                'the groups\' native successes; Holm over the two'),
            descriptive='p (exams without memory); every part\'s exams against those without memory; the exams after '
                        'Phase 1; live against on_finish; attempts that gave up; when the note was ready; how Phase 2 '
                        'ended; the part of the time difference that refilling a free slot explains.',
            readings=READINGS),
        limits=dict(CELL_LIMITS, of='the cell, over all its legs'), work_seconds=CELL_WORK_SECONDS,
        block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS, seed=SEED)
    if PRIMARY_TEST != 'paired':
        value['judgments']['primary_test'] = dict(
            name=PRIMARY_TEST, rule='Ours against the original without pairing by block: each side every block where '
            'it counts; time and tokens by one-sided exact rank-sum (ours tends to be the smaller), Holm over the four; '
            'the same for Phase 2 alone; the exam guard per set of four (an unscored exam of the original a success, '
            'one of ours a failure). A family is incomplete when even the most separated data could not pass Holm '
            'with its sides\' sizes. The paired results are reported beside them; the ablation stays paired.',
            why='A block whose original broke took our whole groups in it out of a paired test (v3-low-sched: 9 blocks '
                'gave 7 pairs); the original\'s own time varies across blocks far more than anything a block shares.')
    if ORDER != 'rotation':
        value['block']['order_rule'] = ('none first, then the four rotated parts in two 4x4 Williams squares over '
                                        'blocks 1-4 and 5-8: each part in each place twice, after each other part twice')
    if NEW_TASK:
        spec = pilot.task()
        value['task'] = dict(
            name=CELL['task'], table='rsi_ladder_v3_20261113/tasks.py', agent_seconds=spec['agent_seconds'],
            image=spec['image'], target_inputs=list(spec['target_inputs']),
            app_may_be_empty=task_table.app_may_be_empty(CELL['task']),
            reverse='the task\'s container as it starts, graded twice; both grades must be 0',
            why='The max screen (task_screen_max_v1_20261115) chose it: scheduler is solved without memory at high '
                'and above, so a cell at max needs a task of middle difficulty there.')
        if CELL['task'] == 'sparql-university':
            value['task']['deviation'] = (
                'The screen\'s rule chose sparql-university alone (3 of 4 right at max without a note; the four other '
                'candidates 0 of 4). Its group\'s writer gave no note: all three replies quoted the source\'s exact query '
                'and were rejected for repeating fewer than 3 of its numbers. The screen\'s README, written before any '
                'attempt ended, said that then the writer rule stays and the next chosen task is taken; there was none, so '
                'by that rule the screen chose nothing usable (task_screen_max_result_v1_20261115/SUMMARY.zh-CN.md). '
                'Claude then widened the writer\'s check to numbers or exact code and paths for every cell started after '
                '11/15, the B line\'s points included (writer_concrete_v2_20261115; checked offline on all 62 recorded '
                'replies: every reply accepted then is accepted now, and only these three change), and runs this cell on '
                'sparql. This departs from the screen\'s README and is reported wherever the cell is.')
        value['writer_check'] = writer_concrete.RULE
    return value

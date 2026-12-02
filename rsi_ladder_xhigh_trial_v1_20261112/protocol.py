"""A trial of one block at Luna xhigh on the scheduler (user 2026-11-12: "直接上xhigh做一次看看吧").

rsi_ladder_v2_20261110's protocol for one new cell, copied here because v2's protocol admits only its own cell. The
block, its five parts, every rule of a position, the judgments and every fix v2 gathered during the low cell
(v2's fixes.py: resends, the Haiku cap cut with every block closed, the original's Curriculum at 65,536, the memory
monitor's own containers, the wider guards) are v2's, unchanged; v2's runner, cell, review and analyze modules run
this cell (this package's __init__ binds them to this protocol). What differs from the low cell:

  effort        the Actor runs at xhigh; the writer stays at high, as at every effort (design: 写手固定 Luna high)
  one block     the trial wants one whole block. It started one (user 2026-11-11: a cell is the blocks agreed, broken
                ones reported, none added); block 1 stopped in the original's Phase 1, and on the user's word block 2
                runs in leg 2 with the fixes of runner.py; block 2's original stopped in Phase 1 too, and on the
                user's word block 3 runs in leg 3 with Luna free to end a reply without a tool call. No fourth block
  defaults      the original's Curriculum runs at its own output limit from block 1 (DEFAULTS_FROM = 1)
  seed, limits  a seed of its own; the trial's own limits (CELL_LIMITS, CELL_WORK_SECONDS)

A trial of one block is descriptive: with one pair no judgment can pass, and analyze.py's readings say incomplete.
What it is for: whether xhigh runs through every part on this machine, how long each part takes, what it costs, and
how often the task is solved without memory at xhigh.
"""
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = ('none', 'original', 'on_finish', 'live', 'round')
OURS = ('on_finish', 'live', 'round')
# first_attempt: the number in the cell's first run name (rsi-ladder-<effort>-<task><n>); xhigh has no earlier run.
CELLS = {'xhigh-sched': dict(task='llm-inference-batching-scheduler', effort='xhigh', first_attempt=1,
                             original_defaults_from=1)}
CELL_ID = os.environ.get('LADDER_CELL', 'xhigh-sched')
LEG = int(os.environ.get('LADDER_LEG', '1'))
if CELL_ID not in CELLS or LEG < 1:
    raise ValueError('Not a cell or a leg of this package')
CELL = CELLS[CELL_ID]
BLOCKS = 1                              # the trial is one block
# Blocks the trial may start: 1 at the lock (a block that is not whole is reported, not replaced); 2 from leg 2 on, on
# the user's word after block 1 stopped in the original's Phase 1 (2026-11-12: "好，用修好的流程跑第 2 块吧"); 3 from leg
# 3 on, on the user's word after block 2's original stopped in Phase 1 too (2026-11-13: "好，改吧，改完跑第 3 块").
# 4 from leg 4 on: block 3 stopped in the original's Phase 1 at an unknown Haiku request (HTTP 503) and is run again as
# block 4 (the user, 2026-11-13: "重跑第三块"); block 3 stays as it is.
BLOCKS_MAX = 4
DEFAULTS_FROM = CELL.get('original_defaults_from', 1)
SEED = 2026111201

CELL_ENV = dict(LADDER_TASK=CELL['task'], LADDER_EFFORT=CELL['effort'], LADDER_BLOCKS=str(BLOCKS),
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
# The trial, over its one leg. Block 9 of the low cell (rsi-ladder-low-sched10, every fix in place) used 6.4 hours,
# $2.87, 2,585 ledger rows and 55 million tokens. xhigh is untried: the clock leaves room for a block more than twice as
# long and still holds the block's worst case at its start; cash, rows and tokens allow six to nine times block 9.
# 20 hours at the lock; 21 from leg 3 on, when the 13.6 hours legs 1 and 2 left fell 37 minutes short of block 3's
# worst case (the user, 2026-11-13, asked whether to raise it from 20 to 21 hours: 提到 21 小时（推荐）).
# 24 from leg 4 on: 11.9 hours were left, short of a block's worst case; Claude proposed about 24 hours and the user
# answered "重跑第三块".
CELL_WORK_SECONDS = 24 * 3600
CELL_LIMITS = dict(budget_usd=25., max_requests=15000, max_tokens=400_000_000)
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
# The trial runs blocks up to BLOCKS_MAX and stops once a block gives every comparison its pair (the parts the comparisons
# use are clean); that is also when the runner's own status says complete. Otherwise its status asks for review.
COMPARISONS = dict(on_finish=('on_finish', 'original'), live=('live', 'original'), ablation=('on_finish', 'round'))
PAIRS_STOP = dict(on_finish=1, live=1, ablation=1)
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


def judge(blocks):
    """The cell's judgments. blocks: one dict per started block, with a part's name as a key only where that part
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
    """What is fixed before the trial's first model request; LOCK.json is this, committed with the package."""
    first = pilot.lock()
    value = {k: first[k] for k in ('original', 'ours', 'machine', 'ceilings', 'provider_seed_sent', 'scores')}
    value.update(
        schema='rsi-ladder/2-lock', written_before_any_model_request=True, cell_id=CELL_ID,
        purpose='A trial of one block at Luna xhigh (user 2026-11-12: 直接上xhigh做一次看看吧): whether every part '
                'runs at xhigh, how long each takes, what it costs and how often the task is solved without memory. '
                'Descriptive only; with one pair no judgment can pass. The block and every rule are those of '
                'rsi_ladder_v2_20261110 with all of its fixes, from the first request.',
        cell=dict(task=CELL['task'], effort=CELL['effort'], whole_blocks=BLOCKS, blocks_max=BLOCKS_MAX,
                  parts=list(PARTS), first_run=run_id(1), writer_effort=pilot.ours.WRITER_EFFORT),
        block=dict(first['block'], order=[list(pilot.order(b, PARTS)) for b in range(1, BLOCKS_MAX + 1)]),
        whole='A block is whole when every part ran to its end and every practice in it is fully known: the original\'s '
              'two phases finished and both sets of exams ran; each of our groups has eight scored attempts and no '
              'unknown writer request. A block that is not whole is reported as it stands; nothing is added for it.',
        stopping='Blocks run up to blocks_max: 1 at the lock, 2 from leg 2 on (the user, 2026-11-12, after block 1 '
                 'stopped in the original\'s Phase 1: 好，用修好的流程跑第 2 块吧), 3 from leg 3 on (the user, '
                 '2026-11-13, after block 2\'s original stopped in Phase 1 too: 好，改吧，改完跑第 3 块), 4 from leg 4 on (block 3 '
                 'run again after an unknown Haiku request stopped it: 重跑第三块). The trial '
                 'stops once a block gives each comparison its pair, and at blocks_max otherwise; no further block is '
                 'added.',
        original_defaults=dict(
            from_block=DEFAULTS_FROM,
            rule='The original\'s Curriculum is sent with the original\'s own output limit (65,536 tokens) from the '
                 'first block; the checker\'s cap, the same in every arm, stays at 32,000.'),
        legs='A leg starts at the first block no earlier leg started, with what the earlier legs left of the limits. A '
             'block cut by the end of a leg is not whole and is reported as it stands. Legs 2, 3 and 4 run on the user\'s word.',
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
        limits=dict(CELL_LIMITS, of='the trial'), work_seconds=CELL_WORK_SECONDS,
        block_worst_seconds=BLOCK_WORST_SECONDS, cleanup_seconds=pilot.CLEANUP_SECONDS, seed=SEED)
    return value

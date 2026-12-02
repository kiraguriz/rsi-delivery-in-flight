"""A cell of the effort ladder, run for the paper: one task at one Actor effort, BLOCKS whole blocks.

A block, its five parts and every rule of a position are the pilot's (rsi_ladder_v1_20261109.protocol), unchanged:
4 exams without memory; the original RSIAgent (Phase 1, 4 exams, Phase 2, 4 exams); our on_finish, live and round
groups of 8 attempts, each followed by 4 exams on the group's note. What this version fixes for a whole cell:

  whole blocks   a cell is BLOCKS whole blocks. A block is whole when every part ran to its end and every practice in it
                 is fully known (whole()). A block that is not whole is kept and reported, never run again in part; one
                 new block (the next number, a new seed) is added for it, and a cell starts at most BLOCKS_MAX blocks.
  legs           a cell is run by one process after the other (legs). A leg starts at the first block no earlier leg
                 started and stops when the cell is whole, when the next block's worst case no longer fits the clock,
                 or at a failure. The cell's limits (time, cash, requests, tokens) are one total over its legs: a leg
                 gets what the earlier legs left (cell.py).
  judgments      judge(): fixed here, before the first request of the cell.

The pilot (block 1 of the old seed, rsi-ladder-low-sched1..3) and the Phase 2 measurement (block 2,
rsi-ladder-low-sched4) are not part of any cell: a cell has its own seed and counts its blocks from 1.
"""
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = ('none', 'original', 'on_finish', 'live', 'round')
OURS = ('on_finish', 'live', 'round')
# first_attempt: the number of the cell's first leg in the pilot's run names (rsi-ladder-<effort>-<task><n>);
# low/scheduler starts at 5 because 1 to 4 are the pilot and the measurement.
# original_defaults_from: the first block run with the original's Curriculum at the original's own output limit
# (fixes.py, original_curriculum_output_v1_20261111); a cell without the key ran that way from its first block.
CELLS = {'low-sched': dict(task='llm-inference-batching-scheduler', effort='low', first_attempt=5,
                           original_defaults_from=9)}
CELL_ID = os.environ.get('LADDER_CELL', 'low-sched')
LEG = int(os.environ.get('LADDER_LEG', '1'))
if CELL_ID not in CELLS or LEG < 1:
    raise ValueError('Not a cell or a leg of this package')
CELL = CELLS[CELL_ID]
BLOCKS = 8                              # whole blocks a cell needs
# Blocks a cell may start. 11 at the lock; 14 from leg 3 of low-sched on (fixes.py): the first two blocks were lost to
# the provider, and at the rate of that evening eleven blocks would not have given eight whole ones. 20 from leg 6
# on: the primary comparisons' pairs are counted from block 9 on. A guard on cost, not a rule of inference: the cell's
# clock and cash limits are what binds, and whether a block gives a pair depends on failures of the infrastructure
# only, never on a score.
BLOCKS_MAX = 20
DEFAULTS_FROM = CELL.get('original_defaults_from', 1)
SEED = 2026111001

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
# The cell, over all its legs. Per block the pilot and the measurement used 4 to 5 hours, about $2.5, 2,300 ledger
# rows and 50 million tokens; BLOCKS_MAX blocks, the last at its worst, stay inside these with room to spare.
CELL_WORK_SECONDS = 80 * 3600
CELL_LIMITS = dict(budget_usd=50., max_requests=50000, max_tokens=800_000_000)
# In one leg: positions that may end with an unknown Luna request, or with a Docker failure, before the leg stops.
# 8 unknown at the lock; 24 from leg 3 of low-sched on (fixes.py): a leg of two days at the provider's usual rate of
# lost requests would pass 8 and stop in the middle of a block.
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
# At the lock: when it has BLOCKS whole blocks. From leg 4 of low-sched on (fixes.py): when every judged comparison has
# its pairs. A comparison gets a pair from a finished block when both of its parts are clean there, which is what
# judge() counts anyway; a block that is not whole because of a part a comparison does not use still serves it.
# From leg 6 of low-sched on (fixes.py): a primary comparison's pairs count towards the stop from block DEFAULTS_FROM
# on, the blocks in which the original ran with its Curriculum at the original's own output limit. The primary
# judgments are computed over all blocks, as locked, and again over those blocks alone; analyze.final() lets a test
# pass only if it passes both times. The ablation does not involve the original; all its pairs count.
COMPARISONS = dict(on_finish=('on_finish', 'original'), live=('live', 'original'), ablation=('on_finish', 'round'))
PAIRS_STOP = dict(on_finish=BLOCKS, live=BLOCKS, ablation=PAIRS_MIN['ablation'])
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
    """What is fixed before the cell's first model request; LOCK.json is this, committed with the package. The same
    for every leg: a leg's own limits are what the earlier legs left of the cell's."""
    first = pilot.lock()
    value = {k: first[k] for k in ('original', 'ours', 'machine', 'ceilings', 'provider_seed_sent', 'scores')}
    value.update(
        schema='rsi-ladder/2-lock', written_before_any_model_request=True, cell_id=CELL_ID,
        purpose='One cell of the effort ladder for the paper: the original RSIAgent against our on_finish and live '
                'versions, with the round-end ablation, on one task at one Actor effort.',
        cell=dict(task=CELL['task'], effort=CELL['effort'], whole_blocks=BLOCKS, blocks_max=BLOCKS_MAX,
                  parts=list(PARTS), first_run=run_id(1)),
        block=dict(first['block'], order=[list(pilot.order(b, PARTS)) for b in range(1, BLOCKS_MAX + 1)]),
        whole='A block is whole when every part ran to its end and every practice in it is fully known: the original\'s '
              'two phases finished and both sets of exams ran; each of our groups has eight scored attempts and no '
              'unknown writer request. A block that is not whole is kept and reported, never run again in part; one '
              'new block is added for it, up to blocks_max started blocks.',
        stopping='From leg 4 of low-sched on (fixes.py): the cell stops when both primary comparisons have '
                 f'{BLOCKS} pairs and the ablation has {PAIRS_MIN["ablation"]}; a finished block gives a comparison a '
                 'pair when both of its parts are clean. At the lock the cell stopped at '
                 f'{BLOCKS} whole blocks. Either way the stop depends on infrastructure failures only, never on a '
                 'score.',
        original_defaults=dict(
            from_block=DEFAULTS_FROM,
            rule='From leg 6 of low-sched on (fixes.py): the original\'s Curriculum is sent with the original\'s own '
                 'output limit (65,536 tokens) instead of the checker\'s 32,000. Until then that cap cut the '
                 'Curriculum\'s replies and ended the original\'s part in some blocks. A primary comparison\'s pairs '
                 'count towards the stop from block from_block on. The primary judgments (and those against Phase 2 '
                 'alone) are computed over all blocks, as locked, and again over the blocks from from_block on; a '
                 'test passes only if it passes both times, and the exam guard and the number of pairs must hold '
                 'both times. The ablation is not affected.'),
        legs='The cell is run by one process after the other. A leg starts at the first block no earlier leg '
             'started, and gets what the earlier legs left of the cell\'s limits. A block cut by the end of a leg '
             'is not whole.',
        endings=dict(first['endings'], original_phase='An unknown request, a known interruption or a Docker failure '
                     'inside a phase (also when the original\'s practice loop reports it as an infrastructure stop) '
                     'ends the block\'s original part there; anything else stops the leg (' + PHASES + ').'),
        haiku_cache=HAIKU_CACHE, haiku_ceiling_usd=HAIKU_CEILING_USD,
        resent_requests='From leg 4 of low-sched on (fixes.py; the user\'s decisions of 2026-11-10 and 2026-11-11): a '
                        'Luna request that was sent and ended without a result is booked as failed at its '
                        'reservation and sent again, at most three times, at most once after a cut at its '
                        'deadline. It does not make a part unknown; its time stays in the part\'s time; in a '
                        'part\'s tokens it counts at its input bound. The judgments are also computed with such '
                        'requests at their input bound plus the output cap; a token test passes only if it '
                        'passes both ways.',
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
    return value

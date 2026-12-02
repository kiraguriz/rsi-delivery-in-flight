"""A measurement of the original's Phase 2: one new block, the original part only.

The low pilot (rsi_ladder_v1_pilot_review_20261110) has no data on the original's Phase 2: in block 1 it was
interrupted after 53 minutes and its exams were not run. Phase 2 is where the original meets the target task, so the
comparison with our versions rests on it, and how long it runs decides how long a block is.

This run is block 2 of the same cell (scheduler, Luna low), the original part only: Phase 1, 4 exams on its memory,
Phase 2, 4 exams on the final memory. The pilot's code, rules and seed scheme, with three differences:

  the ending of a phase     a practice loop of the original that stops at an infrastructure failure reports it as a
                            status, not as an exception; the part now ends there as the locked rule says (phases.py)
  Haiku prompt caching      haiku_cache_v1_20261110, as in the pilot's third process
  Phase 2's ceiling         6 hours instead of the provisional 3, to see when Phase 2 ends by itself; the times of its
                            target cycles are recorded, so what a 3-hour ceiling would have cut is read off afterwards

A measurement: one block, descriptive only, never pooled with a later run of the cell. Launched by Claude, who leads
the research under the user's delegation of 2026-11-10 (AGENTS.md), with the limits below.
"""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLOCK = 2
PARTS = ('original',)
CELL_ENV = dict(LADDER_TASK='llm-inference-batching-scheduler', LADDER_EFFORT='low', LADDER_BLOCKS='1',
                LADDER_PARTS=','.join(PARTS), LADDER_ATTEMPT='4')
for _name, _value in CELL_ENV.items():
    if os.environ.setdefault(_name, _value) != _value:
        raise RuntimeError('This run is one cell only; unset ' + _name)

from rsi_ladder_v1_20261109 import protocol as pilot          # noqa: E402  (it reads its cell from the environment)
from rsi_original_v1_20261109 import protocol as original     # noqa: E402

RUN_ID = 'rsi-ladder-low-sched4'
if (pilot.RUN_ID, pilot.CELL.parts, pilot.order(BLOCK, pilot.CELL.parts)) != (RUN_ID, PARTS, PARTS):
    raise RuntimeError("The pilot's protocol was loaded for another cell")

PHASE2_CEILING_SECONDS = 6 * 3600
# The pilot's block 1: Phase 1 took 41 minutes, a set of exams up to 34, Phase 2 at least 53. Worst case here: start
# 10 minutes, Phase 1 70, exams 40, Phase 2 six hours and the step in flight at the ceiling (45), exams 40.
WORST_SECONDS = int(9.5 * 3600)
WORK_SECONDS = int(10.5 * 3600)
# Block 1 cost $0.40 for Phase 1, $0.60 for 53 minutes of Phase 2 without the cache and about $0.25 for a set of
# exams; 186 requests and 6.2 million tokens in those 53 minutes.
LIMITS = dict(budget_usd=8., max_requests=8000, max_tokens=150_000_000)

HAIKU_CACHE = 'haiku_cache_v1_20261110'


def record():
    """What this run's lock adds to the pilot's."""
    return dict(
        measures='the original\'s Phase 2 on a new block: how long it runs by itself and how its exams go',
        block=BLOCK, block_seed=pilot.block_seed(BLOCK), parts=list(PARTS),
        differs_from_the_pilot=dict(
            phase_ending='A phase whose practice loop reports an infrastructure stop (Phase 1: a result that is not '
                         'ready for the transition; Phase 2: "Practice stopped without semantic completion") ends the '
                         'original part there when a failure recorded during the phase is one of the locked endings '
                         '(an unknown request, a known interruption, a Docker failure); anything else stops the run.',
            haiku_cache=HAIKU_CACHE, phase2_ceiling_seconds=PHASE2_CEILING_SECONDS,
            phase2_ceiling_of_the_pilot=3 * 3600),
        descriptive_only=True, worst_seconds=WORST_SECONDS,
        launched_by='Claude, under the user\'s delegation of 2026-11-10; limits set by Claude')

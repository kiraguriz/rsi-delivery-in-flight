"""Zero models: version 3's preflight for a cell on a task beside the scheduler (added 2026-11-15). A scheduler cell keeps
rsi_ladder_v1_20261109's preflight unchanged.

1 and 2 are the B line's (rsi_bline_v1_20261114/preflight.py): the task's image is local and exposes no grading
material; the task's container as it starts is graded twice and both grades must be exactly 0.
3 is rsi_ladder_v1's practice check with one difference: /app may be empty in a practice container when the task's
table says the target inputs are all /app holds (tasks.py). Everything else is the same: no target input and no grader
path in a practice container; the inputs present and a frozen memory readable and read-only in a target container.
Any failure stops the leg before the first model request.
"""
import shlex

from rsiagent_return_v3.records import claim, utc
from rsi_share_v33 import tb2
from rsi_share_v33.memory import MEMORY_PATH
from rsi_bline_v1_20261114 import preflight as bline
from rsi_ladder_v1_20261109 import preflight as pilot_preflight, protocol as pilot
from . import tasks

MARK = pilot_preflight.MARK


def practice_check(runtime, image, spec):
    inputs = ' '.join(shlex.quote(x) for x in spec['target_inputs'])
    factory = runtime.factory('preflight-practice', task=spec['task'])
    try:
        practice = factory.create(image, role='practice')
        seen = practice.run_script('bash', f'for p in {inputs} /tests /solution /logs/verifier; do '
                                           'test ! -e "$p" || exit 3; done; ls -A /app | head -40', timeout=60)
        practice.close()
        volume = factory.memory_volume(image, {'check.md': (MARK + '\n').encode()})
        target = factory.create(image, role='target', memory_volume=volume)
        memory = shlex.quote(MEMORY_PATH)
        read = target.run_script('bash', f'for p in {inputs}; do test -e "$p" || exit 4; done; cat {memory}/check.md; '
                                         f'touch {memory}/w 2>/dev/null && echo WRITABLE || echo READONLY', timeout=60)
    finally:
        factory.close()
    empty_ok = tasks.app_may_be_empty(spec['task'])
    passed = (seen.exit_code == 0 and (empty_ok or bool(seen.stdout.strip())) and read.exit_code == 0
              and MARK in read.stdout and 'READONLY' in read.stdout)
    claim(runtime.root / 'PRACTICE_CHECK.json', dict(
        utc=utc(), passed=passed, model_calls=0, practice_exit=seen.exit_code, practice_listing=seen.stdout[-2000:],
        app_may_be_empty=empty_ok, target_exit=read.exit_code, memory_read=read.stdout[-500:],
        target_inputs=list(spec['target_inputs'])))
    if not passed:
        raise RuntimeError('A practice container or a frozen memory is not as the run needs it; no model request')
    return passed


def run(runtime, grade=tb2.grade):
    ids = bline.run(runtime, grade)
    practice_check(runtime, ids[pilot.CELL.task], pilot.task())
    return ids

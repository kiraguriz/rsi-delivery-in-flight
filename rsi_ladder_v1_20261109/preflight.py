"""Zero models, after approval and exclusive environment ownership.

1 and 2 are opus-live-round1's preflight on the same task, unchanged: the task's image is local and exposes no grading
material; each wrong candidate of protocol.REVERSE is graded twice in a fresh container and every grade must be 0.
3 is new, for what this run adds to the machine: a practice container holds neither the target's own inputs nor a
grader path while the task's other files are there, and a frozen memory mounted into a target container is readable
and read-only while the target's inputs are in place. Any failure stops the run before the first model request.
"""
import shlex

from opus_live_round_v1_20261109 import preflight as live_preflight, protocol as live
from rsiagent_return_v3.records import claim, utc
from rsi_share_v33 import tb2
from rsi_share_v33.memory import MEMORY_PATH
from . import protocol as p

MARK = 'ladder preflight'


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
    passed = (seen.exit_code == 0 and bool(seen.stdout.strip()) and read.exit_code == 0 and MARK in read.stdout
              and 'READONLY' in read.stdout)
    claim(runtime.root / 'PRACTICE_CHECK.json', dict(
        utc=utc(), passed=passed, model_calls=0, practice_exit=seen.exit_code, practice_listing=seen.stdout[-2000:],
        target_exit=read.exit_code, memory_read=read.stdout[-500:], target_inputs=list(spec['target_inputs'])))
    if not passed:
        raise RuntimeError('A practice container or a frozen memory is not as the run needs it; no model request')
    return passed


def run(runtime, grade=tb2.grade):
    if p.CELL.task != live.TASK:
        raise RuntimeError('The preflight of another task has not been written')
    ids = live_preflight.run(runtime, grade)
    practice_check(runtime, ids[p.CELL.task], p.task())
    return ids

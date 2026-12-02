"""Zero models, after approval and exclusive environment ownership: opus_live_round_v1_20261109's preflight for the B
line's task (that one reads the scheduler's own table).

1. The task's image is local (no automatic pull) and exposes no grading material.
2. The grader's reverse check: the task's container as it starts (protocol.REVERSE: 'true', nothing made) is graded
   twice in a fresh container, the way every attempt's candidate is; both grades must be exactly 0. Anything else stops
   the run before the first model request.
rsi_ladder_v1's third check (a practice container without the target's inputs, a read-only memory) is about the
original and the exams; a B-line block runs neither.
"""
import time

from opus_live_round_v1_20261109.preflight import CLEAN
from rsiagent_return_v3.records import claim, utc
from rsi_share_v33 import tb2
from rsi_ladder_v1_20261109 import protocol as pilot
from . import tasks


def task_image(runtime, name):
    spec = tasks.task(name)
    factory = runtime.factory('preflight-' + tasks.SHORT[name], task=name)
    try:
        found = factory.docker.call('image', 'inspect', spec['image'], '--format', '{{.Id}}').stdout.decode().strip()
        vm = factory.create(found, role='preflight')
        if vm.run_script('bash', CLEAN, timeout=60).exit_code:
            raise RuntimeError('Nonpublic task material present in image: ' + name)
    finally:
        factory.close()
    return dict(ref=spec['image'], id=found, clean=True)


def reverse_one(runtime, name, label, command, image, grade=tb2.grade):
    root = runtime.root / 'reverse' / tasks.SHORT[name] / label
    factory = runtime.factory('reverse-' + tasks.SHORT[name] + '-' + label, task=name)
    started = time.time()
    try:
        vm = factory.create(image, role='preflight')
        made = vm.run_script('bash', command, timeout=300)
        if made.exit_code:
            raise RuntimeError(f'The reverse candidate could not be made: {name}/{label}')
        claim(root / 'PUBLIC_LOCK.json', dict(utc=utc(), candidate=label, command=command, scores_read=False))
        rewards = []
        for folder in ('grading', 'grading2'):
            try:
                score = grade(vm, root / folder, root / 'PUBLIC_LOCK.json', tasks.task(name))
                rewards.append((score.get('rewards') or {}).get('reward'))
            except Exception as exc:
                rewards.append('failed: ' + type(exc).__name__)
    finally:
        factory.close()
    value = dict(utc=utc(), task=name, candidate=label, command=command, rewards=rewards,
                 passed=all(type(r) in (int, float) and r == 0 for r in rewards), seconds=round(time.time() - started, 1))
    claim(root / 'RESULT.json', value)
    return value


def run(runtime, grade=tb2.grade):
    images = {t: task_image(runtime, t) for t in pilot.TASKS}
    ids = {t: v['id'] for t, v in images.items()}
    claim(runtime.root / 'PREFLIGHT.json', dict(utc=utc(), passed=True, model_calls=0, native_scores=0, images=images,
                                                scientific_candidates_use_fresh_original_image=True))
    rows = [reverse_one(runtime, name, label, command, ids[name], grade)
            for name in pilot.TASKS for label, command in pilot.REVERSE[name].items()]
    passed = all(r['passed'] for r in rows)
    claim(runtime.root / 'REVERSE_CHECK.json', dict(
        utc=utc(), passed=passed, model_calls=0, rows=rows,
        rule='Every grading of every candidate must give native reward exactly 0; otherwise the run stops before any '
             'model request'))
    if not passed:
        raise RuntimeError('The grader did not give 0 to a wrong candidate; no model request is sent')
    return ids

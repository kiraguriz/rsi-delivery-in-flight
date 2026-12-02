"""Zero models, after approval and exclusive environment ownership.

1. Each task's image must be local (no automatic pull) and expose no grading material (the re-screen's check).
2. The grader's reverse check: each candidate in protocol.REVERSE is made in a fresh container of the task's image by a
   fixed public command and graded twice in a row, the way every position's candidate is (nothing removed between); all
   grades must be exactly 0. Anything else (a 1, or no binary reward, which is how opus-medium-note1's second gradings
   failed) stops the run before the first model request. The tests run only inside the grader; only rewards and timings
   are kept here.
"""
import time

from rsiagent_return_v3.records import claim, utc
from rsi_share_v33 import tb2
from . import protocol as p

CLEAN = 'test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock'


def task_image(runtime, name):
    spec = p.task(name)
    factory = runtime.factory('preflight-'+p.SHORT[name], task=name)
    try:
        found = factory.docker.call('image', 'inspect', spec['image'], '--format', '{{.Id}}').stdout.decode().strip()
        vm = factory.create(found, role='preflight')
        if vm.run_script('bash', CLEAN, timeout=60).exit_code:
            raise RuntimeError('Nonpublic task material present in image: '+name)
    finally:
        factory.close()
    return dict(ref=spec['image'], id=found, clean=True)


def reverse_one(runtime, name, label, command, image, grade=tb2.grade):
    root = runtime.root/'reverse'/p.SHORT[name]/label
    factory = runtime.factory('reverse-'+p.SHORT[name]+'-'+label, task=name)
    started = time.time()
    try:
        vm = factory.create(image, role='preflight')
        made = vm.run_script('bash', command, timeout=300)
        if made.exit_code:
            raise RuntimeError(f'The reverse candidate could not be made: {name}/{label}')
        claim(root/'PUBLIC_LOCK.json', dict(utc=utc(), candidate=label, command=command, scores_read=False))
        rewards = []
        for folder in ('grading', 'grading2'):
            try:
                score = grade(vm, root/folder, root/'PUBLIC_LOCK.json', p.task(name))
                rewards.append((score.get('rewards') or {}).get('reward'))
            except Exception as exc:
                rewards.append('failed: '+type(exc).__name__)
    finally:
        factory.close()
    value = dict(utc=utc(), task=name, candidate=label, command=command, rewards=rewards,
                 passed=all(type(r) in (int, float) and r == 0 for r in rewards), seconds=round(time.time()-started, 1))
    claim(root/'RESULT.json', value)
    return value


def reverse_check(runtime, images, grade=tb2.grade):
    rows = [reverse_one(runtime, name, label, command, images[name], grade)
            for name in p.TASKS for label, command in p.REVERSE[name].items()]
    passed = all(r['passed'] for r in rows)
    claim(runtime.root/'REVERSE_CHECK.json', dict(utc=utc(), passed=passed, model_calls=0, rows=rows,
        rule='Every grading of every candidate must give native reward exactly 0; otherwise the run stops before any model request'))
    if not passed:
        raise RuntimeError('The grader did not give 0 to a wrong candidate; no model request is sent')
    return rows


def run(runtime, grade=tb2.grade):
    images = {t: task_image(runtime, t) for t in p.TASKS}
    ids = {t: v['id'] for t, v in images.items()}
    claim(runtime.root/'PREFLIGHT.json', dict(utc=utc(), passed=True, model_calls=0, native_scores=0, images=images,
        scientific_candidates_use_fresh_original_image=True))
    reverse_check(runtime, ids, grade)
    return ids

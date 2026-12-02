"""Only called after approval and exclusive environment ownership; zero models.

Each screened task's pinned image must already be local (no automatic pull) and expose no grading material.
"""
from . import protocol as p
from rsiagent_return_v3.records import claim, utc

CLEAN = 'test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock'


def task_image(runtime, name):
    spec = p.task(name)
    factory = runtime.factory('preflight-'+name, task=name)
    try:
        found = factory.docker.call('image', 'inspect', spec['image'], '--format', '{{.Id}}').stdout.decode().strip()
        if not found.startswith('sha256:'):
            raise RuntimeError('Task image absent; no automatic pull: '+name)
        vm = factory.create(found, role='preflight')
        clean = vm.run_script('bash', CLEAN, timeout=60)
        if clean.exit_code:
            raise RuntimeError('Nonpublic task material present in image: '+name)
    finally:
        factory.close()
    return dict(ref=spec['image'], id=found, clean=True)


def run(runtime):
    images = {t: task_image(runtime, t) for t in p.TASKS}
    claim(runtime.root/'PREFLIGHT.json', dict(utc=utc(), passed=True, model_calls=0, native_scores=0, images=images,
        scientific_candidates_use_fresh_original_image=True))
    return {t: v['id'] for t, v in images.items()}

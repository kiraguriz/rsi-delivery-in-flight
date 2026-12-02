"""Only called after approval and exclusive environment ownership; zero models. Each task's image must be local (no automatic pull) and expose no grading material; the QEMU images must be the two the small library was checked on."""
from codex_cross_skill_v5_20261105 import protocol as qemu_protocol
from . import protocol as p
from rsiagent_return_v3.records import claim, utc

CLEAN = 'test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock'
LOADED = f'grep -qx {qemu_protocol.LIBRARY_PATH} /etc/ld.so.preload && test -x {qemu_protocol.LIBRARY_PATH}'


def task_image(runtime, name):
    spec = p.task(name)
    factory = runtime.factory('preflight-'+name, task=name)
    try:
        found = factory.docker.call('image', 'inspect', spec['image'], '--format', '{{.Id}}').stdout.decode().strip()
        vm = factory.create(found, role='preflight')
        if vm.run_script('bash', CLEAN, timeout=60).exit_code:
            raise RuntimeError('Nonpublic task material present in image: '+name)
        if name in p.QEMU_TASKS:
            if found != qemu_protocol.IMAGES[name]:
                raise RuntimeError('QEMU image is not the one the small library was checked on: '+name)
            if vm.run_script('bash', LOADED, timeout=60).exit_code:
                raise RuntimeError('The small library is not in place: '+name)
    finally:
        factory.close()
    return dict(ref=spec['image'], id=found, clean=True)


def run(runtime):
    images = {t: task_image(runtime, t) for t in p.TASKS}
    claim(runtime.root/'PREFLIGHT.json', dict(utc=utc(), passed=True, model_calls=0, native_scores=0, images=images,
        scientific_candidates_use_fresh_original_image=True))
    return {t: v['id'] for t, v in images.items()}

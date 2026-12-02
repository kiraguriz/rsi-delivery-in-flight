"""Only called after approval and exclusive environment ownership; zero models.

The pinned task images must already be local (no automatic pull), expose no grading material and hold the file the
public instructions name. Stage 1 then runs the native-score controls; stage 2 installs the peer skill and checks its
syntax in a fresh container of the receiving task's image, without running it.
"""
from . import controls, protocol as p, skill
from rsiagent_return_v3.records import claim, utc

CLEAN = 'test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock'
PUBLIC = ' && '.join('test -f '+f for f in p.PUBLIC_FILES)
LOADED = (f'grep -qx {p.LIBRARY_PATH} /etc/ld.so.preload && test -x {p.LIBRARY_PATH} && ! grep -q debian-security /etc/apt/sources.list '
          f'&& sha256sum {p.LIBRARY_PATH}')


def task_image(runtime, task):
    factory = runtime.factory('preflight-image-'+task, task=task)
    try:
        found = factory.docker.call('image', 'inspect', p.IMAGE_REFS[task], '--format', '{{.Id}}').stdout.decode().strip()
        if found != p.IMAGES[task]:
            raise RuntimeError('Pinned task image absent or changed; no automatic pull or substitute')
        vm = factory.create(found, role='preflight')
        if vm.run_script('bash', CLEAN, timeout=60).exit_code:
            raise RuntimeError('Nonpublic task material present in image')
        if vm.run_script('bash', PUBLIC, timeout=60).exit_code:
            raise RuntimeError('Files named by the public instruction are missing')
        library = vm.run_script('bash', LOADED, timeout=60)
        if library.exit_code or p.LIBRARY_SHA256 not in library.stdout:
            raise RuntimeError('The compatibility library or apt change is not in place as frozen')
    finally:
        factory.close()
    return dict(task=task, ref=p.IMAGE_REFS[task], id=found, clean=True, public_files=True, library=True)


def skill_install_check(runtime, peer):
    factory = runtime.factory('preflight-skill-install', task=p.TASK)
    try:
        vm = factory.create(p.TASK_IMAGE, role='preflight')
        installed = skill.install(vm, peer['files'])
        syntax = vm.run_script('bash', f'bash -n {p.SKILL_DIR}/run.sh && bash -n {p.SKILL_DIR}/selftest.sh && echo SYNTAX_OK',
                               timeout=60)
        result = dict(utc=utc(), passed=syntax.exit_code == 0 and 'SYNTAX_OK' in syntax.stdout, executed=False,
                      installed=installed, syntax_stdout=syntax.stdout[-2000:], model_calls=0)
        claim(factory.output/'SKILL_INSTALL_CHECK.json', result)
        if not result['passed']:
            raise RuntimeError('Peer skill does not install or parse in the receiving task image')
        return result
    finally:
        factory.close()


def run_source(runtime, *, control=controls.run):
    images = [task_image(runtime, p.SOURCE_TASK), task_image(runtime, p.TASK)]
    checked = control(runtime)
    claim(runtime.root/'PREFLIGHT.json', dict(utc=utc(), passed=True, model_calls=0, images=images,
        controls_passed=checked['passed'], scientific_candidates_use_fresh_original_image=True))


def run(runtime, peer):
    image = task_image(runtime, p.TASK)
    install = skill_install_check(runtime, peer)
    claim(runtime.root/'PREFLIGHT.json', dict(utc=utc(), passed=True, model_calls=0, native_scores=0, image=image,
        skill_install=install, scientific_candidates_use_fresh_original_image=True))

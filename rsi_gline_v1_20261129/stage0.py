"""Zero-model environmental checks, including two native grades of an untouched candidate."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import queue
import signal
import subprocess
import time
from urllib.parse import urlsplit
import uuid

from . import budget, fetch, images, plan, records

URL = r"""https?://[^\s)>\]"'`]+"""
HEAD = ['curl', '-sI', '--max-time', '20']
PY_HEAD = ('import sys,urllib.request,urllib.error\n'
           'class NoRedirect(urllib.request.HTTPRedirectHandler):\n'
           ' def redirect_request(self,*args): return None\n'
           'try:\n r=urllib.request.build_opener(NoRedirect()).open(urllib.request.Request(sys.argv[1],method="HEAD"),timeout=20); print(r.status)\n'
           'except urllib.error.HTTPError as e: print(e.code)')
# Only public names from this fixed vocabulary can enter an import command.
LIBRARIES = {'mteb': [('mteb', 'mteb'), ('sentence-transformers', 'sentence_transformers')],
             'caffe': [('caffe', 'caffe')],
             'hfmi': [('transformers', 'transformers'), ('transformer', 'transformers'), ('pytorch', 'torch'), ('torch', 'torch'),
                      ('huggingface_hub', 'huggingface_hub'), ('flask', 'flask')]}
VG_VERSION = ['valgrind', '--version']
VG_RUN = ['valgrind', '/bin/true']
CLONE_SECONDS = 300
STAGE_PREFIX = 'rsi-gline-stage0-'


def imports(short, instruction):
    words = instruction.lower().replace('_', '-')
    for label, module in LIBRARIES[short]:
        if re.search(r'(?<![a-z0-9])' + re.escape(label.replace('_', '-')) + r'(?![a-z0-9])', words):
            return ['python3', '-c', 'import ' + module]
    raise ValueError('Resolve the public library name before freezing: ' + short)


def hosts(instruction):
    return sorted({urlsplit(url).hostname.encode('idna').decode()
                   for url in re.findall(URL, instruction) if urlsplit(url).hostname})


def lock():
    fetched = records.read(fetch.RECEIPT)
    pulled = records.read(images.RECEIPT)['images']
    names = [name for name, _, _ in plan.CANDIDATES]
    if (fetched.get('commit') != fetch.COMMIT or [r['task'] for r in fetched['tasks']] != names
            or [r['task'] for r in pulled] != names or any(not r['digests'] for r in pulled)):
        raise ValueError('The nine pinned task and image receipts are required')
    rows = []
    for task, short, seconds in plan.CANDIDATES:
        spec = plan.task_spec(task)
        extra = dict(instruction_sha256=records.digest(Path(spec['dir'])/'instruction.md'))
        if short in LIBRARIES:
            extra['command'] = imports(short, spec['instruction'])
        if short == 'emv':
            extra['hosts'] = hosts(spec['instruction'])
        rows.append(dict(task=task, short=short, seconds=seconds, **extra))
    from . import judgment
    from rsi_share_v33 import tb2
    return dict(vm_start=[images.COLIMA, 'start', '--profile', 'tb2', '--cpu', '8', '--memory', '8'],
                vm_stop=[images.COLIMA, 'stop', '--profile', 'tb2'], pull=['pull','--platform','linux/amd64','<ref>'],
                clone_api='vm.make_verifier_executor(vm, hide_actor_memory=True)', clone_cleanup=tb2.CLEAN_TMP,
                reverse_api='rsi_bline_v1_20261114.preflight.reverse_one', head_args=['-o','/dev/null','-w','%{http_code}'],
                container_limits=['--cpus=1', '--memory=2g', '--platform', 'linux/amd64'],
                formal_split_seeds=plan.SEEDS, formal_judgment=judgment.RULE,
                screen_rules='8 paired integer grades, public clean, valid note, >=2 peers alive at ready and started before '
                             'source end, correct source, identical grades, leg Haiku <=0.40 and GROUP.seconds '
                             '<=2*task limit+600. Two valid passing groups and >=2 wrong peers. At most one '
                             'infrastructure replacement per task. Shift only after gates 1 and 4: >=7/8 '
                             'or >=14/16 to none, zero to medium. Stop at three; formal requires two.',
                schema='rsi-gline/1-stage0-lock', commit=fetch.COMMIT, tasks=rows,
                fetch_sha256=records.digest(fetch.RECEIPT), images_sha256=records.digest(images.RECEIPT),
                disk=images.DISK, min_free_bytes=images.MIN_FREE, reverse='true', clone='true',
                clone_timeout=CLONE_SECONDS, valgrind=[VG_VERSION, VG_RUN], url_regex=URL,
                head=HEAD, python_head=PY_HEAD, head_seconds=20, parallel=4, cpus=1, memory='2g',
                pressure_interval=1, predictions=plan.PREDICTIONS, screen_caps=budget.SCREEN_CAPS,
                round_caps=budget.ROUND_CAPS, rules=dict(false_positive='fail immediately', errors='one retry',
                clone_error='fail', valgrind_missing='not_in_image, not a failure', unreachable='fail', no_head_tools='untestable',
                missing_python='untestable', import_failed_without_kill_or_alarm='untestable',
                invalid_pressure_samples='untestable', killed_or_pressure='fail', disk_short='abort and resume'))


def result(status, reason, **fields):
    return dict(status=status, reason=reason, **fields)


class ContainerStartError(RuntimeError):
    """The shared factory failed while creating the probe container."""


@contextmanager
def observe_container_start(runtime):
    factory = runtime.factory

    def observed_factory(*args, **kwargs):
        instance = factory(*args, **kwargs)
        create = instance.create

        def observed_create(*args, **kwargs):
            try:
                return create(*args, **kwargs)
            except Exception as exc:
                raise ContainerStartError(str(exc)) from exc

        instance.create = observed_create
        return instance

    runtime.factory = observed_factory
    try:
        yield
    finally:
        runtime.factory = factory


def reverse(check):
    history = []
    for attempt in (1, 2):
        try:
            rewards = check(attempt)
        except ContainerStartError:
            rewards = ['container_start_failed']
        history.append(rewards)
        if any(type(x) in (int, float) and x == 1 for x in rewards):
            return result('fail', '评分有假阳性', attempts=history)
        if len(rewards) == 2 and all(type(x) in (int, float) and x == 0 for x in rewards):
            return result('pass', '两次均为零', attempts=history)
        if not any(isinstance(x, str) and (x == 'container_start_failed' or x.startswith('failed:')) for x in rewards):
            return result('fail', '评分结果无效，没有评分脚本或容器启动报错的证据', attempts=history)
    return result('fail', '评分或容器连续报错', attempts=history)


@contextmanager
def timeout(seconds):
    def alarm(*_):
        raise TimeoutError('Clone exceeded time limit')
    previous = signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def valgrind(run):
    version = run(VG_VERSION)
    if version.returncode == 127:
        return result('not_in_image', 'not_in_image', exit_code=127)
    if version.returncode:
        return result('fail', 'version failed', exit_code=version.returncode)
    code = run(VG_RUN).returncode
    return result('fail' if code else 'pass', 'valgrind /bin/true', exit_code=code)


def external(run, names):
    states = {}
    for host in names:
        url = 'https://' + host + '/'
        r = run([*HEAD, '-o', '/dev/null', '-w', '%{http_code}', url])
        if r.returncode == 127:
            r = run(['python3', '-c', PY_HEAD, url])
        status = r.stdout.strip()
        states[host] = ('untestable' if r.returncode == 127 else int(status)
                        if not r.returncode and re.fullmatch('[1-5][0-9]{2}', status) else 'unreachable')
    status = ('fail' if 'unreachable' in states.values() else
              'untestable' if not states or 'untestable' in states.values() else 'pass')
    return result(status, 'HEAD', hosts=states)


def parallel_probe(run, command, sample, *, interval=1):
    from threading import Barrier
    gate = Barrier(4)
    def worker():
        gate.wait(timeout=30)
        return run(command).returncode
    samples = []
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(worker) for _ in range(4)]
        while not all(j.done() for j in jobs):
            tick = time.monotonic()
            samples.append(sample())
            time.sleep(max(0., interval - (time.monotonic()-tick)))
        codes = [j.result() for j in jobs]
    samples.append(sample())  # Include counters after all import processes have exited.
    if any(s.get('oom_kill') for s in samples):
        status, reason = 'fail', 'task container oom_kill'
    elif any(s['valid'] and s['mode'] in ('soft', 'pause', 'hard') for s in samples):
        status, reason = 'fail', 'pressure alarm'
    elif not all(s['valid'] for s in samples):
        status, reason = 'untestable', 'pressure samples invalid'
    elif 127 in codes:
        status, reason = 'untestable', 'missing python'
    elif any(codes):
        status, reason = 'untestable', 'import failed without kill or alarm'
    else:
        status, reason = 'pass', '四容器并发导入'
    return result(status, reason, exit_codes=codes, samples=samples)


def check_task(row, ops):
    checks = {}
    def record(name, fn):
        start = time.monotonic()
        try:
            checks[name] = fn()
        except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as exc:
            checks[name] = result('fail', type(exc).__name__ + ': ' + str(exc)[:240])
        checks[name]['seconds'] = time.monotonic()-start
    start = time.monotonic()
    free = images.disk()
    checks['disk'] = result('pass', 'Docker 磁盘', free_bytes=free, seconds=time.monotonic()-start)
    record('reverse', lambda: reverse(ops.reverse))
    def clone():
        with timeout(CLONE_SECONDS):
            ops.clone()
        return result('pass', '克隆和清理完成')
    record('clone', clone)
    if row['short'] == 'cmhc':
        record('valgrind', lambda: valgrind(ops.run))
    if row['short'] == 'emv':
        record('external', lambda: external(ops.run, row['hosts']))
    if 'command' in row:
        record('parallel', lambda: ops.parallel(row['command']))
    return dict(task=row['task'], short=row['short'], checks=checks,
                status='fail' if any(c['status'] == 'fail' for c in checks.values()) else 'pass')


class Probes:
    def __init__(self, root, row, image):
        from rsi_ladder_v1_20261109.runtime import Runtime
        from opus_live_round_v1_20261109 import pressure
        pressure.PREFIX = STAGE_PREFIX
        self.task, self.image = row['task'], image
        root.mkdir(parents=True)
        self.runtime = Runtime(root, 'gline-stage0-'+row['short'], limits={}, deadline=time.time()+14400,
                               pressure_guard=lambda: None, clients=(None, None))
        self.monitor = pressure.Monitor(root, 'gline-stage0')

    def run(self, cmd):
        # Override image entrypoints. A fixed shell passes each argument unchanged.
        return images.call(images.DOCKER, 'run', '--name', STAGE_PREFIX+uuid.uuid4().hex,
                           '--rm', '--cpus=1', '--memory=2g', '--platform', 'linux/amd64',
                           '--entrypoint', '/bin/sh', self.image, '-c', 'exec "$@"', 'sh', *cmd, timeout=300)

    def parallel(self, command):
        # All four 2 GiB cgroups exist before any of the four imports is released.
        names = [STAGE_PREFIX+uuid.uuid4().hex for _ in range(4)]
        available = queue.SimpleQueue()
        try:
            for name in names:
                images.checked(images.DOCKER, 'run', '--detach', '--name', name, '--cpus=1', '--memory=2g',
                               '--platform', 'linux/amd64', '--entrypoint', '/bin/sh', self.image,
                               '-c', 'while :; do sleep 60; done')
                available.put(name)
            def run(cmd):
                name = available.get_nowait()
                return images.call(images.DOCKER, 'exec', name, '/bin/sh', '-c', 'exec "$@"', 'sh', *cmd,
                                   timeout=300)
            result = parallel_probe(run, command, self.sample)
            states = [json.loads(images.checked(images.DOCKER, 'inspect', '--format', '{{json .State}}', n))
                      for n in names]
            if any(not state['Running'] or state['OOMKilled'] for state in states):
                result.update(status='fail', reason='容器已退出或被 OOM 杀死')
            return result
        finally:
            clean_containers()

    def reverse(self, attempt):
        from rsi_bline_v1_20261114 import preflight
        with observe_container_start(self.runtime):
            image = preflight.task_image(self.runtime, self.task)
            if image['id'] != self.image:
                raise RuntimeError('Task image changed since pull')
            return preflight.reverse_one(self.runtime, self.task, f'empty-{attempt}', 'true', self.image)['rewards']

    def clone(self):
        factory = self.runtime.factory('clone', task=self.task)
        try:
            vm = factory.create(self.image, role='actor')
            verifier = vm.make_verifier_executor(vm, hide_actor_memory=True)
            try:
                if verifier('bash', 'true').exit_code:
                    raise RuntimeError('Clone clean-up failed')
            finally:
                verifier.close()
        finally:
            factory.close()

    def sample(self):
        frame = self.monitor.sampler()
        state = self.monitor.policy.update(frame)
        guests = frame.get('guest') or {}
        killed = [c['name'] for c in guests.get('containers') or () if c.get('name', '').startswith(STAGE_PREFIX)
                  and (c.get('memory.events') or {}).get('oom_kill', 0)]
        return dict(mode=state['mode'], reason=state.get('reason'), valid=state['valid'],
                    epoch=time.time(), guest=guests.get('meminfo_kB'), oom_kill=killed,
                    guest_vmstat=guests.get('vmstat'),
                    swap_IO_MiB_per_s=state.get('swap_IO_MiB_per_s'))


def clean_containers():
    def names():
        return images.checked(images.DOCKER, 'ps', '-a', '--format', '{{.Names}}',
                              '--filter', 'name=^/'+STAGE_PREFIX).splitlines()
    for name in names():
        if not name.startswith(STAGE_PREFIX):
            raise RuntimeError('Unexpected Docker name')
        images.checked(images.DOCKER, 'rm', '-f', name)
    if names():
        raise RuntimeError('Stage 0 containers remain')


def main():
    import task_limit_stall_v1_20261126 as stall
    from .records import verify_sources
    verify_sources()
    frozen = records.committed(plan.HERE / 'LOCK.stage0.json')
    if frozen != json.loads(json.dumps(lock())):
        raise ValueError('Stage 0 lock differs')
    auth = records.committed(plan.HERE / 'AUTHORIZATION.stage0.json')
    if auth.get('approved_by_user') is not True or auth.get('cell_id') != 'stage0' or not auth.get('user_approval_text'):
        raise ValueError('Missing stage 0 approval')
    if plan.STAGE0.exists():
        raise FileExistsError(plan.STAGE0)
    root = budget.OUT_ROOT / 'stage0' / records.digest(plan.HERE / 'LOCK.stage0.json')
    rows = []
    stall.adopt()
    with images.vm():
        os.environ.update(images.ENV)
        try:
            clean_containers()
            for row, image in zip(frozen['tasks'], records.read(images.RECEIPT)['images'], strict=True):
                if row['task'] != image['task'] or images.inspect(image['ref'])['id'] != image['id']:
                    raise ValueError('Image changed')
                path = root / (row['short'] + '.json')
                if not path.exists():
                    ops = Probes(root / uuid.uuid4().hex, row, image['id'])
                    try:
                        value = check_task(row, ops)
                    finally:
                        ops.runtime.close()
                        clean_containers()
                    records.once(path, value)
                rows.append(records.read(path))
        finally:
            clean_containers()
    records.once(plan.STAGE0, dict(schema='rsi-gline/1-stage0', tasks=rows,
                                   lock_sha256=records.digest(plan.HERE / 'LOCK.stage0.json')))


if __name__ == '__main__':
    plan.check_environment()
    main()

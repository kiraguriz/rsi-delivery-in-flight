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

from . import budget, fetch, images, plan, records, screen_clock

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
STAGE_PREFIX = 'rsi-hline2-env-'


def imports(short, instruction):
    words = instruction.lower().replace('_', '-')
    for label, module in LIBRARIES[short]:
        if re.search(r'(?<![a-z0-9])' + re.escape(label.replace('_', '-')) + r'(?![a-z0-9])', words):
            return ['python3', '-B', '-c', 'import ' + module]
    raise ValueError('Resolve the public library name before freezing: ' + short)


def hosts(instruction):
    return sorted({urlsplit(url).hostname.encode('idna').decode()
                   for url in re.findall(URL, instruction) if urlsplit(url).hostname})


def workdir(dockerfile):
    import posixpath
    from shlex import split
    current = None
    stages = {'scratch': '/'}
    stage = None
    for line in dockerfile.splitlines():
        fields = line.strip().split(None, 1)
        if not fields:
            continue
        if fields[0].upper() == 'FROM':
            if stage is not None:
                stages[stage] = current
            args = [v for v in split(fields[1]) if not v.startswith('--')] if len(fields) == 2 else []
            current = stages.get(args[0].lower()) if args else None
            stage = args[2].lower() if len(args) == 3 and args[1].upper() == 'AS' else None
        elif fields[0].upper() == 'WORKDIR':
            args = split(fields[1]) if len(fields) == 2 else []
            if len(args) == 1 and '$' not in args[0] and (current or posixpath.isabs(args[0])):
                current = posixpath.normpath(posixpath.join(current or '/', args[0]))
            else:
                current = None
    if current is None:
        raise ValueError('Cannot resolve final Dockerfile WORKDIR')
    return current


def lock(frozen=None):
    fetched = records.read(fetch.RECEIPT)
    names = [name for name, _, _ in plan.CANDIDATES]
    if fetched.get('commit') != fetch.COMMIT or [r['task'] for r in fetched['tasks']] != names:
        raise ValueError('Expected the pinned fetch receipt for all candidates')
    manifests = (fetch.pinned_manifests(fetched) if frozen is None else
                 {row['task']: row['files'] for row in frozen['tasks']})
    rows = []
    for task, short, seconds in plan.CANDIDATES:
        spec = plan.task_spec(task)
        folder = Path(spec['dir'])
        dockerfile = folder / 'environment' / 'Dockerfile'
        fetch.verify_folder(folder, manifests[task])
        extra = dict(files=manifests[task], workdir=workdir(dockerfile.read_text()), instruction_sha256=records.digest(folder/'instruction.md'), image=spec['image'],
                     dockerfile_sha256=records.digest(dockerfile))
        if short == 'emv':
            extra['hosts'] = hosts(spec['instruction'])
        if short in LIBRARIES:
            extra['command'] = imports(short, spec['instruction'])
        rows.append(dict(task=task, short=short, seconds=seconds, **extra))
    from . import judgment, muse_actor
    from rsi_share_v33 import tb2
    return dict(vm_start=[images.COLIMA, 'start', '--profile', 'tb2', '--cpu', '8', '--memory', '8'],
                vm_stop=[images.COLIMA, 'stop', '--profile', 'tb2'], pull=['pull','--platform','linux/amd64','<ref>'],
                clone_api='vm.make_verifier_executor(vm, hide_actor_memory=True)', clone_cleanup=tb2.CLEAN_TMP,
                reverse_api='rsi_bline_v1_20261114.preflight.reverse_one', head_args=['-o','/dev/null','-w','%{http_code}'],
                container_limits=['--cpus=1', '--memory=2g', '--platform', 'linux/amd64'],
                model_configs={p.name: records.digest(p) for p in (budget.MUSE_CONFIG, budget.HAIKU_CONFIG)},
                group_limits=dict(usd=budget.GROUP_USD, tokens=budget.GROUP_TOKENS, requests=budget.GROUP_REQUESTS),
                ledger_hard_caps=dict(muse=budget.MUSE_CEILING_USD, haiku=budget.HAIKU_CEILING_USD),
                local_count=dict(threshold='cached final UTF-8 JSON bytes <= min(input_hard_cap, context_window-output_cap)//2',
                                 block_types=sorted(muse_actor.KNOWN_BLOCKS)),
                wait_seconds=plan.WAIT_SECONDS, preflight_restarts=plan.PREFLIGHT_RESTARTS,
                formal_caps=dict(muse_usd=budget.FORMAL_MUSE_USD, haiku_usd_by_blocks=budget.FORMAL_HAIKU_USD,
                                 unknown_positions_max=plan.UNKNOWN_POSITIONS_MAX),
                workdir_rule='last stage WORKDIR, resolving relative paths; /app or a descendant',
                formal_split_seeds=plan.SEEDS, formal_judgment=judgment.RULE,
                screen_rules='Clean group, at most one confirmed unknown with both grades missing, all other grades '
                             'paired and identical. Note, >=2 eligible peers, correct source, leg Haiku <=0.55, '
                             'group seconds <=2*limit+600. Two passes and >=2 wrong peers. One infrastructure '
                             'replacement per task. Shift only if gates 1 and 4 passed and zero successes: medium.',
                schema='rsi-hline/2-screen-lock', commit=fetch.COMMIT, tasks=rows,
                fetch_sha256=records.digest(fetch.RECEIPT), pool_sha256=records.digest(plan.POOL),
                design_sha256=records.digest(plan.HERE.parent/'rsi_hline_design_v1_20261202/DESIGN.zh-CN.md'),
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
            except (images.InfrastructureError, OSError) as exc:
                exc.add_note('probe factory.create')
                raise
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
            r = run(['python3', '-B', '-c', PY_HEAD, url])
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
            if (isinstance(exc, images.InfrastructureError) or isinstance(exc, OSError) and not isinstance(exc, TimeoutError)
                    or any(m in str(exc).lower() for m in INFRA_ERRORS)):
                exc.add_note(f'environment check: {name}')
                raise
            checks[name] = result('fail', type(exc).__name__ + ': ' + str(exc)[:240])
        checks[name]['seconds'] = time.monotonic()-start
    start = time.monotonic()
    free = images.disk()
    checks['disk'] = result('pass', 'Docker 磁盘', free_bytes=free, seconds=time.monotonic()-start)
    if 'workdir' in row:
        wd = row['workdir']
        checks['workdir'] = result('pass' if wd == '/app' or wd.startswith('/app/') else 'fail', wd)
        if checks['workdir']['status'] == 'fail':
            return dict(task=row['task'], short=row['short'], checks=checks, status='fail')
    record('reverse', lambda: reverse(ops.reverse))
    def clone():
        with timeout(CLONE_SECONDS):
            ops.clone()
        return result('pass', '克隆和清理完成')
    record('clone', clone)
    if row['short'] == 'cmhc':
        record('valgrind', lambda: valgrind(ops.run))
    if row.get('hosts'):
        record('external', lambda: external(ops.run, row['hosts']))
    if 'command' in row:
        record('parallel', lambda: ops.parallel(row['command']))
    return dict(task=row['task'], short=row['short'], checks=checks,
                status='fail' if any(c['status'] == 'fail' for c in checks.values()) else 'pass')


class Probes:
    def __init__(self, root, row, image):
        from rsi_ladder_v1_20261109.runtime import Runtime
        from . import cleanup
        cleanup.adopt()
        from opus_live_round_v1_20261109 import pressure
        pressure.PREFIX = STAGE_PREFIX
        self.task, self.image = row['task'], image
        root.mkdir(parents=True)
        self.runtime = Runtime(root, 'hline2-env-'+row['short'], limits={}, deadline=time.time()+screen_clock.timeout(14400),
                               pressure_guard=lambda: None, clients=(None, None))
        self.monitor = pressure.Monitor(root, 'hline2-env')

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
                raise images.InfrastructureError('Task image changed since pull')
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


def snapshot(frozen):
    rows = []
    started = {records.read(p).get('operation') for p in (budget.OUT_ROOT/'screen-clock').glob('*/START.json')}
    for row in frozen['tasks']:
        folder = images.directory(row['short'])
        path = folder / 'ENVIRONMENT.json'
        status = 'unchecked'
        if path.exists():
            env = records.read(path)
            if (env['task'] != row['task'] or env['lock_sha256'] != records.digest(plan.STAGE0)
                    or env['image_sha256'] != records.digest(folder / 'IMAGE.json')
                    or env['status'] not in ('pass', 'fail')):
                raise ValueError('Environment record differs from lock')
            status = env['status']
        rows.append(dict(row, status=status, environment_started='environment '+row['short'] in started))
    return dict(tasks=rows)


def ensure(row):
    import task_limit_stall_v1_20261126 as stall
    path = images.directory(row['short']) / 'ENVIRONMENT.json'
    if path.exists():
        return records.read(path)
    images.host_room(budget.OUT_ROOT)
    stall.adopt()
    spec = plan.task_spec(row['task'])
    fetch.verify_folder(Path(spec['dir']), row['files'])
    dockerfile = Path(spec['dir']) / 'environment/Dockerfile'
    if records.digest(dockerfile) != row['dockerfile_sha256'] or spec['image'] != row['image']:
        raise ValueError('Environment input changed since fetch')
    if workdir(dockerfile.read_text()) != row['workdir']:
        raise ValueError('Locked working directory changed')
    with images.vm():
        os.environ.update(images.ENV)
        images.disk()
        pinned = images.pin(row)
        images.disk()
        root = budget.OUT_ROOT / 'environment' / row['short'] / uuid.uuid4().hex
        ops = Probes(root, row, pinned['id'])
        try:
            clean_containers()
            value = check_task(row, ops)
        finally:
            try:
                ops.runtime.close()
            finally:
                clean_containers()
        # The shared Docker wrapper hides stderr in exceptions. Never classify a
        # daemon/disk failure as a task failure, including a transient one.
        for line in (root/'DOCKER_EVENTS.jsonl').read_text().splitlines() if (root/'DOCKER_EVENTS.jsonl').exists() else ():
            event = json.loads(line)
            detail = str(event.get('stderr', '')).lower()
            if event.get('kind') == 'docker_transport_timeout' or any(marker in detail for marker in INFRA_ERRORS) or images.storage_full(event):
                raise images.InfrastructureError(f"{event.get('operation')}: {detail[-1000:]}, disk={event.get('vm_free_bytes')}/{event.get('host_free_bytes')}")
        images.checked(images.DOCKER, 'info')
        images.disk()
        images.host_room(budget.OUT_ROOT)
    records.once(path, dict(value, lock_sha256=records.digest(plan.STAGE0),
                            image_sha256=records.digest(path.with_name('IMAGE.json'))))
    return records.read(path)


INFRA_ERRORS = images.INFRA_ERRORS

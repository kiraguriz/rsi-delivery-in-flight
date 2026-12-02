"""Zero-model acceptance of the four-position layout on the real 6 CPU / 6 GiB VM.

Four original Git images start 40 s apart (the production StartGate), run the two public
APT installs used by real Actors, install the public Git fixture, then all four run the
original scripted verifier path at once (isolated read-only command plus the fixed public
probe), and every candidate is archived with the production rootfs exporter. No model,
network client or native grader is used. Limits: 8 containers, 900 s work + 300 s cleanup.
"""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from rsiagent_return_v3.bootstrap import activate
activate()
from rsiagent_return_v3.records import claim, save, sha, utc
from opus_git_probe_fix_20261102 import probe
from opus_transfer_hybrid_20261102.environment import ENV
from opus_transfer_hybrid_20261102.runtime import Docker as BaseDocker, configure_actor
from opus_hybrid_calibration_20261102.transport import Haiku
from opus_hybrid_calibration_20261102.oracles import git_observation
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_resource_admission_v2_20261103.admission import PressureMonitor
from shared_nrp_v1_49.pressure import cached_guard
from core.verifier import VerifierSession, verify_agentic
from core.trace import ArtifactSink
from llm.client import install_transport
from rsi_share_v33 import lanes, fence, tb2
from claude_platform_v1.client import Result
from . import protocol as p
from .runtime import Runtime as V6Runtime
from .campaign import StartGate
from .runner import admit_host, LOCKS, COLIMA

RUN_ID = 'opus-conc-check1'
OUTPUT = p.BASE/RUN_ID
ADMISSION_ROOT = p.BASE/(RUN_ID+'-admission')
ZERO = dict(budget_usd=0, max_requests=0, max_tokens=0)
WORK, TOTAL, MAX_CONTAINERS = 900, 1200, 8
ISOLATED_CODE = 'sleep 30; id -u'
SCRIPTS = {
    'N': 'set -e\nexport DEBIAN_FRONTEND=noninteractive\napt-get update\napt-get install -y git python3 openssh-server\ngit --version\npython3 --version\n/usr/sbin/sshd -V 2>&1\n',
    'M': 'set -e\nexport DEBIAN_FRONTEND=noninteractive\napt-get update\napt-get install -y git nginx openssh-server\ngit --version\nnginx -v 2>&1\n/usr/sbin/sshd -V 2>&1\n',
}


class Budget:
    def __init__(self, root):
        self.root, self.start = Path(root), time.time()
        self.work_end, self.total_end = self.start+WORK, self.start+TOTAL
        self.cleanup = False
        self.creations = self.serial = 0
        self.lock = threading.RLock()

    def allowance(self, requested):
        remaining = (self.total_end if self.cleanup else self.work_end)-time.time()
        if remaining <= 0:
            raise TimeoutError('Zero-model work/cleanup deadline reached')
        return min(requested, remaining)

    def command(self, args, *, data=None, timeout=60, check=True, container=False):
        with self.lock:
            if container:
                if self.cleanup or self.creations >= MAX_CONTAINERS:
                    raise RuntimeError('Cumulative container limit; no replacement guest')
                self.creations += 1
            self.serial += 1
            root = self.root/'COMMANDS'/f'{self.serial:04d}'
        duration = self.allowance(timeout)
        claim(root/'REQUEST.json', dict(utc=utc(), argv=args, timeout=duration, cleanup=self.cleanup,
            container_creation=container, cumulative_containers=self.creations))
        if data is not None:
            (root/'STDIN.raw').write_bytes(data)
        try:
            result = subprocess.run(args, input=data, capture_output=True, timeout=duration, env={**os.environ, **ENV})
        except (subprocess.TimeoutExpired, OSError) as exc:
            for name, value in [('STDOUT.raw', getattr(exc, 'stdout', None)), ('STDERR.raw', getattr(exc, 'stderr', None))]:
                (root/name).write_bytes(value or b'')
            claim(root/'ERROR.json', dict(type=type(exc).__name__, detail=str(exc)))
            raise
        (root/'STDOUT.raw').write_bytes(result.stdout)
        (root/'STDERR.raw').write_bytes(result.stderr)
        claim(root/'RESULT.json', dict(utc=utc(), returncode=result.returncode))
        if check and result.returncode:
            raise RuntimeError('Control command failed: '+str(args[:4]))
        return result


class Docker(BaseDocker):
    def __init__(self, budget):
        super().__init__(budget.root/'DOCKER_EVENTS.jsonl')
        self.budget = budget

    def call(self, *args, data=None, timeout=180, check=True):
        return self.budget.command(['/opt/homebrew/bin/docker', '--context', 'colima-tb2', *args],
            data=data, timeout=min(timeout, 180), check=check, container=args[0] in ('run', 'create'))


class Runtime(V6Runtime):
    def guard(self):
        if self.stop.is_set():
            raise RuntimeError('Zero-model stop requested')
        self.budget.allowance(1)
        cached_guard(self.root/'PRESSURE.json', self.run_id, timeout=30)


class Scripted:
    cfg = dict(max_output_tokens=128000)

    def __init__(self):
        self.n = 0

    def generate(self, **kwargs):
        self.n += 1
        if self.n == 1:
            action = dict(lang='bash', code=ISOLATED_CODE)
        elif self.n == 2:
            action = dict(lang='bash', code='rsi-calibration-probe \'{"op":"git_workflow"}\'')
        elif self.n == 3:
            action = dict(lang='verifier-report', code='VERDICT: UNVERIFIED\nSynthetic engineering transport only; no model judgment.')
        else:
            raise RuntimeError('Synthetic generation limit reached')
        return Result('synthetic-'+str(self.n), dict(cost={'estimated_usd': 0}), dict(stop_reason='tool_use',
            content=[dict(type='tool_use', id='step-'+str(self.n), name='program', input=action)]))


def position(runtime, docker, gate, ready, index, arm):
    name = f'cap{index+1}-{arm}'
    gate.wait(index, runtime.guard)
    root = runtime.root/'positions'/name
    claim(root/'START.json', dict(utc=utc(), epoch=time.time(), index=index, arm=arm))
    vm = runtime.factory(name, docker=docker).create(p.IMAGE, role='target')
    out = dict(name=name, arm=arm, container=vm.name, start=time.time())
    try:
        claim(root/'INSTALL_INPUT.json', dict(script=SCRIPTS[arm], public_install_only=True))
        trace = vm.run_script('bash', SCRIPTS[arm], timeout=300)
        (root/'INSTALL_OUTPUT.raw').write_text(trace.stdout)
        out.update(install_exit=trace.exit_code, install_seconds=trace.secs, install_end=time.time())
        if trace.exit_code:
            raise RuntimeError('Public install failed: '+name)
        fixture = vm.run_script('bash', (probe.HERE/'git_fixture.sh').read_text(), timeout=120)
        claim(root/'FIXTURE.json', dict(stdout=fixture.stdout, exit_code=fixture.exit_code))
        if fixture.exit_code:
            raise RuntimeError('Public fixture failed: '+name)
        ready.wait(timeout=runtime.budget.allowance(600))
        if ready.broken:
            raise RuntimeError('Concurrent verifier barrier broken')
        client = Scripted()
        backend = Haiku(root/'transport', run_id=RUN_ID, client=client, guard=runtime.guard,
                        lane='cap-'+name, **ZERO, max_seconds=150)
        with runtime.mutex:
            runtime.backends.append(backend)
        session = VerifierSession()
        out['verifier_start'] = time.time()
        try:
            with lanes.scope(lanes.Lane('cap-'+name, backend.chat), 'zero-model', name, p.SEED):
                verdict, _ = verify_agentic(p.task()['instruction'], vm, configure_actor(150),
                    sink=ArtifactSink(str(root/'public')), session=session, wall_budget=150, iters_budget=4)
        finally:
            session.close_executor()
        out['verifier_end'] = time.time()
        inspection = root/'public/verifier_agent/inspection_001/segment_000/iter_01'
        meta = json.loads((inspection/'trace_meta.json').read_text())
        text = (inspection/'trace.txt').read_text()
        raw = (vm.factory.output/'WORKLOAD_PROBES/01/STDOUT.raw').read_text()
        observed = git_observation(raw)
        out.update(verdict=verdict, generations=client.n, isolated=meta,
            isolated_executed=meta.get('exit_code') == 0 and meta.get('secs', 0) >= 30 and text.strip().startswith('0'),
            publication_works=bool(observed['publication_works']))
        if verdict != 'unverified' or client.n != 3 or not out['isolated_executed'] or not out['publication_works']:
            raise RuntimeError('Concurrent verifier route not established: '+name)
        return out
    except BaseException:
        ready.abort()
        raise
    finally:
        try:
            out['archive'] = preserve_rootfs(vm, root/'candidate', 'BEFORE_GRADING')
        finally:
            out['end'] = time.time()
            claim(root/'RESULT.json', out)


def ledgers():
    out = {}
    for provider, path in p.LEDGERS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            out[provider] = dict(count=db.execute('SELECT COUNT(*) FROM calls').fetchone()[0],
                own_calls=db.execute('SELECT COUNT(*) FROM calls WHERE run_id=?', (RUN_ID,)).fetchone()[0])
    return out


def main():
    if OUTPUT.exists():
        raise RuntimeError('Engineering identity consumed; no overwrite/replay')
    os.environ.update(ENV); os.umask(0o077)
    def deny(*args, **kwargs): raise RuntimeError('No host model/network connection in engineering process')
    socket.socket.connect = deny; socket.socket.connect_ex = deny
    runtime = monitor = awake = None; owned = False; errors = []; failure = None; results = []; stopped = False
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f = stack.enter_context(path.open('r+')); fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        initial = ledgers()
        admission_root = ADMISSION_ROOT/time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
        try:
            admission = admit_host(admission_root)
        except BaseException as exc:
            claim(admission_root/'FAILURE.json', dict(utc=utc(), type=type(exc).__name__, detail=str(exc)[:1200],
                run_identity_unused=True, vm_started=False))
            return 1
        OUTPUT.mkdir(mode=0o700); budget = Budget(OUTPUT)
        claim(OUTPUT/'WORK_START.json', dict(utc=utc(), epoch=budget.start, pid=os.getpid(), work_seconds=WORK,
            total_seconds=TOTAL, max_containers=MAX_CONTAINERS, ledgers=initial,
            host_admission=dict(path=str(admission_root), result=admission)))
        def status(stage): save(OUTPUT/'STATUS.json', dict(utc=utc(), stage=stage, pid=os.getpid(), creations=budget.creations))
        try:
            config = Path.home()/'.colima/tb2/colima.yaml'
            (OUTPUT/'COLIMA_BEFORE.yaml').write_bytes(config.read_bytes())
            owned = True; awake = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
            status('starting_vm')
            budget.command([COLIMA, 'start', '--profile', 'tb2', '--cpu', str(p.VM_CPUS), '--memory', str(p.VM_GIB)], timeout=300)
            (OUTPUT/'COLIMA_AFTER.yaml').write_bytes(config.read_bytes())
            docker = Docker(budget)
            if docker.call('ps', '-a', '--format', '{{.Names}}').stdout.strip():
                raise RuntimeError('Foreign guests preserved')
            listed = [json.loads(x) for x in budget.command([COLIMA, 'list', '--json']).stdout.decode().splitlines()]
            if not any(x['name'] == 'tb2' and x['status'] == 'Running' and x['memory'] == p.VM_GIB*1024**3
                       and x['cpus'] == p.VM_CPUS for x in listed):
                raise RuntimeError('Actual VM configuration mismatch')
            monitor = PressureMonitor(OUTPUT, RUN_ID); monitor.start(); status('vm_warm_baseline')
            claim(OUTPUT/'VM_ADMISSION.json', monitor.settle(budget.allowance))
            runtime = Runtime(OUTPUT, RUN_ID, limits=ZERO, deadline=budget.work_end+900, clients=(None, None))
            runtime.budget = budget
            signal.signal(signal.SIGTERM, lambda *_: runtime.stop.set()); signal.signal(signal.SIGINT, lambda *_: runtime.stop.set())
            if docker.call('image', 'inspect', p.IMAGE, '--format', '{{.Id}}').stdout.decode().strip() != p.IMAGE:
                raise RuntimeError('Pinned original image absent')
            fence.install_program_guard(); tb2.install_guest_checks(); install_transport(lanes.Router())
            status('four_positions')
            gate = StartGate(4, p.STAGGER_SECONDS); ready = threading.Barrier(4)
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(position, runtime, docker, gate, ready, i, 'N' if i % 2 == 0 else 'M') for i in range(4)]
                try:
                    results = [f.result() for f in futures]
                except BaseException:
                    runtime.stop.set(); ready.abort()
                    raise
            claim(OUTPUT/'FOUR_POSITION_RESULT.json', dict(utc=utc(), positions=results, model_http=0, native_scores=0))
        except BaseException as exc:
            failure = dict(utc=utc(), type=type(exc).__name__, detail=str(exc)[:1200]); claim(OUTPUT/'FAILURE.json', failure)
        finally:
            budget.cleanup = True; status('cleanup'); install_transport(None)
            if runtime:
                try: runtime.close()
                except BaseException as exc: errors.append('Runtime: '+str(exc)[:300])
            if monitor:
                try: monitor.close()
                except BaseException as exc: errors.append('Monitor: '+str(exc)[:300])
            resources = runtime.resources.snapshot() if runtime else None
            if owned:
                try:
                    remaining = budget.command(['/opt/homebrew/bin/docker', '--context', 'colima-tb2', 'ps', '-a', '--format', '{{.Names}}'])
                    if remaining.stdout.strip() or resources and resources['leases']:
                        raise RuntimeError('Guest/lease remains; scene preserved')
                    budget.command([COLIMA, 'stop', '--profile', 'tb2'], timeout=180)
                    state = budget.command([COLIMA, 'status', '--profile', 'tb2'], check=False)
                    stopped = state.returncode != 0 and b'not running' in state.stdout+state.stderr
                except BaseException as exc: errors.append('Environment: '+str(exc)[:300])
            if awake:
                try: awake.terminate(); awake.wait(timeout=5)
                except BaseException as exc: errors.append('Awake: '+str(exc))
            final = ledgers(); elapsed = time.time()-budget.start
            if final != initial: errors.append('Provider ledgers changed')
            if elapsed > TOTAL: errors.append('Original 20-minute ceiling exceeded')
            passed = bool(len(results) == 4 and not failure and not errors and stopped)
            claim(OUTPUT/'CLEANUP.json', dict(passed=not errors and stopped, errors=errors, vm_stopped=stopped,
                resources=resources, ledgers=final, ledger_unchanged=final == initial, elapsed_seconds=elapsed,
                cumulative_containers=budget.creations))
            status('passed' if passed else 'stopped_requires_review')
    claim(OUTPUT/'TERMINAL.json', dict(utc=utc(), passed=passed, failure=failure, errors=errors, locks_released=True,
        model_http=0, native_scores=0, no_automatic_scientific_run=True))
    return 0 if passed else 1


def audit():
    """Readiness from raw controller files and pressure counters only."""
    from capacity_validation_v1.telemetry import aggregate, host_delta
    read = lambda name: json.loads((OUTPUT/name).read_text())
    terminal, cleanup, start = read('TERMINAL.json'), read('CLEANUP.json'), read('WORK_START.json')
    rows = [json.loads(s) for s in (OUTPUT/'PRESSURE_EVENTS.jsonl').read_text().splitlines()]
    frames = [r['frame'] for r in rows]; stats = aggregate(frames)
    rates = [d['swap_IO_MiB_per_s'] for a, b in zip(frames, frames[1:]) if (d := host_delta(a, b))]
    def count(frame, marker):
        return sum(marker in c.get('name', '') for c in frame.get('guest', {}).get('containers', []))
    actors = max(count(f, '-target-') for f in frames)
    verifiers = max(count(f, '-verifier-') for f in frames)
    four = read('FOUR_POSITION_RESULT.json')['positions'] if (OUTPUT/'FOUR_POSITION_RESULT.json').exists() else []
    spans = [(x['verifier_start'], x['verifier_end']) for x in four if 'verifier_end' in x]
    overlap = (min(e for _, e in spans)-max(s for s, _ in spans)) if len(spans) == 4 else None
    checks = dict(runtime_passed=terminal['passed'], four_positions=len(four) == 4,
        installs=all(x.get('install_exit') == 0 for x in four) and len(four) == 4,
        isolated_commands=all(x.get('isolated_executed') for x in four) and len(four) == 4,
        public_workflow=all(x.get('publication_works') for x in four) and len(four) == 4,
        archives=all(x.get('archive', {}).get('includes_filesystem') for x in four) and len(four) == 4,
        four_actor_containers_at_once=actors >= 4, four_verifiers_at_once=verifiers >= 4,
        verifier_sessions_overlap=overlap is not None and overlap > 0,
        all_pressure_valid=all(r['state']['valid'] for r in rows),
        no_hard_stop=all(r['state']['mode'] != 'hard' for r in rows),
        no_oom=all(not c['oom'] and not c['oom_kill'] for c in stats['containers'].values()),
        resources_clear=not cleanup['resources']['leases'] and not cleanup['resources']['runs'],
        vm_stopped=cleanup['vm_stopped'], locks_released=terminal['locks_released'],
        zero_models=cleanup['ledger_unchanged'] and all(v['own_calls'] == 0 for v in cleanup['ledgers'].values()),
        within_ceiling=cleanup['elapsed_seconds'] <= TOTAL, containers_within_cap=cleanup['cumulative_containers'] <= MAX_CONTAINERS,
        host_baseline=bool(start['host_admission']['result'].get('passed')), vm_baseline=read('VM_ADMISSION.json')['passed'])
    files = {str(f): dict(sha256=sha(f), bytes=f.stat().st_size) for f in sorted(OUTPUT.rglob('*')) if f.is_file()}
    claim(p.HERE/'CAPACITY_RAW_MANIFEST.json', dict(utc=utc(), files=files))
    result = dict(utc=utc(), run_id=RUN_ID, passed=all(checks.values()), checks=checks,
        vm_memory_gib=p.VM_GIB, vm_cpus=p.VM_CPUS, concurrent_positions=4, stagger_seconds=p.STAGGER_SECONDS,
        peak_actor_containers=actors, peak_verifier_containers=verifiers, verifier_overlap_seconds=overlap,
        elapsed_seconds=cleanup['elapsed_seconds'], cumulative_containers=cleanup['cumulative_containers'],
        model_http=0, native_scores=0, pressure=stats,
        swap=dict(samples=len(rates), max_MiBps=max(rates) if rates else None,
                  over_8=sum(x > 8 for x in rates), over_32=sum(x > 32 for x in rates)),
        pauses=sum(r['state']['mode'] == 'pause' for r in rows),
        positions=[{k: x.get(k) for k in ('name', 'arm', 'install_seconds', 'verifier_start', 'verifier_end')} for x in four],
        raw_files=len(files), raw_bytes=sum(v['bytes'] for v in files.values()),
        limits='Zero-model install, fixture, verifier and archive load; no model latency, long chain or verifier judgment')
    claim(p.RESOURCE_ACCEPTANCE, result)
    print(json.dumps({k: result[k] for k in ('passed', 'checks', 'elapsed_seconds', 'peak_actor_containers',
        'peak_verifier_containers', 'swap', 'pauses')}, ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--start', action='store_true'); parser.add_argument('--audit', action='store_true')
    args = parser.parse_args()
    if args.start: raise SystemExit(main())
    elif args.audit: raise SystemExit(audit())
    else: parser.error('Use --start or --audit for this bounded zero-model attempt')

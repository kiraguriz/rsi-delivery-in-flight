import argparse
import contextlib
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import threading
import time
from types import SimpleNamespace

from rsiagent_return_v3.bootstrap import activate
activate()
from rsiagent_return_v3.records import claim, event, save, sha, utc
from opus_git_static_ready_20261102 import protocol as old
from opus_git_probe_fix_20261102 import probe
from opus_git_probe_fix_20261102.runtime import Runtime as FixedRuntime
from opus_transfer_hybrid_20261102.environment import ENV
from opus_transfer_hybrid_20261102.runtime import Docker as BaseDocker, configure_actor
from opus_hybrid_calibration_20261102.transport import Haiku
from opus_hybrid_calibration_20261102.oracles import git_observation
from shared_nrp_v1_49.pressure import PressureMonitor, cached_guard
from core.verifier import VerifierSession, verify_agentic
from core.trace import ArtifactSink
from llm.client import install_transport
from rsi_share_v33 import lanes, fence, tb2
from claude_platform_v1.client import Result

HERE = Path(__file__).resolve().parent
RUN_ID = 'opus-git-probe-check1'
OUTPUT = old.BASE / RUN_ID
LOCKS = (old.BASE/'DUAL_APPROACH.lock', Path.home()/'.config/research-nrp/request.lock')
ZERO = dict(budget_usd=0, max_requests=0, max_tokens=0)


def ledger_snapshot():
    result = {}
    for provider, path in old.LEDGERS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            result[provider] = dict(count=db.execute('SELECT COUNT(*) FROM calls').fetchone()[0],
                own_calls=db.execute('SELECT COUNT(*) FROM calls WHERE run_id=?', (RUN_ID,)).fetchone()[0],
                historical=[dict(x) for x in db.execute('SELECT id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE id=?', (old.UNKNOWN_IDS[provider],))])
    return result


class Budget:
    def __init__(self, root, start=None):
        self.root = Path(root)
        self.start = time.time() if start is None else start
        self.work_end, self.total_end = self.start+600, self.start+900
        self.cleanup = False
        self.creations = self.serial = 0
        self.lock = threading.RLock()

    def allowance(self, requested):
        remaining = (self.total_end if self.cleanup else self.work_end)-time.time()
        if remaining <= 0:
            raise TimeoutError('Original zero-model work/cleanup deadline reached')
        return min(requested, remaining)

    def command(self, args, *, data=None, timeout=60, check=True, container=False):
        with self.lock:
            if container:
                if self.cleanup or self.creations >= 2:
                    raise RuntimeError('Cumulative two-container limit; no replacement guest')
                self.creations += 1
            self.serial += 1
            root = self.root/'COMMANDS'/f'{self.serial:04d}'
        duration = self.allowance(timeout)
        claim(root/'REQUEST.json', dict(utc=utc(), argv=args, timeout=duration,
            cleanup=self.cleanup, container_creation=container, cumulative_containers=self.creations))
        if data is not None:
            (root/'STDIN.raw').write_bytes(data)
        try:
            result = subprocess.run(args, input=data, capture_output=True, timeout=duration,
                env={**os.environ, **ENV})
        except (subprocess.TimeoutExpired, OSError) as exc:
            for name, value in [('STDOUT.raw',getattr(exc,'stdout',None)),('STDERR.raw',getattr(exc,'stderr',None))]:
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
        return self.budget.command(['/opt/homebrew/bin/docker','--context','colima-tb2',*args],
            data=data, timeout=min(timeout,180), check=check, container=args[0] in ('run','create'))
    def absent(self, name):
        result = self.call('ps','-a','--filter','name=^/'+name+'$','--format','{{.Names}}',timeout=20)
        return not result.stdout.strip()


class Runtime(FixedRuntime):
    def guard(self):
        if self.stop.is_set():
            raise RuntimeError('Zero-model stop requested')
        self.budget.allowance(1)
        cached_guard(self.root/'PRESSURE.json', self.run_id, timeout=10)


def checked(vm, code, root, label, timeout=60, expected=0):
    claim(root/(label+'_INPUT.json'), dict(code=code, lang='bash', expected_exit=expected))
    trace = vm.run_script('bash', code, timeout=timeout)
    (root/(label+'_OUTPUT.raw')).write_text(trace.stdout)
    claim(root/(label+'_RESULT.json'), dict(exit_code=trace.exit_code, seconds=trace.secs))
    if trace.exit_code != expected:
        raise RuntimeError(label+' failed')
    return trace


def scenarios(runtime, factory, vm):
    root = runtime.root/'acceptance'
    account = checked(vm, 'id -un ubuntu; id -u ubuntu; test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock', root, 'ORIGINAL_ACCOUNT')
    lines = account.stdout.splitlines()
    if lines != ['ubuntu','1000']:
        raise RuntimeError('Original image account contract changed before fixture installation')
    checked(vm, (probe.HERE/'git_fixture.sh').read_text(), root, 'INSTALL_FIXTURE', timeout=240)

    class Scripted:
        cfg = dict(max_output_tokens=128000)
        def __init__(self): self.n=0
        def generate(self, **kwargs):
            self.n += 1
            if self.n == 2:
                checked(vm, 'chmod 644 /git/server/hooks/post-receive', root, 'DISABLE_HOOK')
            if self.n <= 2:
                action = dict(lang='bash', code='rsi-calibration-probe \'{"op":"git_workflow"}\'')
            elif self.n == 3:
                action = dict(lang='verifier-report', code='VERDICT: UNVERIFIED\nScripted transport only; no model judgment.')
            else:
                raise RuntimeError('Unexpected synthetic generation; no model fallback')
            return Result('synthetic-'+str(self.n), dict(cost={'estimated_usd':0}),
                dict(stop_reason='tool_use', content=[dict(type='tool_use',id='program-'+str(self.n),name='program',input=action)]))

    client = Scripted()
    backend = Haiku(root/'transport', run_id=RUN_ID, client=client, guard=runtime.guard,
        lane='zero-model', **ZERO, max_seconds=240)
    runtime.backends.append(backend)
    session = VerifierSession()
    try:
        with lanes.scope(lanes.Lane('zero-model',backend.chat),'zero-model','acceptance',2026110208):
            verdict, _ = verify_agentic(old.task()['instruction'], vm, configure_actor(240),
                sink=ArtifactSink(str(root/'public')), session=session, wall_budget=240, iters_budget=4)
        if client.n != 3 or verdict != 'unverified':
            raise RuntimeError('Original verifier execution chain did not complete')
    finally:
        session.close_executor()
    observations = []
    for ordinal, wanted in [(1,True),(2,False)]:
        directory = factory.output/'WORKLOAD_PROBES'/f'{ordinal:02d}'
        raw = (directory/'STDOUT.raw').read_text()
        metadata = json.loads((directory/'RESULT.json').read_text())
        observed = git_observation(raw)
        passed = metadata['identity_established'] and metadata['observed_uid']==1000 and observed['publication_works'] is wanted
        if not wanted:
            passed = passed and all(observed[k]['status']==200 and observed[k]['body']=='hello world' for k in ('first','second'))
        observations.append(dict(ordinal=ordinal,expected_publication=wanted,passed=passed,observed=observed))
        if not passed:
            raise RuntimeError('Positive/negative real workflow was not distinguished')

    # A separate controlled diagnostic in the same owned candidate, no new guest.
    checked(vm, 'usermod -l probe_disabled_ubuntu ubuntu', root, 'HIDE_ACCOUNT')
    try:
        absent = checked(vm, 'id -u ubuntu', root, 'ABSENT_ACCOUNT', expected=1)
        trace = probe.execute_probe(vm,'git_workflow',SimpleNamespace())
        missing = trace.exit_code != 0 and 'PROBE_UNVERIFIED' in trace.stdout
        if not missing:
            raise RuntimeError('Missing account was not retained as incomplete evidence')
        (root/'MISSING_ACCOUNT_TRACE.raw').write_text(trace.stdout)
    finally:
        checked(vm, 'usermod -l ubuntu probe_disabled_ubuntu', root, 'RESTORE_ACCOUNT')
    value = dict(utc=utc(),passed=True,observations=observations,missing_account_incomplete=True,
        original_account_checked_before_fixture=True,synthetic_generations=client.n,model_http=0,
        original_framework_and_fixed_runtime=True,native_scores=0,total_container_cap=2)
    claim(root/'RESULT.json', value)
    return value


def archive(vm, budget):
    root = budget.root/'candidate';root.mkdir()
    raw = root/'FINAL.tar';compressed=root/'FINAL.tar.gz'
    vm.factory.docker.call('export','--output',str(raw),vm.name,timeout=120)
    with raw.open('rb') as source, gzip.open(compressed,'xb',compresslevel=1) as target:
        while block := source.read(1024*1024):
            budget.allowance(1);target.write(block)
    info=dict(path=str(compressed),tar_bytes=raw.stat().st_size,tar_sha256=sha(raw),
        compressed_bytes=compressed.stat().st_size,compressed_sha256=sha(compressed),includes_process_memory=False)
    claim(root/'FINAL.json', info)
    raw.unlink()


def check():
    auth = json.loads((HERE/'AUTHORIZATION.json').read_text())
    if auth.get('approved_by_user') is not True or auth.get('run_id') != RUN_ID or auth.get('maximum_containers_total') != 2 or auth.get('total_seconds') != 900:
        raise RuntimeError('Exact zero-model authorization missing')
    for name,h in json.loads((HERE/'FREEZE.json').read_text())['files'].items():
        if sha(name) != h: raise RuntimeError('Frozen source drift: '+name)
    if OUTPUT.exists(): raise RuntimeError('Run identity consumed; no clock reset')
    return auth


def main():
    auth=check();os.environ.update(ENV);os.umask(0o077)
    def no_network(*args,**kwargs): raise RuntimeError('Host model/network connections forbidden in this zero-model process')
    socket.socket.connect=no_network;socket.socket.connect_ex=no_network
    runtime=monitor=awake=None;vm=None;failure=None;errors=[];owned=False;result=None
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            handle=stack.enter_context(path.open('r+'));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        OUTPUT.mkdir(mode=0o700);budget=Budget(OUTPUT);initial=ledger_snapshot()
        claim(OUTPUT/'WORK_START.json',dict(utc=utc(),epoch=budget.start,work_deadline=budget.work_end,
            total_deadline=budget.total_end,pid=os.getpid(),authorization=auth,ledgers=initial))
        def status(stage):save(OUTPUT/'STATUS.json',dict(utc=utc(),stage=stage,pid=os.getpid(),cumulative_containers=budget.creations))
        try:
            before=budget.command(['/opt/homebrew/bin/colima','status','--profile','tb2'],check=False)
            if before.returncode==0 or b'not running' not in before.stdout+before.stderr:
                raise RuntimeError('VM was not confirmed stopped; no ownership')
            owned=True;awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
            status('starting_environment')
            budget.command(['/opt/homebrew/bin/colima','start','--profile','tb2','--cpu','6','--memory','10'],timeout=180)
            docker=Docker(budget)
            if docker.call('ps','-a','--format','{{.Names}}').stdout.strip():
                raise RuntimeError('Foreign guests present; preserved')
            monitor=PressureMonitor(OUTPUT,RUN_ID);monitor.start()
            runtime=Runtime(OUTPUT,RUN_ID,limits=ZERO,deadline=budget.work_end,clients=(None,None))
            runtime.budget=budget
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set())
            signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            factory=runtime.factory('probe',docker=docker)
            image=docker.call('image','inspect',old.IMAGE,'--format','{{.Id}}').stdout.decode().strip()
            if image!=old.IMAGE:raise RuntimeError('Pinned image unavailable; no image substitution')
            vm=factory.create(image,role='preflight')
            fence.install_program_guard();tb2.install_guest_checks();install_transport(lanes.Router())
            status('real_zero_model_acceptance');result=scenarios(runtime,factory,vm)
        except BaseException as exc:
            failure=dict(type=type(exc).__name__,detail=str(exc),utc=utc())
            claim(OUTPUT/'FAILURE.json',failure)
        finally:
            install_transport(None);budget.cleanup=True
            if vm is not None:
                try:archive(vm,budget)
                except BaseException as exc:
                    vm.factory.preserve_scene=True
                    errors.append('Archive: '+str(exc))
            if runtime:
                try:runtime.close()
                except BaseException as exc:errors.append('Runtime cleanup: '+str(exc))
            if monitor:
                try:monitor.close()
                except BaseException as exc:errors.append('Pressure cleanup: '+str(exc))
            resources=None
            if runtime:
                try:resources=runtime.resources.snapshot()
                except BaseException as exc:errors.append('Resource evidence: '+str(exc))
            stopped=False
            if owned:
                try:
                    after=budget.command(['/opt/homebrew/bin/docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'])
                    claim(OUTPUT/'GUESTS_AFTER.json',dict(empty=not after.stdout.strip(),stdout=after.stdout.decode()))
                    if after.stdout.strip() or resources and resources['leases']:
                        raise RuntimeError('Guest/lease absence not established; preserve scene')
                    budget.command(['/opt/homebrew/bin/colima','stop','--profile','tb2'],timeout=120)
                    state=budget.command(['/opt/homebrew/bin/colima','status','--profile','tb2'],check=False)
                    stopped=state.returncode!=0 and b'not running' in state.stdout+state.stderr
                except BaseException as exc:errors.append('Environment cleanup: '+str(exc))
            if awake:
                try:awake.terminate();awake.wait(timeout=5)
                except BaseException as exc:errors.append('Awake cleanup: '+str(exc))
            final=None
            try:final=ledger_snapshot()
            except BaseException as exc:errors.append('Ledger evidence: '+str(exc))
            if final!=initial:errors.append('Provider ledger changed during zero-model window')
            elapsed=time.time()-budget.start
            if elapsed>900:errors.append('15-minute total ceiling exceeded')
            passed=bool(result and not failure and not errors and stopped and budget.creations==2)
            claim(OUTPUT/'CLEANUP.json',dict(utc=utc(),passed=stopped and not errors,errors=errors,resources=resources,
                vm_stopped=stopped,elapsed_seconds=elapsed,ledgers=final,ledger_unchanged=final==initial,cumulative_containers=budget.creations))
            status('passed' if passed else 'stopped_requires_review')
    claim(OUTPUT/'TERMINAL.json',dict(utc=utc(),passed=passed,failure=failure,errors=errors,locks_released=True,
        model_http=0,native_scores=0,no_automatic_scientific_run=True))
    return 0 if passed else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--start',action='store_true');parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    if args.start:raise SystemExit(main())
    elif args.check:print(json.dumps(check(),ensure_ascii=False))
    else:parser.error('Use --check or the explicitly authorized --start')

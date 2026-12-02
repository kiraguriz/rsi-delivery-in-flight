"""Two original images, simultaneous public APT work, zero models/scores."""
import argparse
import contextlib
import fcntl
import gzip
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

from opus_git_probe_validation_20261102.run import Budget, Docker, ZERO
from opus_git_static_v3_20261102 import protocol as old
from opus_transfer_hybrid_20261102.environment import ENV
from rsiagent_return_v3.records import claim, save, sha, utc
from shared_nrp_v1_49.pressure import cached_guard
from .runtime import Runtime as ParentRuntime
from .admission import host_baseline, PressureMonitor
from .resources import VM_GIB

HERE = Path(__file__).resolve().parent
RUN_ID = 'opus-resource-check1'
OUTPUT = old.BASE/RUN_ID
LOCKS = (old.BASE/'DUAL_APPROACH.lock', Path.home()/'.config/research-nrp/request.lock')
SCRIPTS = {
    'N': 'set -e\nexport DEBIAN_FRONTEND=noninteractive\napt-get update\napt-get install -y git python3 openssh-server\ngit --version\npython3 --version\n/usr/sbin/sshd -V 2>&1\n',
    'M': 'set -e\nexport DEBIAN_FRONTEND=noninteractive\napt-get update\napt-get install -y git nginx openssh-server\ngit --version\nnginx -v 2>&1\n/usr/sbin/sshd -V 2>&1\n',
}


class Runtime(ParentRuntime):
    def guard(self):
        if self.stop.is_set(): raise RuntimeError('Zero-model stop requested')
        self.budget.allowance(1)
        cached_guard(self.root/'PRESSURE.json', self.run_id, timeout=30)


def ledgers():
    out = {}
    for provider, path in old.LEDGERS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            out[provider] = dict(count=db.execute('SELECT COUNT(*) FROM calls').fetchone()[0],
                own_calls=db.execute('SELECT COUNT(*) FROM calls WHERE run_id=?',(RUN_ID,)).fetchone()[0],
                historical=[dict(r) for r in db.execute('SELECT id,state,reserved_tokens,reserved_usd,actual_tokens,estimated_usd FROM calls WHERE id=?',(old.UNKNOWN_IDS[provider],))])
    return out


def archive(vm, budget):
    root = vm.factory.output/'candidate'; root.mkdir(exist_ok=True)
    tar = root/'FINAL.tar'; packed = root/'FINAL.tar.gz'
    vm.factory.docker.call('export','--output',str(tar),vm.name,timeout=120)
    with tar.open('rb') as source, gzip.open(packed,'xb',compresslevel=1) as target:
        while block := source.read(1024*1024):
            budget.allowance(1); target.write(block)
    claim(root/'FINAL.json',dict(tar_sha256=sha(tar),tar_bytes=tar.stat().st_size,
        compressed_sha256=sha(packed),compressed_bytes=packed.stat().st_size,includes_process_memory=False))
    tar.unlink()


def workload(runtime, guests, budget):
    barrier = threading.Barrier(2)
    def install(arm, vm):
        root = vm.factory.output
        claim(root/'WORKLOAD_INPUT.json',dict(script=SCRIPTS[arm],public_install_only=True))
        barrier.wait(timeout=20); started = time.time()
        claim(root/'WORKLOAD_START.json',dict(epoch=started,utc=utc()))
        trace = vm.run_script('bash', SCRIPTS[arm], timeout=240)
        (root/'WORKLOAD_OUTPUT.raw').write_text(trace.stdout)
        result = dict(utc=utc(),start=started,end=time.time(),exit_code=trace.exit_code,seconds=trace.secs)
        claim(root/'WORKLOAD_RESULT.json',result)
        if trace.exit_code: raise RuntimeError('Public install failed in '+arm)
        return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(install,arm,vm) for arm,vm in guests.items()]
        while not all(f.done() for f in futures):
            budget.allowance(1)
            state = json.loads((runtime.root/'PRESSURE.json').read_text())
            if state['mode']=='hard' or runtime.stop.is_set():
                runtime.stop.set()
                for vm in guests.values():
                    vm.factory.docker.call('kill',vm.name,timeout=20,check=False)
                raise RuntimeError('Active zero-model work stopped: '+state['reason'])
            time.sleep(.5)
        results = [f.result() for f in futures]
    overlap = min(r['end'] for r in results)-max(r['start'] for r in results)
    if overlap <= 0: raise RuntimeError('Install workloads did not overlap')
    for arm,vm in guests.items():
        check = vm.run_script('bash','id -u ubuntu; test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock',timeout=30)
        claim(vm.factory.output/'PUBLIC_BOUNDARY.json',dict(exit_code=check.exit_code,stdout=check.stdout))
        if check.exit_code or check.stdout.strip()!='1000': raise RuntimeError('Original boundary/account changed')
    return dict(passed=True,overlap_seconds=overlap,results=results,models=0,native_scores=0)


def check():
    auth = json.loads((HERE/'ENGINEERING_AUTHORIZATION.json').read_text())
    if auth['run_id']!=RUN_ID or auth['maximum_containers_total']!=2 or auth['total_seconds']!=900:
        raise RuntimeError('Wrong bounded engineering authorization')
    for name,h in json.loads((HERE/'ENGINEERING_FREEZE.json').read_text())['files'].items():
        if sha(name)!=h: raise RuntimeError('Frozen input drift: '+name)
    if OUTPUT.exists(): raise RuntimeError('Engineering identity consumed; no overwrite/replay')
    return auth


def main():
    auth=check(); os.environ.update(ENV); os.umask(0o077)
    def deny(*args,**kwargs): raise RuntimeError('No host model/network connection in engineering process')
    socket.socket.connect=deny;socket.socket.connect_ex=deny
    runtime=monitor=awake=None;owned=False;guests={};errors=[];failure=None;result=None;stopped=False
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f=stack.enter_context(path.open('r+'));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        OUTPUT.mkdir(mode=0o700);budget=Budget(OUTPUT);initial=ledgers()
        claim(OUTPUT/'WORK_START.json',dict(utc=utc(),epoch=budget.start,pid=os.getpid(),authorization=auth,
            work_deadline=budget.work_end,total_deadline=budget.total_end,ledgers=initial))
        def status(stage):save(OUTPUT/'STATUS.json',dict(utc=utc(),stage=stage,pid=os.getpid(),creations=budget.creations))
        try:
            before=budget.command(['/opt/homebrew/bin/colima','status','--profile','tb2'],check=False)
            if before.returncode==0 or b'not running' not in before.stdout+before.stderr:
                raise RuntimeError('VM not confirmed stopped; no ownership')
            status('host_baseline')
            claim(OUTPUT/'HOST_ADMISSION.json',host_baseline(OUTPUT/'HOST_BASELINE.jsonl',budget.allowance))
            config=Path.home()/'.colima/tb2/colima.yaml'
            (OUTPUT/'COLIMA_BEFORE.yaml').write_bytes(config.read_bytes())
            owned=True;awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
            status('starting_vm')
            budget.command(['/opt/homebrew/bin/colima','start','--profile','tb2','--cpu','6','--memory',str(VM_GIB)],timeout=180)
            (OUTPUT/'COLIMA_AFTER.yaml').write_bytes(config.read_bytes())
            docker=Docker(budget)
            if docker.call('ps','-a','--format','{{.Names}}').stdout.strip():raise RuntimeError('Foreign guests preserved')
            memory=budget.command(['/opt/homebrew/bin/colima','list','--json'])
            profiles=[json.loads(x) for x in memory.stdout.decode().splitlines()]
            if not any(x['name']=='tb2' and x['status']=='Running' and x['memory']==VM_GIB*1024**3 for x in profiles):
                raise RuntimeError('Actual VM memory mismatch')
            monitor=PressureMonitor(OUTPUT,RUN_ID);monitor.start();status('vm_warm_baseline')
            claim(OUTPUT/'VM_ADMISSION.json',monitor.settle(budget.allowance))
            runtime=Runtime(OUTPUT,RUN_ID,limits=ZERO,deadline=budget.work_end,clients=(None,None));runtime.budget=budget
            signal.signal(signal.SIGTERM,lambda *_:runtime.stop.set());signal.signal(signal.SIGINT,lambda *_:runtime.stop.set())
            if docker.call('image','inspect',old.IMAGE,'--format','{{.Id}}').stdout.decode().strip()!=old.IMAGE:
                raise RuntimeError('Pinned original image absent')
            for arm in ('N','M'):
                guests[arm]=runtime.factory('install-'+arm,docker=docker).create(old.IMAGE,role='actor')
            status('parallel_public_installs');result=workload(runtime,guests,budget)
            claim(OUTPUT/'WORKLOAD_RESULT.json',result)
        except BaseException as exc:
            failure=dict(utc=utc(),type=type(exc).__name__,detail=str(exc));claim(OUTPUT/'FAILURE.json',failure)
        finally:
            budget.cleanup=True;status('cleanup')
            if monitor:
                try:monitor.close()
                except BaseException as exc:errors.append('Monitor: '+str(exc))
            for vm in guests.values():
                try:archive(vm,budget)
                except BaseException as exc:
                    vm.factory.preserve_scene=True;errors.append('Archive: '+str(exc))
            if runtime:
                try:runtime.close()
                except BaseException as exc:errors.append('Runtime: '+str(exc))
            resources=runtime.resources.snapshot() if runtime else None
            if owned:
                try:
                    remaining=budget.command(['/opt/homebrew/bin/docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'])
                    if remaining.stdout.strip() or resources and resources['leases']:raise RuntimeError('Guest/lease remains; scene preserved')
                    budget.command(['/opt/homebrew/bin/colima','stop','--profile','tb2'],timeout=120)
                    state=budget.command(['/opt/homebrew/bin/colima','status','--profile','tb2'],check=False)
                    stopped=state.returncode!=0 and b'not running' in state.stdout+state.stderr
                except BaseException as exc:errors.append('Environment: '+str(exc))
            else:stopped=True
            if awake:
                try:awake.terminate();awake.wait(timeout=5)
                except BaseException as exc:errors.append('Awake: '+str(exc))
            final=ledgers();elapsed=time.time()-budget.start
            if final!=initial:errors.append('Provider ledgers changed')
            if elapsed>900:errors.append('Original 15-minute ceiling exceeded')
            passed=bool(result and not failure and not errors and stopped and budget.creations==2)
            claim(OUTPUT/'CLEANUP.json',dict(passed=not errors and stopped,errors=errors,vm_stopped=stopped,
                resources=resources,ledgers=final,ledger_unchanged=final==initial,elapsed_seconds=elapsed,
                cumulative_containers=budget.creations))
            status('passed' if passed else 'stopped_requires_review')
    claim(OUTPUT/'TERMINAL.json',dict(utc=utc(),passed=passed,failure=failure,errors=errors,locks_released=True,
        model_http=0,native_scores=0,no_automatic_scientific_run=True))
    return 0 if passed else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--start',action='store_true');parser.add_argument('--check',action='store_true');args=parser.parse_args()
    if args.start:raise SystemExit(main())
    elif args.check:print(json.dumps(check(),ensure_ascii=False))
    else:parser.error('Use --check or --start for this bounded zero-model attempt')

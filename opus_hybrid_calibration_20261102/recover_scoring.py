"""Two supplemental native grades from preserved candidates; zero model requests.

Original containers were cleaned after a concurrency-guard bug. Exact rootfs
archives survive. Restore files, recreate base public image environment, restart
nginx, verify task-config/page hashes, then grade once. These are reconstructed
environment scores, never backfilled as original-container observations.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import tarfile
import time

from . import protocol as p
from .launch import Runtime
from .runner import read,checked_script,own_unsettled
from .financial_audit import audit
from opus_transfer_hybrid_20261102.resource_smoke import command,LOCKS,COLIMA
from opus_transfer_hybrid_20261102.environment import ENV
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.prepare import verify_files
from shared_nrp_v1_49.pressure import PressureMonitor
from rsi_share_v33 import tb2

BASE=p.ROOT
SOURCE=BASE/'segments/002'
ROOT=BASE/'segments/003-scoring'
PATHS=['etc/nginx/nginx.conf','etc/nginx/conf.d/benchmark-site.conf','var/www/html/index.html','var/www/html/404.html']


def task_files(archive):
    import hashlib
    with tarfile.open(archive,'r:gz') as t:
        return {name:hashlib.sha256(t.extractfile(name).read()).hexdigest() for name in PATHS}


def main():
    os.umask(0o077);os.environ.update(ENV)
    scope=read(p.HERE/'SCORING_RECOVERY_FREEZE.json');verify_files(scope['files'])
    assert scope['original_deadline']==p.AUTH['deadline_epoch']
    assert read(SOURCE/'CLEANUP.json')['passed'] is True
    assert read(SOURCE/'LIVE_PUBLIC_REVIEW.json')['scores_read'] is False
    before=audit(p.RUN_ID);assert before['tokens_plus_risk']==before['known_tokens']
    ROOT.mkdir(parents=True,exist_ok=False)
    claim(ROOT/'START.json',dict(utc=utc(),pid=os.getpid(),original_clock=p.AUTH['work_start_epoch'],
        original_deadline=p.AUTH['deadline_epoch'],models_authorized=False,model_http_before=before['http'],
        positions=['N','L'],native_grades_max=2,source_review_sha256=sha(SOURCE/'LIVE_PUBLIC_REVIEW.json')))
    runtime=monitor=None;owned=False;failure=None;errors=[];results=[]
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            handle=stack.enter_context(path.open('r+'));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=command(ROOT,'VM_BEFORE',[COLIMA,'status','--profile','tb2'],check=False)
        if state.returncode==0 or 'not running' not in (state.stdout+state.stderr).lower():raise RuntimeError('VM already owned')
        try:
            if time.time()>=p.AUTH['deadline_epoch']-1800:raise RuntimeError('Insufficient original time')
            owned=True;command(ROOT,'VM_START',[COLIMA,'start','--profile','tb2','--cpu','6','--memory','10'],timeout=300)
            guests=command(ROOT,'GUESTS_BEFORE',['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'])
            if guests.stdout.strip():raise RuntimeError('Foreign guest scene preserved')
            monitor=PressureMonitor(ROOT,p.RUN_ID);monitor.start()
            runtime=Runtime(ROOT,p.RUN_ID,limits=p.LIMITS,deadline=p.AUTH['deadline_epoch'],clients=(None,None))
            for position in ('N','L'):
                runtime.guard();origin=SOURCE/'positions'/position;dest=ROOT/'positions'/position
                assert not (origin/'RESULT.json').exists() and not (origin/'grading').exists()
                archive=origin/'candidate/BEFORE_GRADING.tar.gz';meta=read(origin/'candidate/BEFORE_GRADING.json')
                if sha(archive)!=meta['compressed_sha256']:raise RuntimeError('Preserved candidate archive changed')
                expected=task_files(archive)
                factory=runtime.factory('restore-'+position,task=p.TASKS[1])
                cfg=json.loads(factory.docker.call('image','inspect',p.IMAGE_IDS[p.TASKS[1]],'--format','{{json .Config}}').stdout)
                claim(dest/'BASE_IMAGE_CONFIG.json',cfg)
                tag='rsi-scoring-recovery:'+p.RUN_ID+'-'+position.lower();args=['import','--platform','linux/amd64']
                for item in cfg.get('Env') or []:args+=['--change','ENV '+item]
                args+=[str(archive),tag]
                imported=factory.docker.call(*args,timeout=180)
                factory.images.add(tag)
                claim(dest/'IMPORT.json',dict(utc=utc(),image=tag,image_id=imported.stdout.decode().strip(),archive_sha256=meta['compressed_sha256']))
                vm=factory.create(tag,role='target')
                try:
                    import hashlib
                    observed={name:hashlib.sha256(vm.fetch_file('/'+name)[0]).hexdigest() for name in PATHS}
                    if observed!=expected:raise RuntimeError('Restored task artifact differs')
                    claim(dest/'FILES_VERIFIED.json',dict(utc=utc(),expected=expected,observed=observed,passed=True,
                        original_public_lock_sha256=sha(origin/'PUBLIC_LOCK.json')))
                    # The original process memory was not archived. Restart only
                    # the already-installed server, with unchanged config/pages.
                    checked_script(vm,'rm -f /run/nginx.pid; nginx -t && nginx; curl --silent --show-error --noproxy "*" --max-time 10 http://127.0.0.1:8080/',dest/'SERVICE_RESTART.json',timeout=60)
                    after={name:hashlib.sha256(vm.fetch_file('/'+name)[0]).hexdigest() for name in PATHS}
                    if after!=expected:raise RuntimeError('Startup changed task artifact')
                    claim(dest/'RESTORED_PUBLIC_LOCK.json',dict(utc=utc(),files=after,original_lock_sha256=sha(origin/'PUBLIC_LOCK.json'),
                        mechanism_review_sha256=sha(SOURCE/'LIVE_PUBLIC_REVIEW.json'),scores_read=False,
                        reconstructed_environment=True,original_process_memory_preserved=False))
                    score=tb2.grade(vm,dest/'grading',dest/'RESTORED_PUBLIC_LOCK.json',p.public_task(p.TASKS[1]))
                    claim(dest/'RESULT.json',dict(utc=utc(),position=position,score=score,reconstructed_environment=True,
                        original_native_score_still_missing=True,model_calls=0))
                    results.append(position)
                finally:vm.close()
        except BaseException as exc:
            failure=dict(utc=utc(),type=type(exc).__name__,detail=str(exc)[:2000]);claim(ROOT/'FAILURE.json',failure)
        finally:
            if runtime:
                try:runtime.close()
                except BaseException as exc:errors.append(str(exc)[:500])
            if monitor:monitor.close()
            guests=command(ROOT,'GUESTS_AFTER',['docker','--context','colima-tb2','ps','-a','--format','{{.Names}}'],check=False)
            resources=runtime.resources.snapshot() if runtime else None
            if owned and guests.returncode==0 and not guests.stdout.strip() and (not resources or not resources['leases']):
                command(ROOT,'VM_STOP',[COLIMA,'stop','--profile','tb2'],timeout=180)
            else:errors.append('Guest absence not established; scene retained')
            state=command(ROOT,'VM_AFTER',[COLIMA,'status','--profile','tb2'],check=False)
            stopped=state.returncode!=0 and 'not running' in (state.stdout+state.stderr).lower()
            if not stopped:errors.append('VM stop not verified')
            claim(ROOT/'CLEANUP.json',dict(utc=utc(),passed=not errors,errors=errors,resources=resources,vm_stopped=stopped))
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            handle=stack.enter_context(path.open('r+'));fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    after=audit(p.RUN_ID)
    if before!=after:raise RuntimeError('Scoring recovery changed model ledger')
    claim(ROOT/'TERMINAL.json',dict(utc=utc(),results=results,failure=failure,cleanup_errors=errors,locks_free=True,
        model_http_added=0,model_ledger_unchanged=True,original_clock=p.AUTH['work_start_epoch'],original_deadline=p.AUTH['deadline_epoch']))
    return 1 if failure or errors else 0


if __name__=='__main__':raise SystemExit(main())

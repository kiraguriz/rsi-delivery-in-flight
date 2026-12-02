"""Post-run verification from bounded controller files and original raw counters."""
import gzip
import hashlib
import json
from pathlib import Path
from . import run
from capacity_validation_v1.telemetry import aggregate,host_delta
from rsiagent_return_v3.records import claim,sha,utc


def main():
    root=run.OUTPUT
    read=lambda name:json.loads((root/name).read_text())
    terminal=read('TERMINAL.json');cleanup=read('CLEANUP.json');start=read('WORK_START.json')
    if not terminal['passed']:raise RuntimeError('Runtime failed; preserve it as a failed attempt')
    rows=[json.loads(s) for s in (root/'PRESSURE_EVENTS.jsonl').read_text().splitlines()]
    frames=[r['frame'] for r in rows];stats=aggregate(frames)
    peak=max(len(f.get('guest',{}).get('containers',[])) for f in frames)
    originals=[]
    for arm in ('N','M'):
        candidate=root/'positions'/('install-'+arm)/'candidate'
        info=json.loads((candidate/'FINAL.json').read_text());packed=candidate/'FINAL.tar.gz'
        h=hashlib.sha256();size=0
        with gzip.open(packed,'rb') as stream:
            while data:=stream.read(1024*1024):h.update(data);size+=len(data)
        if h.hexdigest()!=info['tar_sha256'] or size!=info['tar_bytes'] or sha(packed)!=info['compressed_sha256']:
            raise RuntimeError('Original rootfs archive integrity failed')
        originals.append(dict(arm=arm,**info))
    creates=[]
    for f in sorted((root/'COMMANDS').glob('*/REQUEST.json')):
        value=json.loads(f.read_text())
        if value['container_creation']:creates.append(value)
    work=read('WORKLOAD_RESULT.json')
    checks=dict(runtime_passed=terminal['passed'],real_parallel_overlap=work['overlap_seconds']>0,
        two_cumulative_containers=len(creates)==cleanup['cumulative_containers']==2,
        two_guests_observed=peak==2,all_pressure_valid=all(r['state']['valid'] for r in rows),
        no_hard_stop=all(r['state']['mode']!='hard' for r in rows),
        no_guest_oom=all(not c['oom'] and not c['oom_kill'] for c in stats['containers'].values()),
        resource_reservation=cleanup['resources']['task_memory_cap_mb']==6144 and not cleanup['resources']['memory_overcommit'],
        resources_clear=not cleanup['resources']['leases'] and not cleanup['resources']['runs'],
        vm_stopped=cleanup['vm_stopped'],locks_released=terminal['locks_released'],
        within_15minutes=cleanup['elapsed_seconds']<=900,
        zero_models=cleanup['ledgers']==start['ledgers'] and all(v['own_calls']==0 for v in cleanup['ledgers'].values()),
        host_baseline=read('HOST_ADMISSION.json')['passed'],vm_baseline=read('VM_ADMISSION.json')['passed'])
    files={str(f):dict(sha256=sha(f),bytes=f.stat().st_size) for f in sorted(root.rglob('*')) if f.is_file()}
    claim(run.HERE/'ENGINEERING_RAW_MANIFEST.json',dict(utc=utc(),files=files))
    result=dict(utc=utc(),run_id=run.RUN_ID,passed=all(checks.values()),checks=checks,
        elapsed_seconds=cleanup['elapsed_seconds'],parallel_install_overlap_seconds=work['overlap_seconds'],
        actual_parallel_installs=True,actual_three_guest_peak=False,vm_memory_gib=8,
        cumulative_containers=2,peak_guests=peak,model_http=0,native_scores=0,
        pressure=stats,rootfs=originals,raw_files=len(files),raw_bytes=sum(v['bytes'] for v in files.values()),
        limits='Two public installation workloads only; third live checker and long model chain remain untested')
    claim(run.HERE/'ENGINEERING_AUDIT.json',result)
    print(json.dumps({k:result[k] for k in ['passed','checks','elapsed_seconds','parallel_install_overlap_seconds','raw_files','raw_bytes']},ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())

"""Exclusive, finite, zero-model capacity probe. Never runs alongside an experiment."""
from __future__ import annotations
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import statistics
import time
import tomllib
from .telemetry import BASE,OUT,DOCKER,COLIMA,command,sample,save,append,utc,aggregate,host_delta

HERE=Path(__file__).resolve().parent
OLD=BASE/'shared-nrp-v1_7'
TASKS=BASE/'tb2-screen15-preparation/tasks'
RUN=OUT/'probe01'
LABEL='research.capacity.run'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_text())

def verify_freeze():
    freeze=load(HERE/'FREEZE.json')
    for path,value in freeze['files'].items():
        if sha(path)!=value:raise RuntimeError('Frozen capacity input changed: '+path)
    return freeze

def idle_status(status):
    if status.get('stage')!='closed' or not status.get('finished_utc'):
        raise RuntimeError('Prior manager must close normally, after the entire Opus run')
    if status.get('containers',{}).get('leases') or status.get('containers',{}).get('runs'):
        raise RuntimeError('Prior container ownership remains active')
    if status.get('request_resources',{}).get('slots')!=0:
        raise RuntimeError('Prior API occupancy is not zero')
    runs=status.get('runs',{})
    if 'opus-s4' not in runs or runs['opus-s4'].get('state')!='finished':
        raise RuntimeError('Whole opus-s4 run is not confirmed finished')
    if any(r.get('state') not in ('finished','failed') for r in runs.values()):
        raise RuntimeError('A prior run has not ended')

def stopped(result):
    return result['returncode']==1 and re.search(r'colima(?: \[profile=tb2\])? is not running',
        result['stdout']+'\n'+result['stderr']) is not None

def inspect_spec(row,run_id):
    cfg=row['HostConfig'];labels=row['Config'].get('Labels') or {}
    if labels.get(LABEL)!=run_id or not row['Name'].lstrip('/').startswith('capacity-v1-'):
        raise RuntimeError('Container ownership mismatch')
    if cfg['Memory']!=2147483648 or cfg['NanoCpus']!=1000000000 or cfg['MemorySwap']!=2147483648:
        raise RuntimeError('Native resource limits differ')
    if cfg['NetworkMode']!='none':raise RuntimeError('Capacity container network must be disabled')

def owned(row,name,run_id):
    return (name.startswith('capacity-v1-') and row['Name'].lstrip('/')==name
            and (row['Config'].get('Labels') or {}).get(LABEL)==run_id)

def abort_reason(frames,plan):
    if not frames:return None
    rules=plan['abort'];f=frames[-1];g=f.get('guest',{});h=f.get('host',{})
    valid=lambda x:x.get('guest',{}).get('valid') and x.get('host',{}).get('valid')
    count=rules['invalid_probe_consecutive_samples']
    if len(frames)>=count and all(not valid(x) for x in frames[-count:]):return 'consecutive_probe_failures'
    if g.get('valid'):
        if g['meminfo_kB'].get('MemAvailable',0)*1024<rules['guest_available_bytes_below']:return 'guest_memory_headroom'
        if g.get('memory_psi',{}).get('full',{}).get('avg10',0)>rules['memory_full_avg10_above']:return 'guest_memory_pressure'
        for row in g.get('containers',[]):
            if row.get('memory.events',{}).get('oom',0) or row.get('memory.events',{}).get('oom_kill',0):return 'container_oom'
        base=next((x['guest']['vmstat'].get('oom_kill',0) for x in frames if x.get('guest',{}).get('valid') and 'vmstat' in x['guest']),0)
        if g.get('vmstat',{}).get('oom_kill',0)>base:return 'guest_oom'
    n=rules['host_critical_consecutive_samples']
    if len(frames)>=n and all(x.get('host',{}).get('valid') and x['host']['pressure_level']>=rules['host_pressure_level_at_least'] for x in frames[-n:]):return 'host_critical_pressure'
    n=rules['host_swap_consecutive_samples'];deltas=[host_delta(a,b) for a,b in zip(frames[-n-1:],frames[-n:])]
    if len(frames)>n and len(deltas)==n and all(d and d['swap_IO_MiB_per_s']>rules['host_swap_io_mib_per_s_above'] for d in deltas):return 'host_swap_pressure'
    return None

def assess(frames,stage_results,plan):
    summary=aggregate(frames);a=plan['acceptance'];reasons=[]
    valid=[x for x in frames if x.get('host',{}).get('valid') and x.get('guest',{}).get('valid')]
    fraction=len(valid)/len(frames) if frames else 0
    if fraction<a['minimum_valid_sample_fraction']:reasons.append('insufficient_measurement_coverage')
    if summary['guest_min_available_bytes'] is None or summary['guest_min_available_bytes']<a['guest_min_available_bytes']:reasons.append('memory_headroom')
    if summary['max_memory_full_avg10']>a['memory_full_avg10_max']:reasons.append('memory_pressure')
    if any(x['oom'] or x['oom_kill'] for x in summary['containers'].values()):reasons.append('container_oom')
    if valid and valid[-1]['guest'].get('vmstat',{}).get('oom_kill',0)>valid[0]['guest'].get('vmstat',{}).get('oom_kill',0):reasons.append('guest_oom')
    if any(x['host']['pressure_level']>=4 for x in valid):reasons.append('host_critical_pressure')
    deltas=[host_delta(x,y) for x,y in zip(frames,frames[1:])];deltas=[d for d in deltas if d is not None]
    swap_fraction=sum(d['swap_IO_MiB_per_s']>a['host_swap_io_mib_per_s_threshold'] for d in deltas)/len(deltas) if deltas else 1
    if swap_fraction>a['host_swap_io_high_sample_fraction_max']:reasons.append('sustained_host_swap')
    slowdown={}
    for slot in range(8):
        four=[r['workers'][str(slot)]['units_per_s'] for r in stage_results if r['mode']=='cpu' and r['group']!='all' and str(slot) in r['workers']]
        eight=[r['workers'][str(slot)]['units_per_s'] for r in stage_results if r['mode']=='cpu' and r['group']=='all' and str(slot) in r['workers']]
        if len(four)!=4 or len(eight)!=2 or min(four+eight)<=0:reasons.append('cpu_measurement_incomplete_slot_'+str(slot));continue
        slowdown[str(slot)]=statistics.median(four)/statistics.median(eight)
        if slowdown[str(slot)]>a['cpu_slowdown_per_worker_max']:reasons.append('cpu_contention_slot_'+str(slot))
    memory=[r for r in stage_results if r['mode']=='memory']
    if [r['target_mib'] for r in memory]!=plan['memory_targets_mib'] or any(len(r['workers'])!=8 for r in memory):reasons.append('memory_workload_incomplete')
    if any(w.get('rss_bytes',0)<r['target_mib']*1048576*.95 for r in memory for w in r['workers'].values()):
        reasons.append('memory_target_not_resident')
    # Coverage must contain all eight distinct cgroups, including the simultaneous loaded phase.
    if len(summary['containers'])!=8:reasons.append('eight_containers_not_measured')
    return {'passed':not reasons,'reasons':reasons,'valid_sample_fraction':fraction,
            'high_swap_sample_fraction':swap_fraction,'cpu_slowdown':slowdown,'resources':summary}

class Probe:
    def __init__(self,plan,output=RUN,run=command):
        self.plan=plan;self.out=Path(output);self.run=run;self.owned={};self.frames=[];self.stages=[]
        self.deadline=time.monotonic()+plan['max_elapsed_seconds'];self.vm_started=False
    def call(self,args,timeout=30,check=True):
        if time.monotonic()>=self.deadline:raise RuntimeError('Capacity probe total budget exhausted')
        r=self.run(args,timeout=min(timeout,max(1,self.deadline-time.monotonic())))
        append(self.out/'commands.jsonl',{'utc':utc(),'argv':args,**r})
        if check and r['returncode']:raise RuntimeError('Capacity command failed; retained command diagnostics')
        return r
    def docker(self,*args,timeout=30,check=True):return self.call([DOCKER,'--context','colima-tb2',*args],timeout,check)
    def inventory(self):
        # An intermittent failure does not mean ownership was lost. Preserve each diagnostic.
        for attempt,delay in enumerate((0,2,5)):
            if delay:time.sleep(delay)
            r=self.docker('ps','-a','--format','{{json .}}',check=False)
            if r['returncode']==0:return [json.loads(x) for x in r['stdout'].splitlines()]
        raise RuntimeError('Capacity inventory unavailable after three attempts')
    def inspect(self,name):return json.loads(self.docker('inspect',name)['stdout'])[0]
    def tick(self):
        f=sample();append(self.out/'samples.jsonl',f);self.frames.append(f)
        reason=abort_reason(self.frames,self.plan)
        save(self.out/'STATUS.json',{'utc':utc(),'pid':os.getpid(),'stage':'measuring','samples':len(self.frames),'abort_reason':reason})
        if reason:raise RuntimeError('Capacity guard: '+reason)
        for item in self.inventory():
            if item['Names'] not in self.owned:raise RuntimeError('Unexpected container; preserve foreign ownership')
        for slot in range(len(self.owned)):
            e=self.out/'workers'/str(slot)/'ERROR.json'
            if e.exists():raise RuntimeError('Capacity workload error slot '+str(slot))
        if time.monotonic()>=self.deadline:raise RuntimeError('Capacity probe total budget exhausted')
    def prepare_images(self):
        images={}
        for task in sorted({x['task'] for x in self.plan['containers']}):
            tag=tomllib.loads((TASKS/task/'task.toml').read_text())['environment']['docker_image']
            r=self.docker('image','inspect',tag,check=False)
            if r['returncode']:
                self.docker('pull','--platform','linux/amd64',tag,timeout=self.plan['image_pull_timeout_seconds_each'])
                r=self.docker('image','inspect',tag)
            row=json.loads(r['stdout'])[0]
            if row['Architecture']!='amd64':raise RuntimeError('Unexpected native image architecture')
            images[task]={'tag':tag,'id':row['Id'],'repo_digests':row.get('RepoDigests',[])}
        save(self.out/'IMAGE_LOCK.json',{'utc':utc(),'before_any_container_start':True,'images':images})
        return images
    def create_all(self,images):
        (self.out/'control').mkdir()
        runner=self.out/'runner';runner.mkdir()
        (runner/'worker.py').write_bytes((HERE/'worker.py').read_bytes())
        if sha(runner/'worker.py')!=sha(HERE/'worker.py'):raise RuntimeError('Worker staging mismatch')
        for row in self.plan['containers']:
            slot=row['slot'];name='capacity-v1-'+self.plan['run_id']+'-'+str(slot)
            target=self.out/'workers'/str(slot);target.mkdir(parents=True)
            # Record intended ownership before create, so an ambiguous create can be reconciled.
            self.owned[name]=slot;save(self.out/'OWNERSHIP.json',{'run_id':self.plan['run_id'],'containers':self.owned})
            self.docker('create','--name',name,'--label',LABEL+'='+self.plan['run_id'],
                '--platform','linux/amd64','--memory','2g','--memory-swap','2g','--cpus','1',
                '--pids-limit','128','--network','none','--cap-drop','ALL',
                '--mount','type=bind,src='+str(runner)+',dst=/capacity-runner,readonly',
                '--mount','type=bind,src='+str(self.out/'control')+',dst=/capacity-control,readonly',
                '--mount','type=bind,src='+str(target)+',dst=/capacity-out',
                '--entrypoint','python3',images[row['task']]['id'],'/capacity-runner/worker.py',
                '--kind',row['kind'],'--control','/capacity-control/'+str(slot)+'.json','--out','/capacity-out',timeout=60)
            inspected=self.inspect(name);inspect_spec(inspected,self.plan['run_id'])
            save(target/'CONTAINER_INSPECT.json',inspected)
            self.docker('start',name)
        ready_deadline=time.monotonic()+self.plan['ready_timeout_seconds']
        while not all((self.out/'workers'/str(i)/'READY.json').exists() for i in range(8)):
            self.tick()
            if time.monotonic()>ready_deadline:raise RuntimeError('Native workload readiness timeout')
            time.sleep(self.plan['sample_interval_seconds'])
    def stage(self,identifier,group,mode,seconds,target_mib=0):
        slots=list(range(8)) if group=='all' else list(range(4) if group=='a' else range(4,8))
        start=time.time()+3
        for slot in range(8):
            save(self.out/'control'/(str(slot)+'.json'),{'id':identifier,'mode':mode if slot in slots else 'idle',
                'start_epoch':start,'seconds':seconds,'target_mib':target_mib})
        done=start+seconds+55
        while True:
            self.tick()
            if all((self.out/'workers'/str(i)/(identifier+'.json')).exists() for i in range(8)):break
            if time.time()>done:raise RuntimeError('Stage workload timeout: '+identifier)
            time.sleep(self.plan['sample_interval_seconds'])
        workers={str(i):load(self.out/'workers'/str(i)/(identifier+'.json')) for i in slots}
        record={'id':identifier,'group':group,'mode':mode,'target_mib':target_mib,'workers':workers}
        self.stages.append(record);append(self.out/'stages.jsonl',record)
    def cleanup(self):
        # Cleanup has its own finite budget, even after the work deadline.
        self.deadline=time.monotonic()+self.plan['cleanup_seconds'];errors=[]
        for name,slot in self.owned.items():
            try:
                rows=self.inventory()
                if not any(x['Names']==name for x in rows):continue
                item=self.inspect(name)
                if not owned(item,name,self.plan['run_id']):raise RuntimeError('Cleanup ownership mismatch; preserved')
                self.docker('logs',name,timeout=10,check=False)
                self.docker('stop','--time','10',name,timeout=20,check=False)
                self.docker('rm','-f',name,timeout=20)
            except Exception as exc:errors.append({'name':name,'error':str(exc)})
        remaining=None
        try:remaining=self.inventory()
        except Exception as exc:errors.append({'inventory_error':str(exc)})
        own_remaining=[r['Names'] for r in remaining or [] if r['Names'] in self.owned]
        if own_remaining:errors.append({'own_remaining':own_remaining})
        vm_stopped=False
        if self.vm_started and remaining==[]:
            try:
                self.call([COLIMA,'stop','--profile','tb2'],timeout=120)
                vm_stopped=stopped(self.call([COLIMA,'status','--profile','tb2'],check=False))
                if not vm_stopped:errors.append({'vm':'stop_not_confirmed'})
            except Exception as exc:errors.append({'vm':str(exc)})
        result={'utc':utc(),'own_containers_absent':remaining is not None and not own_remaining,
            'inventory_empty':remaining==[],'vm_stopped':vm_stopped,'errors':errors}
        save(self.out/'CLEANUP.json',result);return result

def execute():
    verify_freeze();plan=load(HERE/'PLAN.json')
    receipt=load(HERE/'CONFIRMED_HANDOVER.json')
    if receipt.get('from')!='Claude' or receipt.get('opus_s4_complete') is not True or receipt.get('allow_capacity_probe') is not True:
        raise RuntimeError('Explicit completed-window handover receipt required')
    if receipt['old_status_sha256']!=sha(OLD/'STATUS.json'):raise RuntimeError('Handover state changed')
    idle_status(load(OLD/'STATUS.json'))
    if RUN.exists():raise RuntimeError('Capacity run ID already consumed; do not replay')
    def terminate(signum,frame):raise RuntimeError('Capacity controller interrupted: '+str(signum))
    signal.signal(signal.SIGTERM,terminate);signal.signal(signal.SIGINT,terminate)
    with ExitStack() as stack:
        for path,mode in [(BASE/'DUAL_APPROACH.lock','a'),(Path.home()/'.config/research-nrp/request.lock','r+')]:
            f=stack.enter_context(path.open(mode));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        idle_status(load(OLD/'STATUS.json'))
        for r in load(OLD/'STATUS.json')['runs'].values():
            pid=r.get('pid')
            if pid:
                try:os.kill(pid,0)
                except ProcessLookupError:continue
                raise RuntimeError('Prior process PID still exists; manual identity check needed')
        # The exclusive lock defeats any new manager; no process or live ledger is altered.
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect((OLD/'requests.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute("SELECT COUNT(*) FROM requests WHERE phase IN ('queued','reserved','dispatched')").fetchone()[0]:
                raise RuntimeError('Old request ledger still has accepted work')
        before=command([COLIMA,'status','--profile','tb2'])
        if not stopped(before):raise RuntimeError('VM not confirmed stopped before capacity handover')
        RUN.mkdir(parents=True);probe=Probe(plan)
        save(RUN/'START.json',{'utc':utc(),'pid':os.getpid(),'freeze_sha256':sha(HERE/'FREEZE.json'),
            'plan':plan,'old_status_sha256':sha(OLD/'STATUS.json'),'model_requests':0})
        outcome={'passed':False,'reasons':['not_completed']}
        try:
            probe.vm_started=True
            probe.call([COLIMA,'start','--profile','tb2'],timeout=300)
            if probe.inventory():raise RuntimeError('Unexpected pre-existing containers; no workloads started')
            info=json.loads(probe.docker('info','--format','{{json .}}')['stdout'])
            if info['NCPU']!=plan['vm_cpus'] or not 9*1024**3<info['MemTotal']<=10*1024**3:
                raise RuntimeError('VM capacity differs from frozen 10 GiB / 6 CPU plan')
            save(RUN/'VM_INFO.json',{k:info.get(k) for k in ('NCPU','MemTotal','Architecture','ServerVersion','KernelVersion')})
            probe.tick();images=probe.prepare_images();probe.create_all(images)
            for n,group in enumerate(plan['cpu_sequence']):
                probe.stage('cpu'+str(n),group,'cpu',plan['cpu_stage_seconds'])
            for n,(mib,seconds) in enumerate(zip(plan['memory_targets_mib'],plan['memory_stage_seconds'])):
                probe.stage('memory'+str(n),'all','memory',seconds,mib)
            outcome=assess(probe.frames,probe.stages,plan)
        except Exception as exc:
            outcome={'passed':False,'reasons':['execution_interrupted'],'error':type(exc).__name__+': '+str(exc),
                'partial_assessment':assess(probe.frames,probe.stages,plan)}
        finally:
            cleanup=probe.cleanup()
            if cleanup['errors'] or not cleanup['own_containers_absent'] or not cleanup['vm_stopped']:
                outcome['passed']=False;outcome['reasons'].append('cleanup_not_confirmed')
            save(RUN/'REPORT.json',{'utc':utc(),'run_id':plan['run_id'],'model_requests':0,'model_tokens':0,
                'containers_intended':len(probe.owned),'benchmark_positions':0,**outcome,'cleanup':cleanup})
            save(RUN/'STATUS.json',{'utc':utc(),'stage':'completed','passed':outcome['passed'],'report':str(RUN/'REPORT.json')})
    return load(RUN/'REPORT.json')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');args=p.parse_args()
    if not args.execute:raise SystemExit('Use --execute only after confirmed exclusive handover and freeze')
    result=execute();print(json.dumps({'passed':result['passed'],'reasons':result['reasons']}))

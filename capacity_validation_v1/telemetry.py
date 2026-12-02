"""Bounded read-only sampling outside task containers, using proc/cgroup numeric counters."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time

BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
OUT=BASE/'capacity-validation1'
ENV={**os.environ,'LIMA_HOME':'/Volumes/Apple/ResearchRuntime/tb2-lima',
     'DOCKER_CONFIG':str(BASE/'docker-config'),'DOCKER_CONTEXT':'colima-tb2','PYTHONDONTWRITEBYTECODE':'1'}
DOCKER='/opt/homebrew/bin/docker'
COLIMA='/opt/homebrew/bin/colima'

def utc():return datetime.now(timezone.utc).isoformat()

def save(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n');tmp.chmod(0o600);tmp.replace(path)

def append(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as f:
        f.write(json.dumps(obj,ensure_ascii=False)+'\n');f.flush()

def command(argv,timeout=15):
    start=time.monotonic()
    try:
        p=subprocess.run(argv,capture_output=True,text=True,env=ENV,timeout=timeout)
        return {'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'seconds':time.monotonic()-start}
    except subprocess.TimeoutExpired as exc:
        def text(x):return x.decode(errors='replace') if isinstance(x,bytes) else (x or '')
        return {'returncode':124,'stdout':text(exc.stdout),'stderr':text(exc.stderr)+'\nread-only probe timeout',
                'seconds':time.monotonic()-start}

def parse_vm_stat(text):
    match=re.search(r'page size of (\d+) bytes',text)
    if not match:raise ValueError('Host page size missing')
    rows={}
    for line in text.splitlines()[1:]:
        if ':' not in line:continue
        key,value=line.split(':',1)
        try:rows[key]=int(value.strip().rstrip('.'))
        except ValueError:pass
    return {'page_size':int(match.group(1)),'pages':rows}

def host_snapshot(run=command):
    calls={'vm_stat':run(['/usr/bin/vm_stat']),
           'sysctl':run(['/usr/sbin/sysctl','hw.memsize','hw.ncpu','vm.swapusage','kern.memorystatus_vm_pressure_level'])}
    if any(r['returncode'] for r in calls.values()):return {'valid':False,'diagnostics':calls}
    stat=parse_vm_stat(calls['vm_stat']['stdout']);text=calls['sysctl']['stdout']
    def number(key):
        m=re.search(re.escape(key)+r':\s*(\d+)',text)
        if not m:raise ValueError('Missing host counter: '+key)
        return int(m.group(1))
    swap=re.search(r'used =\s*([0-9.]+)M',text)
    return {'valid':True,'physical_bytes':number('hw.memsize'),'cpus':number('hw.ncpu'),
            'pressure_level':number('kern.memorystatus_vm_pressure_level'),
            'swap_used_MiB':float(swap.group(1)) if swap else None,**stat,
            'probe_seconds':sum(x['seconds'] for x in calls.values())}

GUEST_SCRIPT = r'''
import json,sys,pathlib,time
P=pathlib.Path
def read(p):
    try:return P(p).read_text()
    except (OSError,ValueError):return None
def kv(text):
    d={}
    for line in (text or '').splitlines():
        v=line.replace(':','').split()
        if len(v)>=2:
            try:d[v[0]]=int(v[1])
            except ValueError:pass
    return d
def pressure(path):
    result={}
    for line in (read(path) or '').splitlines():
        parts=line.split();result[parts[0]]={k:float(v) for k,v in (x.split('=') for x in parts[1:])}
    return result
out={'valid':True,'epoch':time.time(),'meminfo_kB':kv(read('/proc/meminfo')),
     'vmstat':kv(read('/proc/vmstat')),'memory_psi':pressure('/proc/pressure/memory'),
     'cpu_psi':pressure('/proc/pressure/cpu'),'io_psi':pressure('/proc/pressure/io'),
     'loadavg':read('/proc/loadavg'),'containers':[]}
for item in json.loads(sys.argv[1]):
    row=dict(item);paths=read('/proc/'+str(int(item['pid']))+'/cgroup')
    group=next((line[3:] for line in (paths or '').splitlines() if line.startswith('0::')),None)
    if not group:row['missing']=True;out['containers'].append(row);continue
    root=P('/sys/fs/cgroup')/group.lstrip('/')
    if '..' in root.parts:raise ValueError('Unexpected cgroup path')
    for name in ('memory.current','memory.peak','memory.max'):
        v=read(root/name)
        row[name]=int(v.strip()) if v and v.strip().isdigit() else v
    for name in ('memory.events','memory.stat','cpu.stat'):
        row[name]=kv(read(root/name))
    row['cgroup']=str(root);out['containers'].append(row)
print(json.dumps(out))
'''

def guest_snapshot(run=command,prefixes=('shared-opus-','shared-codex-','capacity-v1-')):
    listing=run([DOCKER,'--context','colima-tb2','ps','--format','{{json .}}'])
    if listing['returncode']:return {'valid':False,'phase':'list','diagnostics':listing}
    ids=[]
    for line in listing['stdout'].splitlines():
        row=json.loads(line)
        if row['Names'].startswith(prefixes):ids.append(row['ID'])
    items=[]
    if ids:
        if not all(re.fullmatch(r'[0-9a-f]{12,64}',x) for x in ids):raise ValueError('Unsafe Docker ID')
        info=run([DOCKER,'--context','colima-tb2','inspect',*ids,'--format',
                  '{{.Id}} {{.State.Pid}} {{.Name}}'])
        if info['returncode']:return {'valid':False,'phase':'inspect','diagnostics':info}
        for line in info['stdout'].splitlines():
            full,pid,name=line.split()
            if int(pid)>0:items.append({'id':full,'pid':int(pid),'name':name.lstrip('/')})
    script='python3 -c '+shlex.quote(GUEST_SCRIPT)+' '+shlex.quote(json.dumps(items))
    result=run([COLIMA,'ssh','--profile','tb2','--','sh','-c',script],timeout=15)
    if result['returncode']:return {'valid':False,'phase':'guest','diagnostics':result}
    data=json.loads(result['stdout']);data['probe_seconds']=listing['seconds']+result['seconds']+(info['seconds'] if ids else 0)
    return data

def sample(run=command):
    start=time.monotonic()
    result={'utc':utc(),'monotonic':start}
    for key,fn in [('host',host_snapshot),('guest',guest_snapshot)]:
        try:result[key]=fn(run)
        except Exception as exc:result[key]={'valid':False,'error':type(exc).__name__,'detail':str(exc)}
    result['probe_seconds']=time.monotonic()-start
    return result

def host_delta(previous,current):
    a,b=previous.get('host',{}),current.get('host',{})
    if not a.get('valid') or not b.get('valid'):return None
    dt=current['monotonic']-previous['monotonic']
    if dt<=0 or a['page_size']!=b['page_size']:return None
    values={k:(b['pages'].get(k,0)-a['pages'].get(k,0))*b['page_size']/1048576 for k in ('Swapins','Swapouts')}
    if min(values.values())<0:return None
    return {'seconds':dt,'swapin_MiB':values['Swapins'],'swapout_MiB':values['Swapouts'],
            'swap_IO_MiB_per_s':sum(values.values())/dt}

def aggregate(frames):
    result={'samples':len(frames),'valid_samples':0,'containers':{},'max_swap_IO_MiB_per_s':0,
            'guest_min_available_bytes':None,'max_memory_full_avg10':0,'max_probe_seconds':0,
            'max_container_sum_current_bytes':0,'max_cpu_some_avg10':0,'max_host_pressure_level':0}
    prev=None
    for frame in frames:
        result['max_probe_seconds']=max(result['max_probe_seconds'],frame.get('probe_seconds',0))
        guest=frame.get('guest',{})
        if guest.get('valid'):
            result['valid_samples']+=1
            avail=guest['meminfo_kB'].get('MemAvailable',0)*1024
            old=result['guest_min_available_bytes']
            result['guest_min_available_bytes']=avail if old is None else min(old,avail)
            result['max_memory_full_avg10']=max(result['max_memory_full_avg10'],guest.get('memory_psi',{}).get('full',{}).get('avg10',0))
            result['max_cpu_some_avg10']=max(result['max_cpu_some_avg10'],guest.get('cpu_psi',{}).get('some',{}).get('avg10',0))
            total=0
            for row in guest.get('containers',[]):
                d=result['containers'].setdefault(row['id'],{'name':row['name'],'max_current_bytes':0,
                    'max_kernel_peak_bytes':0,'oom':0,'oom_kill':0,'samples':0})
                d['samples']+=1
                current=row.get('memory.current');peak=row.get('memory.peak')
                if isinstance(current,int):
                    total+=current;d['max_current_bytes']=max(d['max_current_bytes'],current)
                if isinstance(peak,int):d['max_kernel_peak_bytes']=max(d['max_kernel_peak_bytes'],peak)
                for k in ('oom','oom_kill'):d[k]=max(d[k],row.get('memory.events',{}).get(k,0))
            result['max_container_sum_current_bytes']=max(result['max_container_sum_current_bytes'],total)
        if frame.get('host',{}).get('valid'):
            result['max_host_pressure_level']=max(result['max_host_pressure_level'],frame['host']['pressure_level'])
        if prev:
            delta=host_delta(prev,frame)
            if delta:result['max_swap_IO_MiB_per_s']=max(result['max_swap_IO_MiB_per_s'],delta['swap_IO_MiB_per_s'])
        prev=frame
    return result

def monitor(output,*,duration=6*3600,interval=20):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    with (output/'monitor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (output/'START.json').exists():raise RuntimeError('Fresh monitor output required')
        save(output/'START.json',{'utc':utc(),'pid':os.getpid(),'duration_s':duration,'interval_s':interval,
            'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'read_only':True,'model_calls':0,'container_actions':0})
        start=time.monotonic();frames=[]
        while time.monotonic()-start<duration and not (output/'STOP_REQUEST.json').exists():
            frame=sample();append(output/'samples.jsonl',frame);frames.append(frame)
            save(output/'SUMMARY.json',{'utc':utc(),**aggregate(frames),'running':True})
            old=BASE/'shared-nrp-v1_7/STATUS.json'
            try:
                s=json.loads(old.read_text())
                if s.get('stage')=='closed' and not s.get('containers',{}).get('leases'):break
            except (OSError,ValueError):pass
            time.sleep(interval)
        save(output/'SUMMARY.json',{'utc':utc(),**aggregate(frames),'running':False,'completed_utc':utc()})

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT/'passive-opus-s4')
    p.add_argument('--once',action='store_true');a=p.parse_args()
    if a.once:print(json.dumps(sample(),ensure_ascii=False))
    else:monitor(a.output)

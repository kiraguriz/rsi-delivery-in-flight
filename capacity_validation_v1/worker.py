"""Finite capacity work inside disposable native images; no task answers or verifier."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

def write(path,obj):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(obj)+'\n');tmp.replace(path)

def workload(kind,root):
    # Thread limits deliberately match the one-CPU allocation. No CUDA or network.
    os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    if kind=='torch':
        import torch
        torch.set_num_threads(1);torch.set_num_interop_threads(1)
        a=torch.ones((1024,1024),device='cpu');b=a.clone()
        return lambda:torch.mm(a,b),{'torch':torch.__version__}
    if kind=='numpy':
        import numpy as np
        a=np.ones((1024,1024));b=a.copy()
        return lambda:np.matmul(a,b),{'numpy':np.__version__}
    if kind=='mujoco':
        import mujoco
        m=mujoco.MjModel.from_xml_string('<mujoco><worldbody><geom type="plane" size="2 2 .1"/><body pos="0 0 1"><freejoint/><geom type="sphere" size=".1" mass="1"/></body></worldbody></mujoco>')
        d=mujoco.MjData(m)
        def unit():
            for _ in range(3000):mujoco.mj_step(m,d)
        return unit,{'mujoco':mujoco.__version__}
    if kind=='compile':
        src=root/'probe.c';dest=root/'probe.o'
        src.write_text('\n'.join('double f%d(double x){return x*x+%d*x+1;}'%(i,i) for i in range(1200)))
        def unit():
            p=subprocess.run(['cc','-O2','-c',str(src),'-o',str(dest)],capture_output=True,timeout=45)
            if p.returncode:raise RuntimeError('Compiler probe failed: '+p.stderr.decode(errors='replace')[-1000:])
        return unit,{'compiler':subprocess.run(['cc','--version'],capture_output=True,text=True,check=True).stdout.splitlines()[0]}
    raise ValueError('Unrecognized capacity workload')

def resident_bytes():
    return int(Path('/proc/self/statm').read_text().split()[1])*os.sysconf('SC_PAGE_SIZE')

def run(kind,control,out,limit_seconds=5400):
    out.mkdir(parents=True,exist_ok=True);start=time.monotonic();last=None;blocks=[]
    unit,versions=workload(kind,out);unit()
    write(out/'READY.json',{'kind':kind,'versions':versions,'pid':os.getpid(),'rss':resident_bytes()})
    while time.monotonic()-start<limit_seconds:
        try:cmd=json.loads(control.read_text())
        except (FileNotFoundError,json.JSONDecodeError):time.sleep(.25);continue
        if cmd['id']==last:time.sleep(.25);continue
        last=cmd['id'];mode=cmd['mode']
        if mode=='stop':return
        while time.time()<cmd['start_epoch']:time.sleep(.05)
        before=time.monotonic();cpu=time.process_time();units=0
        if mode=='memory':
            # Raise anonymous RSS progressively, retaining the actual package working set.
            goal=int(cmd['target_mib'])*1048576
            while resident_bytes()<goal:
                block=bytearray(min(16*1048576,goal-resident_bytes()))
                if not block:break
                for i in range(0,len(block),4096):block[i]=1
                blocks.append(block)
        deadline=cmd['start_epoch']+cmd['seconds']
        while time.time()<deadline:
            if mode in ('cpu','memory'):
                t=time.monotonic();unit();units+=1
                if mode=='memory':time.sleep(min(1.0,max(.01,(time.monotonic()-t)*3)))
            else:time.sleep(.2)
        elapsed=time.monotonic()-before
        write(out/(last+'.json'),{'id':last,'mode':mode,'kind':kind,'units':units,'elapsed_s':elapsed,
            'units_per_s':units/elapsed if elapsed else 0,'process_cpu_s':time.process_time()-cpu,
            'rss_bytes':resident_bytes(),'allocated_bytes':sum(map(len,blocks))})
    raise RuntimeError('Capacity worker deadline reached')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--kind',required=True);p.add_argument('--control',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    try:run(a.kind,a.control,a.out)
    except BaseException as exc:
        a.out.mkdir(parents=True,exist_ok=True)
        write(a.out/'ERROR.json',{'type':type(exc).__name__,'message':str(exc)})
        raise

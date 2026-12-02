"""Leased version of the frozen stdlib environment; no old module is edited."""
from __future__ import annotations
import json
from pathlib import Path
import tempfile
import time
from skill_sharing_v1.environment import DockerEnvironment, _relative, _tar

class SharedEnvironment(DockerEnvironment):
    def __init__(self,task_id,position_id,runtime_dir,image,docker_context='colima-tb2',*,resources,run_id,memory_mb=256):
        super().__init__(task_id,position_id,runtime_dir,image,docker_context)
        self.resources,self.run_id,self.memory_mb=resources,run_id,memory_mb
        self.lease=None
    def _start_files(self,files):
        self.lease=self.resources.acquire(self.run_id,self.name,self.memory_mb,timeout=3600)
        self._slot=True
        try:
            self._require(['run','-d','--pull=never','--name',self.name,
                '--label','research.shared_nrp_v1='+self.resources.session_id,
                '--label','research.run_owner='+self.run_id,'--label','research.position='+self.position_id,
                '--network','none','--user','65532:65532','--cap-drop','ALL',
                '--security-opt','no-new-privileges','--read-only','--cpus','1',
                '--memory',str(self.memory_mb)+'m','--memory-swap',str(self.memory_mb)+'m','--pids-limit','64',
                '--tmpfs','/work:rw,nosuid,nodev,size=128m,mode=1777',
                '--tmpfs','/tmp:rw,nosuid,nodev,size=64m,mode=1777',
                '--tmpfs','/public:rw,nosuid,nodev,size=64m,mode=0755',
                '--workdir','/work','--env','HOME=/tmp','--env','PYTHONDONTWRITEBYTECODE=1',
                '--entrypoint','python',self.image,'-c','import time; time.sleep(86400)'])
            self.active=True
            for prefix,user in [('public/','0:0'),('work/','65532:65532')]:
                selected={k:v for k,v in files.items() if k.startswith(prefix)}
                if selected:self._require(['exec','-i','--user',user,self.name,'tar','--no-same-owner','-xf','-','-C','/'],data=_tar(selected))
        except BaseException:
            self.close();raise
    def close(self):
        if self.lease is None:return
        p=self._call(['rm','-f',self.name])
        if p.returncode and b'No such container' not in p.stderr:
            raise RuntimeError('Removal failed; keep lease for coordinator cleanup')
        self.active=False;self._slot=False
        self.resources.release(self.lease);self.lease=None
    def grade(self,cases,judge_callable=None):
        try:submission=self.collect_submission()
        finally:self.close()
        results=[]
        for case in cases:
            row={'id':case['id'],'actual':None,'exit_code':None,'output':'','duration_seconds':0.,'cpu_seconds':None}
            if 'solution.py' in submission:
                worker=SharedEnvironment(self.task_id,self.position_id+'-grade',self.runtime_dir,self.image,
                    self.docker_context,resources=self.resources,run_id=self.run_id,memory_mb=self.memory_mb)
                try:
                    files={'public/data/'+_relative(k):v for k,v in case['files'].items()}
                    files.update({'work/'+_relative(k):v for k,v in submission.items() if k!='output.json'})
                    worker._start_files(files)
                    row.update(worker.execute('python /work/solution.py /public/data /work/output.json'))
                    text=worker._read('/work/output.json') if worker.active else None
                    if text is not None:
                        try:row['actual']=json.loads(text)
                        except json.JSONDecodeError:row['parse_error']=True
                finally:worker.close()
            if judge_callable is not None:row['passed']=row['exit_code']==0 and bool(judge_callable(row['actual'],case['expected']))
            results.append(row)
        return results

def smoke(resources,runtime,image):
    """Eight leased containers plus real helper/grade test, zero model requests."""
    from concurrent.futures import ThreadPoolExecutor
    for route in ('codex','opus'):resources.register('smoke-'+route,route)
    envs=[];began=time.monotonic()
    try:
        for route,mb in [('codex',256),('opus',2048)]:
            for i in range(4):
                envs.append(SharedEnvironment('smoke',f'{route}-{i}',runtime,image,
                            resources=resources,run_id='smoke-'+route,memory_mb=mb))
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda e:e.start(None,{}),envs))
        peak=resources.snapshot()
        assert peak['containers']==8 and peak['memory_mb']==9216
        with ThreadPoolExecutor(8) as pool:
            checks=list(pool.map(lambda e:e.execute("python -c 'x=bytearray(64*1024*1024);print(len(x))'"),envs))
        if any(r['exit_code']!=0 or '67108864' not in r['output'] for r in checks):
            raise RuntimeError('Eight-container memory smoke failed')
        for e in envs:e.close()
        e=SharedEnvironment('smoke','helper-grading',runtime,image,resources=resources,run_id='smoke-codex')
        envs.append(e)
        solution="import sys,json\nfrom pathlib import Path\nfrom memory.helper import calc\nPath(sys.argv[2]).write_text(json.dumps({'n':calc(Path(sys.argv[1]))}))\n"
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'data').mkdir();(p/'data/input.json').write_text('[1,2]')
            e.start(p,{'solution.py':solution,'memory/helper.py':"import json\ndef calc(p):return sum(json.loads((p/'input.json').read_text()))\n"})
        public=e.execute('python /work/solution.py /public/data /work/output.json')
        rows=e.grade([{'id':'a','files':{'input.json':'[3,4]'},'expected':{'n':7}},
                      {'id':'b','files':{'input.json':'[-2,1]'},'expected':{'n':-1}}],lambda a,b:a==b)
        if public['exit_code'] or not all(r['passed'] for r in rows):raise RuntimeError('256 MiB isolated grader smoke failed')
        return {'passed':True,'model_calls':0,'peak_containers':8,'reserved_memory_mb':9216,
                'codex_memory_mb':256,'opus_memory_mb':2048,'elapsed_seconds':time.monotonic()-began}
    finally:
        for e in envs:e.close()
        for route in ('codex','opus'):resources.finish('smoke-'+route)

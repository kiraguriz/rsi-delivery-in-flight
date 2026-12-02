"""The official VM protocol over leased native TB2 containers.

Model code is only stdin to docker exec, never a host shell. Candidate inspection
uses a separate immutable snapshot container, with private state masked. No host
directories, Docker socket, credentials, or evaluator files enter an Actor.
"""
import io
import json
import os
import shlex
import subprocess
import tarfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from .bootstrap import activate
from .records import event
from .transport import InfrastructureFailure

activate()
from core.verifier_runtime import AgenticVerifierExecutor, _trace
from env.vm import Trace

class Docker:
    def __init__(self, journal):
        self.journal = journal

    def call(self, *args, data=None, timeout=180, check=True):
        try:
            p = subprocess.run(['docker','--context','colima-tb2',*args], input=data,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            # exec may still be running. This is an infrastructure error, not a
            # normal action timeout or proof the candidate stopped.
            event(self.journal,'docker_transport_timeout',operation=args[0])
            raise InfrastructureFailure('Docker control call timed out; preserve container') from exc
        if p.returncode and check:
            event(self.journal,'docker_error',operation=args[0],code=p.returncode,
                  stderr=p.stderr.decode(errors='replace'))
            raise InfrastructureFailure('Docker operation failed: '+args[0])
        return p

    def absent(self, name):
        for delay in (0,2,15,30):
            if delay: time.sleep(delay)
            p = self.call('ps','-a','--filter','name=^/'+name+'$','--format','{{.Names}}',
                          timeout=45,check=False)
            if p.returncode == 0:
                return not p.stdout.strip()
            event(self.journal,'absence_query_failed',name=name,code=p.returncode,
                  stderr=p.stderr.decode(errors='replace'))
        raise InfrastructureFailure('Container absence not established; lease retained')

class Factory:
    def __init__(self, resources, run_id, output, *, guard=lambda:None, docker=None):
        self.resources,self.run_id,self.output,self.guard = resources,run_id,Path(output),guard
        self.docker = docker or Docker(self.output/'CONTAINERS.jsonl')
        self.active = {}
        self.images = set()
        self.volumes = set()
        self.mutex = threading.RLock()

    def create(self, image, *, role='actor', readonly=False, private_paths=(),
               workspace=None, memory_volume=None, volume_readonly=True):
        self.guard()
        name = 'rsi-'+self.run_id+'-'+role+'-'+uuid.uuid4().hex[:12]
        while True:
            self.guard()
            try:
                lease = self.resources.acquire(self.run_id,name,2048,cpu=1,timeout=.25)
                break
            except TimeoutError:
                continue
        vm = DockerVM(self,name,image,lease,role)
        with self.mutex: self.active[name]=vm
        event(self.output/'CONTAINERS.jsonl','lease',name=name,lease=lease,role=role)
        try:
            args = ['run','-d','--name',name,'--memory','2147483648','--cpus','1',
                    '--label','rsi.run='+self.run_id,'--label','rsi.role='+role,
                    '--security-opt','no-new-privileges','--env','HOME=/home/user',
                    '--workdir','/app','--entrypoint','/bin/sh']
            if readonly:
                args += ['--read-only','--network','none','--cap-drop','ALL',
                         '--tmpfs','/tmp:rw,nosuid,nodev,mode=1777',
                         '--tmpfs',workspace+':rw,nosuid,nodev,mode=0777']
                for path in sorted(set(private_paths)):
                    if path == '/' or not path.startswith('/'):
                        raise ValueError('Unsafe private path')
                    args += ['--tmpfs',path+':rw,nosuid,nodev,noexec,mode=000']
            if memory_volume:
                mount = 'type=volume,source='+memory_volume+',target=/home/user/.memory'
                if volume_readonly: mount += ',readonly'
                args += ['--mount',mount]
            args += [image,'-c','while :; do sleep 3600; done']
            self.docker.call(*args)
            config = json.loads(self.docker.call('inspect',name,'--format','{{json .HostConfig}}').stdout)
            if config['Memory'] != 2147483648 or config['NanoCpus'] != 1000000000:
                raise InfrastructureFailure('Native container resources not enforced')
            if readonly and (not config['ReadonlyRootfs'] or config['NetworkMode'] != 'none'
                             or config['CapDrop'] != ['ALL']):
                raise InfrastructureFailure('Verifier protection not enforced')
            if not readonly:
                result = vm.run_script('bash','mkdir -p /home/user /home/user/work /home/user/.memory /logs/verifier',timeout=60)
                if result.exit_code != 0: raise InfrastructureFailure('Guest setup failed')
            return vm
        except BaseException:
            vm.close()
            raise

    def snapshot(self, vm):
        self.guard()
        tag = 'rsi-snapshot:'+self.run_id+'-'+uuid.uuid4().hex
        self.docker.call('commit','--pause=true',vm.name,tag,timeout=600)
        with self.mutex: self.images.add(tag)
        event(self.output/'CONTAINERS.jsonl','snapshot',container=vm.name,image=tag)
        return tag

    def remove_image(self, image):
        self.docker.call('image','rm',image,timeout=180)
        with self.mutex: self.images.discard(image)

    def memory_volume(self, image, files):
        volume='rsi-'+self.run_id+'-'+uuid.uuid4().hex
        self.docker.call('volume','create','--label','rsi.run='+self.run_id,volume)
        with self.mutex: self.volumes.add(volume)
        vm=self.create(image,role='memory-init',memory_volume=volume,volume_readonly=False)
        try:
            for name,data in files.items():
                parts=Path(name).parts
                if not parts or Path(name).is_absolute() or '..' in parts:
                    raise InfrastructureFailure('Invalid frozen memory path')
                vm.write_bytes('/home/user/.memory/'+name,data)
        finally: vm.close()
        return volume

    def close(self):
        errors=[]
        for vm in list(self.active.values()):
            try: vm.close()
            except Exception as exc: errors.append(str(exc))
        if errors: raise InfrastructureFailure('; '.join(errors))
        for image in list(self.images): self.remove_image(image)
        for volume in list(self.volumes):
            self.docker.call('volume','rm',volume); self.volumes.remove(volume)

class DockerVM:
    def __init__(self,factory,name,image,lease,role):
        self.factory,self.name,self.image,self.lease,self.role=factory,name,image,lease,role
        self.closed=False
        self.env=SimpleNamespace(reset=self.reset,is_environment_used=True)

    def reset(self,task_config=None):
        # Native public source image, no hidden tests, each practice boundary fresh.
        image=self.image
        self.close()
        replacement=self.factory.create(image,role=self.role)
        self.__dict__.update(replacement.__dict__)
        self.env=SimpleNamespace(reset=self.reset,is_environment_used=True)
        self.factory.active[self.name]=self

    def run_script(self,lang,code,timeout=600,cap=0,**kwargs):
        self.factory.guard()
        interpreter='python3' if lang.lower().startswith('py') else 'bash'
        if not (lang.lower().startswith('py') or lang in {'bash','sh'}):
            return Trace(stdout='Unsupported terminal language',exit_code=126,secs=0,timed_out=False)
        started=time.monotonic()
        p=self.factory.docker.call('exec','-i',self.name,'timeout','--signal=TERM','--kill-after=10s',
            str(max(1,timeout))+'s',interpreter,*( ['-'] if interpreter=='python3' else ['-s']),
            data=code.encode(),timeout=timeout+45,check=False)
        text=(p.stdout+p.stderr).decode(errors='replace')
        if cap and len(text)>cap: text=text[:cap]+'\n[tool display clipped; command completed]'
        return Trace(stdout=text,exit_code=p.returncode,secs=time.monotonic()-started,
                     timed_out=p.returncode in (124,137))

    def run_command(self,command,timeout=30,cap=4000):
        return self.run_script('bash',command,timeout=timeout,cap=cap).stdout

    def model_program(self,lang,code,timeout=600,cap=0):
        from .boundary import guard_program
        guard_program(code)
        return self.run_script(lang,code,timeout=timeout,cap=cap)

    def fetch_look_image(self,path):
        return None,'No visual endpoint in this deployment; use a program to inspect image data'

    def fetch_file(self,path,max_bytes=None):
        p=self.factory.docker.call('exec',self.name,'cat','--',path,check=False)
        if p.returncode: return None,'File unavailable'
        if max_bytes is not None and len(p.stdout)>max_bytes: return None,'File exceeds requested display capacity'
        return p.stdout,''

    def write_bytes(self,path,data):
        script=('import sys,pathlib\np=pathlib.Path(sys.argv[1]); '
                'p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(sys.stdin.buffer.read())')
        self.factory.docker.call('exec','-i',self.name,'python3','-c',script,path,data=data,timeout=3600)

    def push_file(self,local_path,guest_path,**kwargs):
        self.write_bytes(guest_path,Path(local_path).read_bytes())
        return True

    def query_env(self):
        return {'home':'/home/user','working_directory':'/app','headless':True}

    def make_verifier_executor(self,vm,**kwargs):
        return ContainerVerifier(vm,**kwargs)

    def close(self):
        if self.closed: return
        self.factory.docker.call('rm','-f',self.name,timeout=180,check=False)
        if not self.factory.docker.absent(self.name):
            raise InfrastructureFailure('Container remains; lease retained')
        self.factory.resources.release(self.lease)
        self.closed=True
        with self.factory.mutex: self.factory.active.pop(self.name,None)
        event(self.factory.output/'CONTAINERS.jsonl','released',name=self.name,lease=self.lease)

class ContainerVerifier(AgenticVerifierExecutor):
    """Keep upstream report parsing/lifecycle; replace only isolation primitives."""
    def __init__(self,vm,**kwargs):
        super().__init__(vm,**kwargs)
        if self.execution_mode!='effect_isolated':
            raise InfrastructureFailure('Only immutable candidate inspection is supported')
        self.clone=None; self.snapshot_image=None
        self._candidate_paused=False

    def _ensure_workspace(self,timeout):
        if self._closed: return _trace('Closed verifier boundary',125,infra_fail=True)
        if self._initialized: return None
        try:
            self.vm.factory.docker.call('pause',self.vm.name)
            self._candidate_paused=True
            self.snapshot_image=self.vm.factory.snapshot(self.vm)
            self.clone=self.vm.factory.create(self.snapshot_image,role='verifier',readonly=True,
                    private_paths=self.private_paths,workspace=self.workspace)
            if self._scratch_archive:
                self._restore_scratch(self._scratch_archive)
            self._initialized=True
        except BaseException:
            self.close(); raise
        return None

    def _run_isolated(self,interpreter,extension,code,timeout):
        from .boundary import guard_program
        guard_program(code)
        # Match the upstream advertised per-program temporary directory. The
        # separate VERIFIER_SCRATCH remains persistent across investigations.
        clean=self.clone.run_script('python',"import pathlib,shutil\nfor p in pathlib.Path('/tmp').iterdir():\n    if p.is_dir() and not p.is_symlink():shutil.rmtree(p)\n    else:p.unlink()",timeout=60)
        if clean.exit_code:raise InfrastructureFailure('Private verifier temporary cleanup failed')
        if interpreter=='python3':
            wrapper='import os\nos.environ["VERIFIER_SCRATCH"]='+repr(self.workspace)+'\n'+code
            return self.clone.run_script('python',wrapper,timeout=timeout)
        return self.clone.run_script('bash','export VERIFIER_SCRATCH='+shlex.quote(self.workspace)+'\n'+code,timeout=timeout)

    def _restore_scratch(self,data):
        script='''import io,sys,tarfile,pathlib
root=pathlib.Path(sys.argv[1])
with tarfile.open(fileobj=io.BytesIO(sys.stdin.buffer.read()),mode='r:gz') as t:
    for m in t.getmembers():
        parts=pathlib.PurePosixPath(m.name)
        if parts.is_absolute() or '..' in parts.parts or not (m.isfile() or m.isdir()):
            raise RuntimeError('Unsafe scratch archive')
    t.extractall(root,filter='data')
'''
        self.vm.factory.docker.call('exec','-i',self.clone.name,'python3','-c',script,self.workspace,data=data)

    def export_scratch(self):
        if not self._initialized or self._closed: return self._scratch_archive
        script='''import sys,tarfile,pathlib
root=pathlib.Path(sys.argv[1])
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|gz') as t:
    for p in sorted(root.rglob('*')):
        if p.is_file() and not p.is_symlink():t.add(p,arcname=str(p.relative_to(root)),recursive=False)
'''
        return self.vm.factory.docker.call('exec',self.clone.name,'python3','-c',script,self.workspace,timeout=600).stdout

    def fetch_look_image(self,path):
        return None,'This frozen deployment has no visual endpoint; inspect pixels with a program'

    def close(self):
        if self._closed:return
        if self.clone:self.clone.close()
        if self.snapshot_image:self.vm.factory.remove_image(self.snapshot_image)
        if self._candidate_paused:
            self.vm.factory.docker.call('unpause',self.vm.name)
            self._candidate_paused=False
        self._closed=True

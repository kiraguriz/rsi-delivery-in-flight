"""Six-role allocator with bounded fixed public-task workload probes."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import time

from opus_transfer_hybrid_20261102.runtime import Runtime as ParentRuntime, Factory as ParentFactory, VM as ParentVM, Verifier as ParentVerifier, Docker
from rsiagent_return_v3.records import claim,sha,utc
from core.verifier_runtime import _trace
from rsi_share_v33 import lanes
from . import protocol as p

PROBE_PROMPT='''
PUBLIC TASK WORKLOAD PROBES
Ordinary Programs remain in your read-only disconnected snapshot. For the actual
retained candidate, a whole Bash Program may contain exactly:
rsi-calibration-probe '{"op":"git_workflow"}'
or rsi-calibration-probe '{"op":"nginx_workflow"}' for the corresponding task.
These are fixed harness commands, not executables in ordinary shell Programs.
The git probe uses the task's delegated-login assumption: a local clone of the
actual /git/server, two real commits/pushes to master, and HTTP observations of
the actual port 8080. First it publishes a unique marker, then 'hello world'. It
intentionally changes this candidate's Git history and published file, exactly
as a user workflow would. Compare BOTH returned payloads with BOTH HTTP bodies;
an already-existing hello.html cannot establish automatic publication.
The nginx probe makes a uniquely marked index request and missing-page request,
then 25 concurrent loopback requests. It returns raw status/body/timing, syntax
check output, and current logs from the actual candidate. It does not change
configuration. Request logs and rate-limit state are natural workload effects.
Maximum two workload probes per inspection. A fresh candidate is used for each
independent judgement. The initial read-only file snapshot does not refresh after
these probes. Probe output is public observation, never a correctness label or a
reference solution. Explain what it establishes and what remains unverified.
'''


def decode_probe(code):
    if not isinstance(code,str) or not code.lstrip().startswith('rsi-calibration-probe'):return None
    words=shlex.split(code)
    if len(words)!=2 or words[0]!='rsi-calibration-probe':raise ValueError('One exact workload probe required')
    data=json.loads(words[1])
    if not isinstance(data,dict) or set(data)!={'op'} or data['op'] not in ('git_workflow','nginx_workflow'):
        raise ValueError('Only a fixed public workload, with no extra parameters, is allowed')
    return data['op']


def execute_probe(vm,op,inspection=None):
    factory=vm.factory
    expected='git_workflow' if factory.task==p.TASKS[0] else 'nginx_workflow'
    if op!=expected:raise ValueError('Probe does not match this public task')
    used=getattr(inspection,'_workload_probes',0) if inspection is not None else factory.probe_count
    if used>=2:raise ValueError('Two public workload probes already used in this inspection')
    factory.guard();factory.probe_count+=1
    if inspection is not None:inspection._workload_probes=used+1
    root=factory.output/'WORKLOAD_PROBES'/f'{factory.probe_count:02d}'
    script=p.HERE/'probes'/(op+('.sh' if op=='git_workflow' else '.py'))
    claim(root/'REQUEST.json',dict(utc=utc(),op=op,script_sha256=sha(script),candidate=vm.name))
    started=time.time()
    result=factory.docker.call('exec','-i',vm.name,'timeout','--signal=TERM','--kill-after=5s','60s',
        'bash' if op=='git_workflow' else 'python3','-s' if op=='git_workflow' else '-',
        data=script.read_bytes(),timeout=70,check=False)
    raw=(result.stdout or b'')+(result.stderr or b'')
    with (root/'RESPONSE.raw').open('xb') as f:f.write(raw)
    claim(root/'RESULT.json',dict(utc=utc(),exit_code=result.returncode,seconds=time.time()-started,
        bytes=len(raw),response_sha256=sha(root/'RESPONSE.raw'),side_effects_recorded=True))
    if len(raw)>262144:raise RuntimeError('Workload evidence exceeds fixed bound; raw bytes retained')
    tr=_trace(raw.decode(errors='replace'),result.returncode)
    tr.secs=time.time()-started
    return tr


class Verifier(ParentVerifier):
    def clear_published_report(self):
        super().clear_published_report()
        self._workload_probes=0

    def _run_isolated(self,interpreter,extension,code,timeout):
        if interpreter=='bash':
            try:op=decode_probe(code)
            except (ValueError,TypeError) as exc:return _trace(str(exc),126)
            if op:
                try:return execute_probe(self.vm,op,self)
                except ValueError as exc:return _trace(str(exc),126)
        return super()._run_isolated(interpreter,extension,code,timeout)


class VM(ParentVM):
    def make_verifier_executor(self,vm,**kwargs):return Verifier(vm,**kwargs)


class Factory(ParentFactory):
    def __init__(self,*args,task,**kwargs):
        super().__init__(*args,**kwargs);self.task=task;self.probe_count=0
    def create(self,*args,**kwargs):
        vm=super().create(*args,**kwargs);vm.__class__=VM;return vm


class Runtime(ParentRuntime):
    def guard(self):
        super().guard()
        if time.time()>=self.deadline-900:
            raise RuntimeError('No new operation in final 900 seconds of original work clock')

    def factory(self,position,*,task,docker=None):
        f=Factory(self.resources,self.run_id,self.root/'positions'/position,guard=self.guard,
                  docker=docker or Docker(self.root/'DOCKER_EVENTS.jsonl'),runtime=self,task=task)
        with self.mutex:self.factories.append(f)
        return f

    def backend(self,position):
        from .transport import Hybrid
        with self.mutex:
            if position in getattr(self,'_lanes',set()):raise ValueError('Duplicate active lane')
            b=Hybrid(self.root/'positions'/position/'transport',luna=self.luna,haiku=self.haiku,
                run_id=self.run_id,**self.limits,max_seconds=max(.001,self.deadline-time.time()),guard=self.guard,lane=position)
            self._lanes=getattr(self,'_lanes',set())|{position};self.backends.append(b)
        lane=lanes.Lane(position,b.chat);lane.backend=b;lane.fatal=b.fatal
        return lane


def preserve_rootfs(vm,root,label):
    """Exact file-state artifact, not a claim to save RAM or running processes."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    raw=root/(label+'.tar');compressed=root/(label+'.tar.gz')
    if raw.exists() or compressed.exists():raise RuntimeError('Rootfs archive identity already used')
    vm.factory.docker.call('export','--output',str(raw),vm.name,timeout=180)
    with raw.open('rb') as source,gzip.open(compressed,'xb',compresslevel=1) as target:
        shutil.copyfileobj(source,target,1024*1024)
    info=dict(utc=utc(),container=vm.name,tar_bytes=raw.stat().st_size,tar_sha256=sha(raw),
              compressed_bytes=compressed.stat().st_size,compressed_sha256=sha(compressed),path=str(compressed),
              includes_filesystem=True,includes_process_memory=False)
    claim(root/(label+'.json'),info)
    raw.unlink() # Lossless compressed archive is retained, hash of both representations recorded.
    return info

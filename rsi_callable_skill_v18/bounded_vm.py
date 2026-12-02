"""Scoped VM and official Verifier lifecycle with campaign wall deadlines."""
import shlex
import subprocess
import threading
from pathlib import Path
from rsiagent_return_v3.docker_vm import Factory, Docker, DockerVM, ContainerVerifier
from rsiagent_return_v3.transport import InfrastructureFailure
from .budget import BudgetExpired
from .scratch import flatten_scratch,check_scratch

WRITE_FILE='mkdir -p -- "$(dirname -- "$1")" && cat > "$1"'
CLEAN_TMP='find /tmp -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +'


class BoundedDocker:
    def __init__(self,base,budget):self.base,self.budget=base,budget
    def call(self,*args,timeout=180,**kwargs):
        cleanup=(args[0] in ('rm','unpause') or args[:2] in (('image','rm'),('volume','rm')))
        stage='closeout' if cleanup else None
        self.budget.guard_environment(stage)
        if len(args)>6 and args[0]=='exec' and args[3:6]==('timeout','--signal=TERM','--kill-after=10s'):
            args=list(args);index=6
            # Existing adapter command is timeout --signal=TERM --kill-after=10s Ns.
            left=self.budget.remaining(stage)
            if left<=11:raise BudgetExpired('Insufficient guest TERM/KILL allowance')
            args[index]=str(min(float(args[index].removesuffix('s')),left-11))+'s'
        try:return self.base.call(*args,timeout=self.budget.timeout(timeout,stage),**kwargs)
        except InfrastructureFailure as exc:
            if (stage is None and self.budget.current_stage()=='grade'
                    and isinstance(exc.__cause__,subprocess.TimeoutExpired)
                    and self.budget.remaining('grade')<=0):
                raise BudgetExpired('Native grading control deadline') from exc
            raise
    def absent(self,name):
        # Query only with bounded closeout control calls; avoid the base's
        # uninterruptible fixed sleeps and retain the lease on any uncertainty.
        with self.budget.stage('closeout'):
            p=self.call('ps','-a','--filter','name=^/'+name+'$','--format','{{.Names}}',timeout=45,check=False)
        if p.returncode:raise InfrastructureFailure('Container absence not established; lease retained')
        return not p.stdout.strip()


class BoundedFactory(Factory):
    def __init__(self,resources,run_id,output,*,budget,guard=lambda:None,docker=None):
        output=Path(output)
        self.budget=budget;self.outer_guard=guard
        self.actor_slots=threading.BoundedSemaphore(2);self.helper_slots=threading.BoundedSemaphore(2)
        def guarded():guard();budget.guard_environment()
        super().__init__(resources,run_id,output,guard=guarded,docker=BoundedDocker(docker or Docker(output/'CONTAINERS.jsonl'),budget))
    def _acquire(self,slots):
        while not slots.acquire(timeout=.1):self.guard()
    def create(self,*args,**kwargs):
        slots=self.actor_slots if kwargs.get('role','actor')=='actor' else self.helper_slots
        self._acquire(slots)
        try:
            vm=super().create(*args,**kwargs);vm.__class__=BoundedVM;vm.stream_slots=slots;return vm
        except BaseException:slots.release();raise
    def promote_to_grading(self,vm):
        self._acquire(self.helper_slots)
        vm.stream_slots.release();vm.stream_slots=self.helper_slots
    def close(self):
        with self.budget.stage('closeout'):return super().close()


class BoundedVM(DockerVM):
    def run_script(self,lang,code,timeout=600,cap=0,**kwargs):
        # Guest timeout + kill-after must finish within the model/grade window.
        # The host call is joined normally; never cancel a future and abandon
        # guest work. Leave 11 seconds for TERM/KILL, then native grade remains.
        left=self.factory.budget.remaining()
        if left<=11:raise BudgetExpired('Insufficient guest TERM/KILL allowance')
        timeout=min(float(timeout),left-11)
        return super().run_script(lang,code,timeout=timeout,cap=cap,**kwargs)
    def write_bytes(self,path,data):
        self.factory.guard()
        self.factory.docker.call('exec','-i',self.name,'sh','-c',WRITE_FILE,'sh',path,data=data,timeout=3600)
    def make_verifier_executor(self,vm,**kwargs):return SafeContainerVerifier(vm,**kwargs)
    def close(self):
        was_closed=self.closed
        with self.factory.budget.stage('closeout'):result=super().close()
        if not was_closed and self.closed and getattr(self,'stream_slots',None):
            self.stream_slots.release();self.stream_slots=None
        return result


class SafeContainerVerifier(ContainerVerifier):
    def _run_isolated(self,interpreter,extension,code,timeout):
        from rsiagent_return_v3.boundary import guard_program
        guard_program(code)
        clean=self.clone.run_script('bash',CLEAN_TMP,timeout=60)
        if clean.exit_code:raise InfrastructureFailure('Private verifier temporary cleanup failed')
        if interpreter=='python3':
            return self.clone.run_script('python','import os\nos.environ["VERIFIER_SCRATCH"]='+repr(self.workspace)+'\n'+code,timeout=timeout)
        return self.clone.run_script('bash','export VERIFIER_SCRATCH='+shlex.quote(self.workspace)+'\n'+code,timeout=timeout)
    def export_scratch(self):
        if not self._initialized or self._closed:return self._scratch_archive
        # Export/closing preserves artifacts after model expiry inside the
        # group's grade/cleanup window, without starting additional model work.
        with self.vm.factory.budget.stage('grade'):
            p=self.vm.factory.docker.call('exec',self.clone.name,'tar','-czf','-','-C',self.workspace,'.',timeout=600,check=False)
        if p.returncode not in (0,1):raise InfrastructureFailure('Verifier scratch export failed')
        return flatten_scratch(p.stdout)
    def _restore_scratch(self,data):
        check_scratch(data)
        self.vm.factory.docker.call('exec','-i',self.clone.name,'tar','-xzf','-','-C',self.workspace,
            '--no-same-owner','--no-same-permissions',data=data)
    def close(self):
        with self.vm.factory.budget.stage('grade'):return super().close()

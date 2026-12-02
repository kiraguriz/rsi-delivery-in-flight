"""Run Harbor's native TB2 grader only after a durable public position lock.

This module provides the environment transport, not task-specific scoring code.
It never exposes score files, tests or reference solutions to a model role.
"""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from .protocol import TASK_ROOTS,public_task
from rsiagent_return_v3.records import claim,sha
from rsiagent_return_v3.transport import InfrastructureFailure

class Environment:
    def __init__(self,vm,timeout):
        from harbor.models.task.config import TaskOS
        self.vm,self.timeout=vm,timeout
        self.os=TaskOS.LINUX
        self.capabilities=SimpleNamespace(mounted=False)
        self.default_user='root'

    async def exec(self,command,env=None,user=None,**kwargs):
        import shlex
        prefix=''
        if env:prefix=''.join('export '+k+'='+shlex.quote(v)+'\n' for k,v in env.items())
        result=await asyncio.to_thread(self.vm.run_script,'bash',prefix+command,timeout=self.timeout)
        return SimpleNamespace(return_code=result.exit_code,stdout=result.stdout,stderr='')

    async def upload_dir(self,source_dir,target_dir):
        await self.exec('mkdir -p '+target_dir)
        await asyncio.to_thread(self.vm.factory.docker.call,'cp',str(Path(source_dir))+ '/.',
                                self.vm.name+':'+target_dir,timeout=600)

    async def download_dir(self,source_dir,target_dir):
        Path(target_dir).mkdir(parents=True,exist_ok=True)
        await asyncio.to_thread(self.vm.factory.docker.call,'cp',self.vm.name+':'+source_dir+'/.',
                                str(target_dir),timeout=600)

async def _grade(vm,task_name,root):
    from harbor.models.task.task import Task
    from harbor.models.trial.paths import TrialPaths
    from harbor.verifier.verifier import Verifier
    paths=TrialPaths(trial_dir=Path(root));paths.mkdir()
    task=Task(TASK_ROOTS[task_name])
    if task.config.verifier.env:
        raise InfrastructureFailure('Native grader requests an unreviewed environment override')
    env=Environment(vm,public_task(task_name)['metadata']['verifier']['timeout_sec'])
    result=await Verifier(task,paths,env).verify()
    return result.model_dump(mode='json')

def grade(vm,task_name,root,public_lock):
    public_lock=Path(public_lock)
    if not public_lock.is_file():
        raise InfrastructureFailure('Scoring before public commitment is prohibited')
    claim(Path(root)/'GRADE_START.json',dict(public_lock_sha256=sha(public_lock)))
    result=asyncio.run(_grade(vm,task_name,Path(root)/'native'))
    claim(Path(root)/'SCORE.json',result)
    return result

"""prove-plus-comm positive control (no model): grade the G line's kept pre-grading snapshots with the container
working directory at /app (as the harness ran it) and at /workspace (the task's own WORKDIR), plus the pristine image
at /workspace. Native grader only; writes rewards to RESULT.json and the grader's files under OUT."""
import asyncio
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from rsi_gline_v1_20261129 import images  # noqa: E402
from rsi_bline_v1_20261114 import tasks  # noqa: E402
from rsiagent_return_v3.grading import Environment  # noqa: E402

TASK = tasks.BASE / 'gline-v1-tasks' / 'prove-plus-comm'
IMAGE = 'alexgshaw/prove-plus-comm:20251031'
LEG = Path('/Volumes/Apple/ResearchRuntime/gline-v1/rsi-gline1-gs-low-ppc-1-1')
OUT = Path('/Volumes/Apple/ResearchRuntime/gline-v1/ppc-workdir-control-v1')
POSITIONS = [f'b01-sh-a{k}' for k in range(1, 9)]


def docker(*args, timeout=600, data=None):
    p = subprocess.run([images.DOCKER, *args], input=data, capture_output=True, timeout=timeout,
                       env=dict(__import__('os').environ, **images.ENV))
    return SimpleNamespace(returncode=p.returncode, stdout=p.stdout, stderr=p.stderr)


class Shim:
    """The two calls rsiagent_return_v3.grading.Environment makes on a DockerVM."""
    def __init__(self, name):
        self.name = name
        self.factory = SimpleNamespace(docker=SimpleNamespace(call=self.call))

    def call(self, *args, timeout=600, **_):
        p = docker(*args, timeout=timeout)
        if p.returncode:
            raise RuntimeError(f'docker {args[0]} failed: {p.stderr.decode(errors="replace")[-300:]}')
        return p

    def run_script(self, lang, code, timeout=600, **_):
        p = docker('exec', '-i', self.name, 'timeout', '--signal=TERM', '--kill-after=10s', f'{max(1, timeout)}s',
                   'bash', '-s', data=code.encode(), timeout=timeout + 45)
        return SimpleNamespace(stdout=(p.stdout + p.stderr).decode(errors='replace'), exit_code=p.returncode)


async def verify(name, trial):
    from harbor.models.task.task import Task
    from harbor.models.trial.paths import TrialPaths
    from harbor.verifier.verifier import Verifier
    paths = TrialPaths(trial_dir=trial)
    paths.mkdir()
    task = Task(TASK)
    assert not task.config.verifier.env
    result = await Verifier(task, paths, Environment(Shim(name), 900.0)).verify()
    return result.model_dump(mode='json')


def grade(image, workdir, label):
    name = f'ppc-control-{label}'
    docker('rm', '-f', name)
    run = docker('run', '-d', '--name', name, '--memory', '2147483648', '--cpus', '1',
                 '--security-opt', 'no-new-privileges', '--env', 'HOME=/home/user', '--workdir', workdir,
                 '--entrypoint', '/bin/sh', image, '-c', 'while :; do sleep 3600; done')
    if run.returncode:
        raise RuntimeError(run.stderr.decode(errors='replace'))
    # The harness makes these at container creation (rsiagent_return_v3/docker_vm.py, line 105).
    made = Shim(name).run_script('bash', 'mkdir -p /home/user /home/user/work /home/user/.memory /logs/verifier', 60)
    if made.exit_code:
        raise RuntimeError(made.stdout)
    try:
        result = asyncio.run(verify(name, OUT / label))
        reward = (result.get('rewards') or {}).get('reward')
        return dict(label=label, workdir=workdir, image=image, reward=reward)
    finally:
        docker('rm', '-f', name)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    started = datetime.now(timezone.utc).isoformat()
    with images.vm():
        env = json.loads(docker('image', 'inspect', IMAGE).stdout)[0]['Config']['Env']
        changes = sum((['--change', f'ENV {e}'] for e in env), [])
        rows.append(grade(IMAGE, '/workspace', 'pristine-workspace'))
        for pos in POSITIONS:
            snap = LEG / 'positions' / pos / 'candidate' / 'BEFORE_GRADING.tar.gz'
            tag = f'ppc-control:{pos}'
            with snap.open('rb') as f:
                unzip = subprocess.Popen(['gunzip', '-c'], stdin=f, stdout=subprocess.PIPE)
                imp = subprocess.run([images.DOCKER, 'import', *changes, '-', tag], stdin=unzip.stdout,
                                     capture_output=True, env=dict(__import__('os').environ, **images.ENV), timeout=1800)
                unzip.wait()
            if imp.returncode or unzip.returncode:
                raise RuntimeError(f'{pos}: import failed: {imp.stderr.decode(errors="replace")[-300:]}')
            for workdir, short in (('/app', 'app'), ('/workspace', 'workspace')):
                rows.append(dict(grade(tag, workdir, f'{pos}-{short}'), position=pos))
            docker('image', 'rm', '-f', tag)
            print(pos, [r['reward'] for r in rows[-2:]], flush=True)
    original = {}
    for pos in POSITIONS:
        for g in ('grading', 'grading2'):
            score = json.loads((LEG / 'positions' / pos / g / 'SCORE.json').read_text())
            original.setdefault(pos, []).append((score.get('rewards') or {}).get('reward'))
    (HERE / 'RESULT.json').write_text(json.dumps(dict(
        started=started, ended=datetime.now(timezone.utc).isoformat(), task='prove-plus-comm', leg=LEG.name,
        image=IMAGE, image_env=env, rows=rows, original_scores=original, model_requests=0), indent=1))


if __name__ == '__main__':
    main()

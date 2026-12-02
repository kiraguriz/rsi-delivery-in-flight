"""Disposable networkless stdlib Python workers; hidden grading never shares an actor."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tarfile
import threading
import time
import uuid
from pathlib import Path, PurePosixPath

DOCKER = '/opt/homebrew/bin/docker'
LABEL = 'research.skill_sharing_v1'
RUNTIME = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
DOCKER_ENV = {'DOCKER_CONFIG': str(RUNTIME / 'docker-config'),
              'LIMA_HOME': str(RUNTIME.parent / 'tb2-lima'),
              'DOCKER_DEFAULT_PLATFORM': 'linux/amd64'}
SLOTS = threading.BoundedSemaphore(4)
MAX_TEXT = 32_768
MAX_SUBMISSION = 2 * 1024 * 1024
MAX_FILE = 256 * 1024


def _name(value):
    return re.sub('[^a-z0-9-]', '-', value.lower())[:48]


def _relative(value):
    p = PurePosixPath(value)
    if p.is_absolute() or not p.parts or any(x in ('..', '') for x in p.parts):
        raise ValueError('Unsafe relative input path')
    return str(p)


def _tar(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as archive:
        for path, value in sorted(files.items()):
            data = value.encode('utf-8')
            item = tarfile.TarInfo(path)
            item.size = len(data)
            item.mode = 0o444 if path.startswith('public/') else 0o644
            item.uid = item.gid = 0 if path.startswith('public/') else 65532
            archive.addfile(item, io.BytesIO(data))
    return stream.getvalue()


class DockerEnvironment:
    def __init__(self, task_id, position_id, runtime_dir, image, docker_context='colima-tb2'):
        self.task_id, self.position_id = task_id, position_id
        self.runtime_dir, self.image = Path(runtime_dir), image
        self.docker_context = docker_context
        self.name = 'ssv1-' + _name(position_id) + '-' + uuid.uuid4().hex[:10]
        self.active = False
        self._slot = False
        self._solution = None
        self._submission = {}

    def _call(self, args, *, timeout=60, data=None):
        return subprocess.run([DOCKER, '--context', self.docker_context, *args],
                              input=data, capture_output=True, timeout=timeout,
                              env={**os.environ, **DOCKER_ENV, 'DOCKER_CONTEXT': self.docker_context})

    def _require(self, args, **kwargs):
        p = self._call(args, **kwargs)
        if p.returncode:
            raise RuntimeError('Docker operation failed: ' + p.stderr.decode('utf-8', 'replace')[:2000])
        return p

    def start(self, public_dir, payload_files):
        if self.active or self._slot:
            raise RuntimeError('Environment already started')
        files = {}
        if public_dir is not None:
            public_dir = Path(public_dir)
            if public_dir.is_symlink():
                raise ValueError('Public root must not be a symlink')
            for path in sorted(public_dir.rglob('*')):
                if path.is_symlink():
                    raise ValueError('Public inputs must not contain symlinks')
                if path.is_file():
                    files['public/' + _relative(path.relative_to(public_dir).as_posix())] = path.read_text()
        files.update({'work/' + _relative(k): v for k, v in payload_files.items()})
        self._start_files(files)

    def _start_files(self, files):
        if not SLOTS.acquire(timeout=60):
            raise RuntimeError('Four-container capacity unavailable')
        self._slot = True
        try:
            self._require(['run', '-d', '--pull=never', '--name', self.name,
                           '--label', LABEL + '=true', '--label', 'research.position=' + self.position_id,
                           '--label', 'research.run_owner=' + os.environ.get('SKILL_SHARING_RUN_OWNER', 'manual'),
                           '--network', 'none', '--user', '65532:65532', '--cap-drop', 'ALL',
                           '--security-opt', 'no-new-privileges', '--read-only', '--cpus', '1',
                           '--memory', '1g', '--memory-swap', '1g', '--pids-limit', '64',
                           '--tmpfs', '/work:rw,nosuid,nodev,size=128m,mode=1777',
                           '--tmpfs', '/tmp:rw,nosuid,nodev,size=64m,mode=1777',
                           '--tmpfs', '/public:rw,nosuid,nodev,size=64m,mode=0755',
                           '--workdir', '/work', '--env', 'HOME=/tmp',
                           '--env', 'PYTHONDONTWRITEBYTECODE=1', '--entrypoint', 'python',
                           self.image, '-c', 'import time; time.sleep(86400)'])
            self.active = True
            # Only trusted host initialization uses uid 0; no host path is mounted.
            for prefix, user in [('public/', '0:0'), ('work/', '65532:65532')]:
                selected = {k: v for k, v in files.items() if k.startswith(prefix)}
                if selected:
                    self._require(['exec', '-i', '--user', user, self.name, 'tar',
                                   '--no-same-owner', '-xf', '-', '-C', '/'], data=_tar(selected))
        except BaseException:
            self.close()
            raise

    def execute(self, command, timeout=60):
        if not self.active:
            raise RuntimeError('Environment is not active')
        if not 0 < timeout <= 300:
            raise ValueError('Command timeout outside allowed range')
        started = time.monotonic()
        # The isolated wrapper emits only a bounded JSON tool result. Kill the entire
        # command process group on timeout/output overflow, including descendants.
        wrapper = r"""
import json,os,resource,selectors,signal,subprocess,sys,time
usage=resource.getrusage(resource.RUSAGE_CHILDREN);cpu_before=usage.ru_utime+usage.ru_stime
p=subprocess.Popen(['/bin/sh','-lc',sys.argv[1]],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
s=selectors.DefaultSelector();s.register(p.stdout,selectors.EVENT_READ)
buf=bytearray();end=time.monotonic()+float(sys.argv[2]);reason=None
while s.get_map():
    if time.monotonic()>=end: reason='timeout';break
    for key,_ in s.select(min(.1,max(0,end-time.monotonic()))):
        chunk=os.read(key.fd,4096)
        if not chunk:s.unregister(key.fileobj);continue
        remaining=32768-len(buf);buf.extend(chunk[:remaining])
        if len(chunk)>remaining:reason='output_limit';break
    if reason:break
if reason:
    try:os.killpg(p.pid,signal.SIGKILL)
    except ProcessLookupError:pass
try:code=p.wait(timeout=2)
except subprocess.TimeoutExpired:
    os.killpg(p.pid,signal.SIGKILL);code=p.wait();reason=reason or 'timeout'
usage=resource.getrusage(resource.RUSAGE_CHILDREN);cpu=max(0.,usage.ru_utime+usage.ru_stime-cpu_before)
print(json.dumps({'cpu_seconds':cpu,'cpu_scope':'waited_child_processes_only','exit_code':124 if reason=='timeout' else (125 if reason else code),'output':buf.decode('utf-8','replace'),'timed_out':reason=='timeout','output_truncated':reason=='output_limit'},ensure_ascii=True))
"""
        try:
            p = self._call(['exec', '--user', '65532:65532', self.name, 'python', '-I', '-c',
                            wrapper, command, str(timeout)], timeout=timeout + 5)
            if p.returncode:
                result = {'exit_code': p.returncode, 'output': p.stderr.decode('utf-8', 'replace')[:MAX_TEXT],
                          'cpu_seconds': None, 'cpu_scope': 'waited_child_processes_only'}
            else:
                result = json.loads(p.stdout)
            result['duration_seconds'] = time.monotonic() - started
            return result
        except subprocess.TimeoutExpired:
            self.close()  # docker exec timeout alone leaves its in-container process alive.
            return {'exit_code': 124, 'output': 'Command timed out; environment closed.',
                    'duration_seconds': time.monotonic() - started, 'timed_out': True,
                    'cpu_seconds': None, 'cpu_scope': 'waited_child_processes_only'}

    def _read(self, path):
        code = ('import os,sys; '
                'f=os.open(sys.argv[1],os.O_RDONLY|os.O_NOFOLLOW); '
                f'd=os.read(f,{MAX_TEXT + 1}); os.close(f); '
                f'assert len(d)<={MAX_TEXT}; sys.stdout.buffer.write(d)')
        p = self._call(['exec', '--user', '65532:65532', self.name, 'python', '-c', code, path])
        return p.stdout.decode('utf-8', 'replace') if p.returncode == 0 else None

    def collect_submission(self):
        """Collect regular UTF-8 source artifacts only; ignore all symlinks."""
        if not self.active:
            return dict(self._submission)
        code = r"""
import json,os,pathlib,stat,sys
root=pathlib.Path('/work');files={};total=0
for directory,dirs,names in os.walk(root,followlinks=False):
    dirs[:]=sorted(d for d in dirs if not (pathlib.Path(directory)/d).is_symlink())
    for name in sorted(names):
        p=pathlib.Path(directory)/name
        if p.suffix not in {'.py','.json','.txt','.md'} or not stat.S_ISREG(p.lstat().st_mode):continue
        if p.stat().st_size>262144:raise ValueError('Submission file exceeds 256 KiB')
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        try:data=os.read(fd,262145)
        finally:os.close(fd)
        if len(data)>262144:raise ValueError('Submission file exceeds 256 KiB')
        rel=p.relative_to(root).as_posix();total+=len(data)+len(rel.encode('utf-8'))
        if total>2097152:raise ValueError('Submission exceeds 2 MiB')
        files[rel]=data.decode('utf-8')
print(json.dumps(files,ensure_ascii=False))
"""
        p = self._call(['exec', '--user', '65532:65532', self.name, 'python', '-I', '-c', code])
        if p.returncode:
            raise ValueError('Submission does not satisfy the public artifact contract')
        files = json.loads(p.stdout)
        if not isinstance(files, dict):
            raise ValueError('Invalid submission collection')
        total = 0
        for path, value in files.items():
            if _relative(path) != path or PurePosixPath(path).suffix not in {'.py', '.json', '.txt', '.md'}:
                raise ValueError('Invalid submission path')
            size = len(value.encode('utf-8'))
            total += size + len(path.encode('utf-8'))
            if size > MAX_FILE or total > MAX_SUBMISSION:
                raise ValueError('Submission size limit exceeded')
        self._submission = files
        self._solution = files.get('solution.py')
        return dict(files)

    def collect_solution(self):
        return self.collect_submission().get('solution.py')

    def grade(self, cases, judge_callable=None):
        """Return host-only actuals; judge(actual, expected) never runs inside Docker."""
        try:
            submission = self.collect_submission()
        finally:
            self.close()  # Kill every actor background process before exposing any hidden case.
        results = []
        for case in cases:
            row = {'id': case['id'], 'actual': None, 'exit_code': None, 'output': '', 'duration_seconds': 0.0,
                   'cpu_seconds': None, 'cpu_scope': 'waited_child_processes_only'}
            if 'solution.py' in submission:
                worker = DockerEnvironment(self.task_id, self.position_id + '-grade', self.runtime_dir,
                                           self.image, self.docker_context)
                try:
                    files = {'public/data/' + _relative(k): v for k, v in case['files'].items()}
                    files.update({'work/' + _relative(k): v for k, v in submission.items() if k != 'output.json'})
                    worker._start_files(files)
                    row.update(worker.execute('python /work/solution.py /public/data /work/output.json'))
                    text = worker._read('/work/output.json') if worker.active else None
                    if text is not None:
                        try:
                            row['actual'] = json.loads(text)
                        except json.JSONDecodeError:
                            row['parse_error'] = True
                finally:
                    worker.close()
            if judge_callable is not None:
                row['passed'] = row['exit_code'] == 0 and bool(judge_callable(row['actual'], case['expected']))
            results.append(row)
        return results

    def close(self):
        if not self._slot:
            return
        # Removal is safe by this instance's unguessable name, never by wildcard.
        p = self._call(['rm', '-f', self.name])
        if p.returncode and b'No such container' not in p.stderr:
            raise RuntimeError('Container removal failed; retaining capacity reservation')
        self.active = False
        self._slot = False
        SLOTS.release()


def smoke(image, runtime_dir, docker_context='colima-tb2'):
    """Synthetic lifecycle smoke. Requires the inherited shared lock; no model calls."""
    import tempfile
    from .supervise import verify_inherited_lock
    lock = verify_inherited_lock()
    solution = ("import json,sys\nfrom pathlib import Path\n"
                "from memory.skill_A import read_numbers\n"
                "Path(sys.argv[2]).write_text(json.dumps({'sum':sum(read_numbers(sys.argv[1]))}))\n")
    helper = ("import json\nfrom pathlib import Path\n"
              "def read_numbers(root):\n return json.loads((Path(root)/'data.json').read_text())['numbers']\n")
    actor = DockerEnvironment('synthetic-smoke', 'synthetic-smoke', runtime_dir, image, docker_context)
    try:
        with tempfile.TemporaryDirectory(prefix='skill-sharing-smoke-') as public:
            Path(public, 'data').mkdir()
            Path(public, 'data/data.json').write_text('{"numbers":[1,2]}')
            actor.start(public, {'solution.py': solution, 'memory/skill_A.py': helper})
        execution = actor.execute('python /work/solution.py /public/data /work/output.json')
        if execution['exit_code'] != 0:
            raise RuntimeError('Synthetic actor smoke failed')
        submission = actor.collect_submission()
        if submission.get('memory/skill_A.py') != helper or submission.get('solution.py') != solution:
            raise RuntimeError('Synthetic helper collection failed')
        cases = [{'id': 'synthetic-a', 'files': {'data.json': '{"numbers":[4,5]}'}, 'expected': {'sum': 9}},
                 {'id': 'synthetic-b', 'files': {'data.json': '{"numbers":[-2,1]}'}, 'expected': {'sum': -1}}]
        results = actor.grade(cases, lambda actual, expected: actual == expected)
        if not all(r.get('passed') for r in results) or len(results) != 2 or actor.active:
            raise RuntimeError('Synthetic isolated grader smoke failed')
        observed = [execution] + results
        cpu = [r.get('cpu_seconds') for r in observed]
        return {'passed': True, 'model_requests': 0, 'image': image, 'lock_inode': lock['inode'],
                'tool_execution_seconds': sum(r.get('duration_seconds', 0) for r in observed),
                'tool_waited_child_cpu_seconds': sum(cpu) if all(v is not None for v in cpu) else None,
                'cpu_scope': 'waited_child_processes_only',
                'helper_collected': True, 'actor_closed_before_grading': True,
                'cases': [{'id': r['id'], 'passed': r['passed']} for r in results]}
    finally:
        actor.close()

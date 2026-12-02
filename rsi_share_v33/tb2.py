"""TB2 containers and the native grader for the pilot, through Codex's frozen adapter (rsiagent_return_v3).

Codex's files are not changed; this process gives its containers three v5 behaviours:
  * practice and Curriculum containers are the task image without the target's own input and without the
    empty /logs/verifier that the adapter creates for grading (a listing of it read as a grader surface);
  * a model program that names a grader surface is refused with a neutral message (exit 126) instead of an
    exception, for Actors, Verifiers and exams alike, so it no longer ends the branch, the arm or the exam;
  * v17 retains the original Actor container and its processes during inspection. Files are inspected in a
    separate read-only, disconnected snapshot; fixed observational probes can reach the original live service.
    Both practice and exams use this boundary. A verifier waits for a fourth lease when the pool is full.
    ReleasingVerifier remains below only for predecessor regression checks; it is not selected by PilotVM.
Frozen-memory exams and grading use the original task. Grading runs Harbor's verifier only after the
position's public lock exists.

v10: a Verifier's scratch goes to its next inspection with every file archived as a file of its own. Codex's
export (ContainerVerifier.export_scratch) writes a file's second hard link inside the scratch as a hard-link entry,
and Codex's restore refuses any entry that is not a file or a directory ('Unsafe scratch archive'): a Verifier that
ran a local `git clone` in its scratch (git hard-links the objects) ended the exam at its next inspection (opus-scr1,
configure-git-webserver-1 and its rerun). Symlinks and special files stay out, as in Codex's export; directories now
go in, so empty ones (git's refs/tags) come back.

v11: no step of the harness runs python3 in a task container. configure-git-webserver's image is ubuntu:24.04 with
curl and no python3 (opus-scr2 stopped in its preflight: the Verifier's /tmp cleanup is a python3 program), and
Codex's adapter also writes files (push_file: project replay, frozen memory) and keeps the Verifier's scratch with
python3 programs in the container. Here they use the image's sh, find, tar and cat: write_bytes, the Verifier's /tmp
cleanup (CLEAN_TMP; the rest of Codex's _run_isolated as it is), its scratch export (tar in the container, then
flatten_scratch here: files and directories only) and its restore (Codex's check, check_scratch, here; then tar in
the container). A model program in python3 still needs python3 in the container, as before.

v13: the practice path runs on this image for the first time, and the framework itself runs two python3 programs in a
practice container: after every branch's Verifier, the check that the Actor's execution evidence reached the guest
unchanged (explore.practice_loop._verify_actor_execution_evidence), and, for a project that holds a symlink, the
check of each link in the replayed candidate (explore.provisioning._verify_symlinks_in_guest). install_guest_checks()
replaces both, in this process only, with the same checks done by sh, find, sha256sum and readlink in the container
and the comparison here; the framework's files are not changed.
"""
import asyncio
import hashlib
import io
import posixpath
import re
import shlex
import tarfile
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from rsiagent_return_v3.docker_vm import ContainerVerifier, DockerVM, Factory
from rsiagent_return_v3.records import claim, event, sha
from rsiagent_return_v3.transport import InfrastructureFailure
from . import fence, protocol

PRACTICE_ROLES = {'curriculum', 'practice', 'writer'}
REFUSAL = 'This path is not available in this environment. Nothing was run.'
# v11: shell forms of Codex's python3 helpers (DockerVM.write_bytes; ContainerVerifier's /tmp cleanup)
WRITE_FILE = 'mkdir -p -- "$(dirname -- "$1")" && cat > "$1"'
CLEAN_TMP = 'find /tmp -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +'


def flatten_scratch(data):
    """A scratch archive (tar -czf - -C <scratch> .) as one of directories and regular files only: a hard link becomes
    a file with its target's bytes, a symlink or special file is left out (Codex's export leaves them out too), and
    the archive's own '.' goes."""
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as source, \
            tarfile.open(fileobj=out, mode='w:gz') as target:
        for m in source.getmembers():
            name = posixpath.normpath(m.name)
            if name == '.':
                continue
            info = tarfile.TarInfo(name)
            info.mode, info.mtime = m.mode, m.mtime
            if m.isdir():
                info.type = tarfile.DIRTYPE
                target.addfile(info)
            elif m.isfile() or m.islnk():
                try:
                    content = source.extractfile(m).read()     # a hard link reads its target's bytes
                except KeyError:                               # its target is not in the archive
                    continue
                info.size = len(content)
                target.addfile(info, io.BytesIO(content))
    return out.getvalue()


def check_scratch(data):
    """Codex's restore check (ContainerVerifier._restore_scratch), here before the archive goes in."""
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as t:
        for m in t.getmembers():
            parts = PurePosixPath(m.name)
            if parts.is_absolute() or '..' in parts.parts or not (m.isfile() or m.isdir()):
                raise InfrastructureFailure('Unsafe scratch archive')


# v13: the guest side of the evidence check (verify_actor_evidence); find without -printf, so the dry run's shims run it
EVIDENCE_LISTING = """[ -d "$1" ] && [ ! -L "$1" ] && cd "$1" || { echo RSI_EVIDENCE_NOT_DIR; exit 0; }
echo RSI_EVIDENCE_OTHER; find . -mindepth 1 ! -type f ! -type d
echo RSI_EVIDENCE_DIRS; find . -mindepth 1 -type d
echo RSI_EVIDENCE_FILES; find . -mindepth 1 -type f -exec sha256sum {} +
echo RSI_EVIDENCE_END
"""
EVIDENCE_SECTIONS = ('RSI_EVIDENCE_OTHER', 'RSI_EVIDENCE_DIRS', 'RSI_EVIDENCE_FILES', 'RSI_EVIDENCE_END')


def _listing_sections(out):
    """EVIDENCE_LISTING's output as {section: lines}, or None when it is not whole."""
    lines = [line.rstrip('\r') for line in (out or '').splitlines()]
    if [line for line in lines if line in EVIDENCE_SECTIONS] != list(EVIDENCE_SECTIONS):
        return None
    marks = [lines.index(name) for name in EVIDENCE_SECTIONS]
    return {name: [line for line in lines[start + 1:end] if line]
            for name, start, end in zip(EVIDENCE_SECTIONS, marks, marks[1:])}


def verify_actor_evidence(vm, evidence, guest_path=None):
    """The framework's _verify_actor_execution_evidence without python3 in the guest: the guest view must hold exactly
    the files of the host manifest (evidence['path']/SHA256SUMS, the bytes that were pushed) with their hashes, its
    own SHA256SUMS hashing to evidence['manifest_sha256'], the directories those files imply, and nothing else."""
    from explore.practice_loop import ACTOR_EXECUTION_EVIDENCE, PracticeInfrastructureError
    guest_path = guest_path or ACTOR_EXECUTION_EVIDENCE
    expected_sha = str(evidence['manifest_sha256'])
    if re.fullmatch(r'[0-9a-f]{64}', expected_sha) is None:
        raise PracticeInfrastructureError('Actor execution evidence manifest hash is malformed')
    failed = PracticeInfrastructureError('Actor execution evidence failed guest hash verification')
    raw = (Path(evidence['path']) / 'SHA256SUMS').read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise failed
    expected = {}
    for line in raw.decode('utf-8', errors='strict').splitlines():
        digest, name = line[:64], line[66:]
        relative = PurePosixPath(name)
        if (len(line) < 67 or line[64:66] != '  ' or re.fullmatch(r'[0-9a-f]{64}', digest) is None or not name
                or relative.is_absolute() or any(part in {'', '.', '..'} for part in relative.parts)
                or name == 'SHA256SUMS' or name in expected):
            raise failed
        expected[name] = digest
    dirs = set()
    for name in expected:
        parent = PurePosixPath(name).parent
        while str(parent) != '.':
            dirs.add(parent.as_posix())
            parent = parent.parent
    sections = _listing_sections(vm.run_command(f'set -- {shlex.quote(guest_path)}\n' + EVIDENCE_LISTING,
                                                timeout=120, cap=0))
    if sections is None:
        raise failed
    files = {}
    for line in sections['RSI_EVIDENCE_FILES']:
        if line[64:66] != '  ' or not line[66:].startswith('./'):
            raise failed
        files[line[68:]] = line[:64]
    found_dirs = {line[2:] for line in sections['RSI_EVIDENCE_DIRS'] if line.startswith('./')}
    if (sections['RSI_EVIDENCE_OTHER'] or len(found_dirs) != len(sections['RSI_EVIDENCE_DIRS'])
            or files.pop('SHA256SUMS', None) != expected_sha or files != expected or found_dirs != dirs):
        raise failed


def verify_symlinks(vm, symlinks):
    """The framework's _verify_symlinks_in_guest without python3 in the guest: each link of the candidate is a link
    with the same target (readlink, no link followed); its mismatches in the framework's form."""
    from explore.provisioning import GUEST_HOME, _symlink_digest
    mismatches = []
    for rel, target in sorted(symlinks.items()):
        link = shlex.quote(rel)
        out = vm.run_command(f'cd {GUEST_HOME} && if [ -L {link} ] && [ "$(readlink -n -- {link}; echo .)" = '
                             f'{shlex.quote(target + ".")} ]; then echo PROJECT_LINK_RC=0; '
                             'else echo PROJECT_LINK_RC=1; fi', timeout=60) or ''
        if 'PROJECT_LINK_RC=0' not in out:
            mismatches.append({'file': rel, 'expected': _symlink_digest(target), 'got': None})
    return mismatches


FRAMEWORK_CHECKS = {}      # the framework's own functions, kept when install_guest_checks replaces them


def install_guest_checks():
    """v13: the two framework checks above in place of their python3 programs, in this process (idempotent)."""
    from explore import phase1_wave, practice_loop, provisioning
    for module, name, check in ((practice_loop, '_verify_actor_execution_evidence', verify_actor_evidence),
                                (phase1_wave, '_verify_actor_execution_evidence', verify_actor_evidence),
                                (provisioning, '_verify_symlinks_in_guest', verify_symlinks)):
        current = getattr(module, name)
        if current is not check:
            FRAMEWORK_CHECKS[(module.__name__, name)] = current
            setattr(module, name, check)    # practice_loop's is _push_actor_execution_evidence's; phase1_wave's
                                            # is _execute_branch's own import of it


def refused(code):
    from env.vm import Trace
    if isinstance(code, str) and fence.SEALED.search(code):
        return Trace(stdout=REFUSAL, exit_code=126, secs=0, timed_out=False)
    return None


class PilotVM(DockerVM):
    """Codex's DockerVM with the refusal, Phase-1 Verifier release, and suspend/resume around it."""
    suspended = False

    def write_bytes(self, path, data):
        """Codex's write_bytes (parent directories made, the bytes written) with sh and cat, not python3."""
        self.factory.docker.call('exec', '-i', self.name, 'sh', '-c', WRITE_FILE, 'sh', path, data=data, timeout=3600)

    def model_program(self, lang, code, timeout=600, cap=0):
        return refused(code) or self.run_script(lang, code, timeout=timeout, cap=cap)

    def make_verifier_executor(self, vm, **kwargs):
        return LiveServiceVerifier(vm, **kwargs)

    def suspend(self):
        """Remove the (paused, snapshotted) container and release its lease; resume() brings it back."""
        self.factory.docker.call('rm', '-f', self.name, timeout=180, check=False)
        if not self.factory.docker.absent(self.name):
            raise InfrastructureFailure('Container remains; lease retained')
        self.factory.resources.release(self.lease)
        with self.factory.mutex:
            self.factory.active.pop(self.name, None)
        event(self.factory.output / 'CONTAINERS.jsonl', 'released', name=self.name, lease=self.lease,
              suspended=True)
        self.suspended = True
        for image in self.__dict__.pop('retained', ()):     # an earlier snapshot this container came from
            self.factory.remove_image(image)

    def resume(self, image):
        """A new container from the snapshot image, in place; later resets still start from the task image.

        The image stays until this container is removed (close() or a reset), then goes with it.
        """
        base = self.image
        replacement = self.factory.create(image, role=self.role, restoring=True)
        replacement.image = base
        self.__dict__.update(replacement.__dict__)
        self.suspended = False
        self.retained = [image]
        self.env = SimpleNamespace(reset=self.reset, is_environment_used=True)
        with self.factory.mutex:
            self.factory.active[self.name] = self

    def close(self):
        if self.suspended:        # its container is already gone and its lease released
            self.closed = True
            return
        super().close()
        for image in self.__dict__.pop('retained', ()):
            self.factory.remove_image(image)


class RefusingVerifier(ContainerVerifier):
    def _run_isolated(self, interpreter, extension, code, timeout):
        """Codex's _run_isolated after the refusal, with its per-program /tmp cleanup in sh (CLEAN_TMP)."""
        from rsiagent_return_v3.boundary import guard_program
        refusal = refused(code)
        if refusal:
            return refusal
        guard_program(code)
        clean = self.clone.run_script('bash', CLEAN_TMP, timeout=60)
        if clean.exit_code:
            raise InfrastructureFailure('Private verifier temporary cleanup failed')
        if interpreter == 'python3':
            wrapper = 'import os\nos.environ["VERIFIER_SCRATCH"]=' + repr(self.workspace) + '\n' + code
            return self.clone.run_script('python', wrapper, timeout=timeout)
        return self.clone.run_script('bash', 'export VERIFIER_SCRATCH=' + shlex.quote(self.workspace) + '\n' + code,
                                     timeout=timeout)

    def export_scratch(self):
        """The scratch as tar makes it in the container, flattened here (flatten_scratch). GNU tar's exit 1 (a file
        changed while it was read, e.g. a log the Verifier's own background process writes) still leaves a whole
        archive."""
        if not self._initialized or self._closed:
            return self._scratch_archive
        p = self.vm.factory.docker.call('exec', self.clone.name, 'tar', '-czf', '-', '-C', self.workspace, '.',
                                        timeout=600, check=False)
        if p.returncode not in (0, 1):
            raise InfrastructureFailure('Verifier scratch export failed: ' + p.stderr.decode(errors='replace')[-500:])
        return flatten_scratch(p.stdout)

    def _restore_scratch(self, data):
        """Codex's check here (check_scratch), then tar in the container, owner and special mode bits not kept."""
        check_scratch(data)
        try:
            self.vm.factory.docker.call('exec', '-i', self.clone.name, 'tar', '-xzf', '-', '-C', self.workspace,
                                        '--no-same-owner', '--no-same-permissions', data=data)
        except InfrastructureFailure as exc:
            raise InfrastructureFailure(f'Verifier scratch restore failed: {exc}') from exc


class LiveServiceVerifier(RefusingVerifier):
    """Keep the real candidate alive; investigate files in an immutable clone.

    Docker commit pauses only while taking the filesystem snapshot. The Actor is
    unpaused before investigation, and never deleted/recreated by the Verifier.
    A second inspection therefore sees the same service processes and container.
    Two practice Actors plus a commit and one verifier fit the existing four
    leases; additional verifiers wait for a lease instead of deleting an Actor.
    """

    def _ensure_workspace(self, timeout):
        from core.verifier_runtime import _trace
        if self._closed:
            return _trace('Closed verifier boundary', 125, infra_fail=True)
        if self._initialized:
            return None
        try:
            self.vm.factory.docker.call('pause', self.vm.name)
            self._candidate_paused = True
            self.snapshot_image = self.vm.factory.snapshot(self.vm)
            self.vm.factory.docker.call('unpause', self.vm.name)
            self._candidate_paused = False
            self.clone = self.vm.factory.create(self.snapshot_image, role='verifier', readonly=True,
                                                private_paths=self.private_paths, workspace=self.workspace)
            if self._scratch_archive:
                self._restore_scratch(self._scratch_archive)
            self._initialized = True
        except BaseException:
            self.close()
            raise
        return None

    def _run_isolated(self, interpreter, extension, code, timeout):
        from .services import probe
        from rsiagent_return_v3.boundary import guard_program
        refusal = refused(code)
        if refusal:
            return refusal
        guard_program(code)
        if interpreter == 'bash':
            result = probe(self.vm, code, timeout)
            if result is not None:
                return result
        return super()._run_isolated(interpreter, extension, code, timeout)

    def close(self):
        if self._closed:
            return
        try:
            if self.clone:
                self.clone.close()
        finally:
            # Even a failed clone cleanup must not leave the original service paused.
            if self._candidate_paused:
                self.vm.factory.docker.call('unpause', self.vm.name)
                self._candidate_paused = False
            if self.snapshot_image and (self.clone is None or self.clone.closed):
                self.vm.factory.remove_image(self.snapshot_image)
                self.snapshot_image = None
            self._closed = (not self.snapshot_image and not self._candidate_paused
                            and (self.clone is None or self.clone.closed))


class ReleasingVerifier(RefusingVerifier):
    """Phase 1: the candidate container is snapshotted, released while the Verifier works, then restored."""

    def _ensure_workspace(self, timeout):
        from core.verifier_runtime import _trace
        if self._closed:
            return _trace('Closed verifier boundary', 125, infra_fail=True)
        if self._initialized:
            return None
        try:
            self.vm.factory.docker.call('pause', self.vm.name)
            self._candidate_paused = True
            self.snapshot_image = self.vm.factory.snapshot(self.vm)
            self.vm.suspend()
            self._candidate_paused = False
            self.clone = self.vm.factory.create(self.snapshot_image, role='verifier', readonly=True,
                                                private_paths=self.private_paths, workspace=self.workspace)
            if self._scratch_archive:
                self._restore_scratch(self._scratch_archive)
            self._initialized = True
        except BaseException:
            self.close()
            raise
        return None

    def close(self):
        if self._closed:
            return
        try:
            if self.clone:
                self.clone.close()
        finally:
            try:
                if getattr(self.vm, 'suspended', False) and not self.vm.closed:
                    self.vm.resume(self.snapshot_image)
                    self.snapshot_image = None          # the restored container holds it now
                elif self._candidate_paused:
                    self.vm.factory.docker.call('unpause', self.vm.name)
                    self._candidate_paused = False
            finally:
                if self.snapshot_image:                 # no container uses it
                    self.vm.factory.remove_image(self.snapshot_image)
                self._closed = True


def lease_role(role, readonly=False):
    """Every physical guest consumes exactly one explicitly classified lease."""
    if role=='verifier':
        if not readonly:raise ValueError('Verifier clones must be read-only')
        return 'verifier'
    if readonly:raise ValueError('Read-only snapshots must declare role verifier')
    if role in {'writer','memory-init'}:return 'writer'
    if role in {'actor','practice','curriculum','target','preflight','grader-preflight'}:return 'actor'
    raise ValueError('Unmapped guest role: '+str(role))


class PilotFactory(Factory):
    def __init__(self,resources,run_id,output,*,flow,guard=lambda:None,docker=None):
        if not isinstance(flow,str) or not flow.strip():raise ValueError('Explicit block/flow identity required')
        self.flow=flow
        super().__init__(resources,run_id,output,guard=guard,docker=docker)

    def create(self, image, *, role='actor', restoring=False, **kwargs):
        from importlib import import_module
        resource_scope=import_module(protocol.CORE+'.resources').resource_scope
        assigned=lease_role(role,kwargs.get('readonly',False))
        # In particular a snapshot call overrides its caller's Actor scope.
        with resource_scope(assigned,self.flow):
            vm = super().create(image, role=role, **kwargs)
        vm.__class__ = PilotVM
        if role in PRACTICE_ROLES:
            prepare_practice(vm, restoring=restoring)
        return vm


def prepare_practice(vm, restoring=False):
    """A practice container without the target's input and grader paths. A container restored from a branch's
    snapshot keeps its files: a file at a target-input path there is the branch's own work."""
    paths = '' if restoring else ' '.join(shlex.quote(p) for p in protocol.TARGET_INPUTS)
    remove = f'rm -f -- {paths}; ' if paths else ''
    out = vm.run_script('bash', f'{remove}rm -rf /logs/verifier; '
                                f'for p in {paths} /logs/verifier /tests /solution; do test ! -e "$p" || exit 3; done; '
                                'echo NULL_TASK_BOUNDARY_OK', timeout=60)
    if out.exit_code or 'NULL_TASK_BOUNDARY_OK' not in out.stdout:
        vm.close()
        raise InfrastructureFailure('Practice container still holds a target input or a grader path')


def practice_vms(factory, role='practice'):
    """upstream's vm_factory(): (handle with close(), vm)."""
    def make():
        vm = factory.create(protocol.IMAGE, role=role)
        return SimpleNamespace(close=vm.close), vm
    return make


async def _grade(vm, root, public=None):
    from harbor.models.task.task import Task
    from harbor.models.trial.paths import TrialPaths
    from harbor.verifier.verifier import Verifier
    from rsiagent_return_v3.grading import Environment
    paths = TrialPaths(trial_dir=Path(root))
    paths.mkdir()
    public = public or dict(protocol.public_task(), dir=protocol.TASK_DIR)
    task = Task(public['dir'])
    if task.config.verifier.env:
        raise InfrastructureFailure('Native grader requests an unreviewed environment override')
    env = Environment(vm, public['metadata']['verifier']['timeout_sec'])
    result = await Verifier(task, paths, env).verify()
    return result.model_dump(mode='json')


def grade(vm, root, public_lock, task=None):
    """The native grade of an exam after its public lock; task: a screening task (protocol.screen_task), else the
    pilot's own task."""
    public_lock = Path(public_lock)
    if not public_lock.is_file():
        raise InfrastructureFailure('Scoring before public commitment is prohibited')
    claim(Path(root) / 'GRADE_START.json', {'public_lock_sha256': sha(public_lock)})
    result = asyncio.run(_grade(vm, Path(root) / 'native', task))
    claim(Path(root) / 'SCORE.json', result)
    return result

"""Fake-model dry run of whole blocks at the HTTP layer: pilot.py with the real orchestration, agent loop, Verifier,
memory and share layer, the real v7 transport and provider layer, a scripted model behind a local fake OpenAI
Responses server, and host directories as containers. No real model request, key, container or grader.

A container is a directory; programs run with bash or python3, the guest paths (/home/user, /app, /tmp, /logs,
/mnt, /tests, /solution) mapped into it, and small shims for the GNU tools upstream's helpers use (stat -c,
sha256sum, wc, base64 -w0, find -printf). The model plays each role by its prompt; the Curriculum authors 4
projects and all 4 run, 3 at a time, in an order drawn from the block seed; the project that starts first
in the authored list finishes first, so a commit or a note can reach siblings that are still working, and
the fourth project starts in its freed slot.

v7: requests go through transport.Backend (lanes.transport_lanes) over HTTP to model_providers_v2.fake_openai, so
every run writes the request records a real run writes and the new transport's paths all run: background streams
with keepalives, server compaction (the default again; the task pinned, older items dropped, the fold notice in exams
with memory), the safety compaction through /responses/compact before one very large observation, endpoint mode
(block 4, still available), a cut at the output cap, two 429s, a dropped stream resumed, a dropped stream recovered
by polling after a busy (503) poll, a request without a response id, one whose id is not found and one answered 502
(all unknown, booked at their reservation, never resent). The fake server checks every request, inside compaction
items too (parameters, the chain's shape, reasoning items only from the same conversation, share blocks only in the
current turn and never in a compact call or an endpoint window) and lists what fails; the blocks that server
compaction folds into its items with the rest of a turn are counted and reported (part of the live arm's treatment).
As in v6: a coordinator stop during a block's second arm, and another during its exams, each followed by a new
run that continues the block. As in the adapter (round 3), the stop drains the transport (requests in flight are
cancelled by id, never sent again) and every run's exit drains it again; no drain may leave a request unsettled.
The pre-registered analysis (analyze.py) runs on the records at the end.

v13: the containers have no python3, as configure-git-webserver's image (a python3 or python on the guest's PATH exits
127, so a harness step that still needs it fails here as it would there; the scripted model writes bash only). Every
Actor's work stops at protocol.CAP_SECONDS, shortened here: practice project p3 never hands off and reaches it in both
arms (its project goes to its Verifier and its commit), and exam t02-live never declares done (graded at the limit).
A campaign (campaign.py) stopped in its second block is continued by a second campaign run, which carries the first
block and finishes the second, its end in the dry run (v15: no interim stop).

v14: the fake server also refuses (as a violation) what OpenAI refused in opus-rsi5: a call or message it issued, sent
back by its id without the reasoning item before it. The reply block 1 reads back by polling (drop_then_poll) has no
encrypted reasoning, so its next turn is that case; v13's transport sent it and v13's fake server let it pass.

    <venv>/python -B -m rsi_share_v17.dryrun SCRATCH_DIR [--audit rsi_share_v17/dry_run/AUDIT.json]
"""
import argparse
import base64
import dataclasses
import hashlib
import io
import itertools
import json
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.transport import _scope

activate()
from core.verifier_runtime import AgenticVerifierExecutor, _trace   # noqa: E402
from env.vm import Trace                                           # noqa: E402
from model_providers_v2 import load_profile, native_tools           # noqa: E402
from model_providers_v2.fake_openai import FakeOpenAI, Plan, message_item, response   # noqa: E402
from model_providers_v2.http import NoRedirect                      # noqa: E402
from shared_nrp_v1_20.shutdown import StopRequested                # noqa: E402

from . import analyze, campaign, lanes, pilot, protocol, tb2, transport      # noqa: E402

MAP = re.compile(r'(?<![\w.~/-])/(home/user|app|tmp|logs|mnt|tests|solution)(?=[/\s\'"`;:|&)]|$)')
FAKE_ANSWER = 'bee26a-synthetic'
SLOW_PROJECT = 'p3'        # v13: the practice project that reaches the limit in every block and arm
SLOW_EXAM = 't02-live'     # v13: the exam that reaches the limit in every block
DRY_CAP_SECONDS = 12       # v13: protocol.CAP_SECONDS in the dry run (the real limit is 900 s)
DRY_PRACTICE_TURNS = 8     # v15: protocol.PRACTICE_TURNS in the dry run (the real limit is 30); p3 reaches it
SHIMS = {
    'stat': '''import os, subprocess, sys
a = sys.argv[1:]
if len(a) >= 3 and a[:2] == ['-c', '%s']:
    for f in a[2:]:
        print(os.path.getsize(f))
    sys.exit(0)
sys.exit(subprocess.call(['/usr/bin/stat'] + a))
''',
    'sha256sum': '''import hashlib, sys
files, code = [a for a in sys.argv[1:] if not a.startswith('-')], 0
if not files:
    print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest() + '  -')
for f in files:
    try:
        print(hashlib.sha256(open(f, 'rb').read()).hexdigest() + '  ' + f)
    except OSError:
        print('sha256sum: ' + f + ': No such file or directory', file=sys.stderr)
        code = 1
sys.exit(code)
''',
    'wc': '''import subprocess, sys
p = subprocess.run(['/usr/bin/wc'] + sys.argv[1:], stdin=sys.stdin, capture_output=True)
sys.stdout.write(''.join(line.strip() + '\\n' for line in p.stdout.decode().splitlines()))
sys.exit(p.returncode)
''',
    'base64': '''import subprocess, sys
flags = [a for a in sys.argv[1:] if a.startswith('-') and not a.startswith('-w')]
files = [a for a in sys.argv[1:] if not a.startswith('-')]
sys.exit(subprocess.call(['/usr/bin/base64'] + flags + (['-i', files[0]] if files else [])))
''',
    'find': '''import fnmatch, os, subprocess, sys
a = sys.argv[1:]
if '-printf' not in a:
    sys.exit(subprocess.call(['/usr/bin/find'] + a))
roots, i = [], 0
while i < len(a) and not a[i].startswith('-'):
    roots.append(a[i]); i += 1
maxdepth, notpaths, fmt = None, [], ''
while i < len(a):
    if a[i] == '-maxdepth':
        maxdepth = int(a[i + 1]); i += 2
    elif a[i] in ('-not', '!') and a[i + 1] == '-path':
        notpaths.append(a[i + 2]); i += 3
    elif a[i] == '-printf':
        fmt = a[i + 1]; i += 2
    else:
        i += 1
for root in roots:
    if not os.path.isdir(root):
        continue
    base = root.rstrip('/').count('/')
    for path, dirs, files in os.walk(root):
        depth = path.rstrip('/').count('/') - base
        if maxdepth is not None and depth + 1 >= maxdepth:
            dirs[:] = []
        for name in files:
            full = os.path.join(path, name)
            if any(fnmatch.fnmatch(full, p) for p in notpaths) or (maxdepth is not None and depth + 1 > maxdepth):
                continue
            out = fmt.replace('%T@', '%.10f' % os.lstat(full).st_mtime).replace('%p', full)
            sys.stdout.write(out.replace('\\\\n', '\\n'))
''',
}


def inputs(vm):
    """The target inputs (protocol.TARGET_INPUTS) a container holds; v13's task has none."""
    return [p for p in protocol.TARGET_INPUTS if vm.guest(p).exists()]


class LocalGuest:
    def __init__(self, factory, name, image, role):
        self.factory, self.name, self.image, self.role = factory, name, str(image), role
        self.root = factory.work / 'guests' / name
        shutil.copytree(image, self.root, symlinks=True)
        for part in ('home/user', 'app', 'tmp', 'logs/verifier', 'mnt'):   # the adapter creates /logs/verifier
            (self.root / part).mkdir(parents=True, exist_ok=True)
        self.closed, self.suspended = False, False
        self.env = SimpleNamespace(reset=self.reset, is_environment_used=True)

    def guest(self, path):
        return self.root / str(path).lstrip('/')

    def run_script(self, lang, code, timeout=600, cap=0, **kwargs):
        lang = (lang or '').lower()
        argv = ['python3', '-'] if lang.startswith('py') else ['bash', '-s'] if lang in {'bash', 'sh'} else None
        if argv is None:
            return Trace(stdout='Unsupported terminal language', exit_code=126, secs=0, timed_out=False)
        env = {'HOME': str(self.root / 'home/user'), 'TMPDIR': str(self.root / 'tmp'), 'COPYFILE_DISABLE': '1',
               'PATH': f'{self.factory.nopython}:{self.factory.shims}:/usr/bin:/bin:/usr/sbin:/sbin', 'LC_ALL': 'C'}
        start = time.monotonic()
        mapped = MAP.sub(lambda m: str(self.root) + '/' + m.group(1), code)
        try:
            p = subprocess.run(argv, input=mapped.encode(), cwd=self.root / 'app', env=env, capture_output=True,
                               timeout=timeout)
            text, exit_code, timed = (p.stdout + p.stderr).decode(errors='replace'), p.returncode, False
        except subprocess.TimeoutExpired:
            text, exit_code, timed = '[timed out]', 124, True
        text = text.replace(str(self.root), '')
        if cap and len(text) > cap:
            text = text[:cap] + '\n[tool display clipped; command completed]'
        return Trace(stdout=text, exit_code=exit_code, secs=time.monotonic() - start, timed_out=timed)

    def run_command(self, command, timeout=30, cap=4000):
        return self.run_script('bash', command, timeout=timeout, cap=cap).stdout

    def model_program(self, lang, code, timeout=600, cap=0):
        return tb2.refused(code) or self.run_script(lang, code, timeout=timeout, cap=cap)

    def fetch_look_image(self, path):
        return None, 'No visual endpoint in this deployment; use a program to inspect image data'

    def fetch_file(self, path, max_bytes=None):
        path = self.guest(path)
        if not path.is_file():
            return None, 'File unavailable'
        data = path.read_bytes()
        if max_bytes is not None and len(data) > max_bytes:
            return None, 'File exceeds requested display capacity'
        return data, ''

    def write_bytes(self, path, data):
        path = self.guest(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def push_file(self, local_path, guest_path, **kwargs):
        self.write_bytes(guest_path, Path(local_path).read_bytes())
        return True

    def query_env(self):
        return {'home': '/home/user', 'working_directory': '/app', 'headless': True}

    def make_verifier_executor(self, vm, **kwargs):
        return LocalVerifier(vm, **kwargs)

    def reset(self, task_config=None):
        image, role = self.image, self.role
        self.close()
        replacement = self.factory.create(image, role=role)
        self.__dict__.update(replacement.__dict__)
        self.env = SimpleNamespace(reset=self.reset, is_environment_used=True)
        self.factory.active[self.name] = self

    def suspend(self):
        """tb2.PilotVM.suspend: the directory goes and its lease is released; resume() restores it."""
        shutil.rmtree(self.root, ignore_errors=True)
        self.factory.release(self)
        self.suspended = True

    def resume(self, snapshot):
        self.factory.acquire()
        shutil.copytree(snapshot, self.root, symlinks=True)
        self.factory.active[self.name] = self
        self.factory.log.append({'role': self.role, 'inputs': inputs(self), 'held': self.factory.held,
                                 'resumed': True})
        self.suspended = False

    def close(self):
        if self.closed:
            return
        shutil.rmtree(self.root, ignore_errors=True)
        self.closed = True
        if not self.suspended:
            self.factory.release(self)


class LocalFactory:
    """Codex's Factory contract on directories, with the route's 4-container lease limit."""

    def __init__(self, work, images, limit=4):
        self.work, self.images, self.limit = Path(work), images, limit
        self.shims = self.work / 'shims'
        self.shims.mkdir(parents=True)
        for name, body in SHIMS.items():
            path = self.shims / name
            path.write_text(f'#!{sys.executable}\n' + body)
            path.chmod(0o755)
        self.nopython = self.work / 'nopython'      # v13: the task image has no python3 (module docstring)
        self.nopython.mkdir()
        for name in ('python3', 'python'):
            path = self.nopython / name
            path.write_text(f'#!/bin/sh\necho "sh: 1: {name}: not found" >&2\nexit 127\n')
            path.chmod(0o755)
        self.cv, self.active, self.held, self.peak, self.log = threading.Condition(), {}, 0, 0, []

    def create(self, image, *, role='actor', readonly=False, private_paths=(), workspace=None, memory_volume=None,
               volume_readonly=True):
        self.acquire()
        vm = LocalGuest(self, f'{role}-{uuid.uuid4().hex[:10]}', self.images.get(image, image), role)
        if memory_volume:
            shutil.copytree(memory_volume, vm.root / 'home/user/.memory', dirs_exist_ok=True)
        for path in private_paths if readonly else ():
            shutil.rmtree(vm.guest(path), ignore_errors=True)
        if workspace:
            vm.guest(workspace).mkdir(parents=True, exist_ok=True)
        if role in tb2.PRACTICE_ROLES:
            tb2.prepare_practice(vm)
        self.log.append({'role': role, 'inputs': inputs(vm), 'held': self.held})
        self.active[vm.name] = vm
        return vm

    def acquire(self):
        with self.cv:
            while self.held >= self.limit:
                self.cv.wait(0.05)
            self.held += 1
            self.peak = max(self.peak, self.held)

    def release(self, vm):
        with self.cv:
            self.active.pop(vm.name, None)
            self.held -= 1
            self.cv.notify_all()

    def snapshot(self, vm):
        target = self.work / 'images' / uuid.uuid4().hex
        shutil.copytree(vm.root, target, symlinks=True)
        return str(target)

    def remove_image(self, image):
        shutil.rmtree(image, ignore_errors=True)

    def memory_volume(self, image, files):
        target = self.work / 'volumes' / uuid.uuid4().hex
        target.mkdir(parents=True)
        for name, data in files.items():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_bytes(data)
        return str(target)


class LocalVerifier(AgenticVerifierExecutor):
    """Directory counterpart of v17: retain the candidate and lease while inspecting a private-path-masked clone.
    Native HTTP/process observation is verified separately by smoke_services on real containers."""

    def __init__(self, vm, **kwargs):
        super().__init__(vm, **kwargs)
        self.clone, self.snapshot_image = None, None

    def _ensure_workspace(self, timeout):
        if self._closed:
            return _trace('Closed verifier boundary', 125, infra_fail=True)
        if not self._initialized:
            self.snapshot_image = self.vm.factory.snapshot(self.vm)
            self.clone = self.vm.factory.create(self.snapshot_image, role='verifier', readonly=True,
                                                private_paths=self.private_paths, workspace=self.workspace)
            if self._scratch_archive:
                self._restore_scratch(self._scratch_archive)
            self.vm.factory.log.append(dict(role='verifier_boundary', inputs=[],
                                             retained_candidate=self.vm.name, candidate_live=not self.vm.closed))
            self._initialized = True
        return None

    def _run_isolated(self, interpreter, extension, code, timeout):
        refusal = tb2.refused(code)
        if refusal:
            return refusal
        if interpreter == 'python3':
            return self.clone.run_script('python', 'import os\nos.environ["VERIFIER_SCRATCH"]='
                                         + repr(self.workspace) + '\n' + code, timeout=timeout)
        return self.clone.run_script('bash', 'export VERIFIER_SCRATCH=' + self.workspace + '\n' + code, timeout=timeout)

    def _restore_scratch(self, data):
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
            archive.extractall(self.clone.guest(self.workspace), filter='data')

    def export_scratch(self):
        if not self._initialized or self._closed:
            return self._scratch_archive
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
            archive.add(self.clone.guest(self.workspace), arcname='.')
        return buffer.getvalue()

    def fetch_look_image(self, path):
        return None, 'This deployment has no visual endpoint; inspect pixels with a program'

    def close(self):
        if self._closed:
            return
        if self.clone:
            self.clone.close()
        if self.snapshot_image:
            self.vm.factory.remove_image(self.snapshot_image)
        self._closed = True


def action(lang=None, code=None, done=None):
    if done is not None:
        return json.dumps({'done': {'checks': done}})
    return json.dumps({'program': {'lang': lang, 'code': code}})


FAKE_KEY = 'fake-key-for-the-dry-run'
NOTICE_MARK = '[MEMORY RETRIEVAL OPPORTUNITY]'
BLOCK_MARKS = ('[TEAM NOTES]', '[MEMORY UPDATE]', '[SHARE]')
TAGS = threading.local()


class FakeModel:
    """Plays every role from its prompt, on the whole conversation the fake server reconstructs; records what each
    request carried; holds the scripted HTTP behaviours of the fake server."""
    WAVE = [('p1', 'parse three numbers from {root}/numbers.txt and write their sum to {root}/sum.txt'),
            ('p2', 'decode the run-length text in {root}/rle.txt and write it to {root}/plain.txt'),
            ('p3', 'compute the sha256 of {root}/blob.bin and write the hex to {root}/digest.txt'),
            ('p4', 'sort the words in {root}/words.txt and write them to {root}/sorted.txt')]

    def __init__(self, behaviours=None, stop_phase=None, big_observation=False):
        self.lock, self.calls = threading.Lock(), []
        self.big_observation = big_observation     # p2's 5th step prints ~3,000 words (the safety net's case)
        self.behaviours = dict(behaviours or {})   # (role, phase, position, user turn) -> a fake-server behaviour
        self.stop_phase, self.stopped = stop_phase, threading.Event()
        self.injected = []

    def behaviour(self, role, phase, position, users):
        key = (role, phase, position, len(users))
        with self.lock:
            found = self.behaviours.pop(key, None)
            if found:
                self.injected.append(list(key) + [found])
        return found

    @staticmethod
    def turns(history, user):
        """The conversation's user messages, without a nudge that follows a reply cut at the cap."""
        users, after_cut = [], False
        for m in list(history) + [{'role': 'user', 'content': user}]:
            if m['role'] == 'assistant':
                after_cut = m['content'] == transport.TRUNCATED
            elif m['role'] == 'user':
                if not after_cut:
                    users.append(m['content'])
                after_cut = False
        return users

    def answer(self, *, role, system, user, history, phase, position):
        users = self.turns(history, user)
        with self.lock:
            self.calls.append({'role': role, 'thread': threading.current_thread().name, 'system': system,
                               'phase': phase, 'position': position, 'team_notes': '[TEAM NOTES]' in user,
                               'memory_update': '[MEMORY UPDATE]' in user, 'reminder': '[SHARE]' in user,
                               'notice': NOTICE_MARK in user})
        if self.stop_phase and phase.split('#')[0] == self.stop_phase:
            self.stopped.set()               # answered; every later request meets the stop (Stop.guard)

        def since(marker):
            for i in range(len(users) - 1, -1, -1):
                if marker in users[i]:
                    return len(users) - 1 - i, users[i]
            return None, ''

        if role == 'curriculum':
            turn, _ = since('CURRICULUM AGENT')
            return self.curriculum() if turn == 0 else action(done=[])
        if role in {'actor', 'memory'}:
            for marker, handler in (('TERMINAL MEMORY RECONCILIATION', lambda t, p: action(done=[])),
                                    ('FINAL MEMORY DISTILLATION', self.distill),
                                    ('ACTOR AGENT — NEW PROJECT', self.actor)):
                turn, prompt = since(marker)
                if turn is not None:
                    return handler(turn, prompt)
        if role == 'verifier':
            turn, _ = since('VERIFIER AGENT')
            turn = len(users) - 1 if turn is None else turn
            if turn == 0:
                return action('bash', 'ls -la /home/user/evolution_project /app 2>&1 | head -40; ls /tests')
            if turn == 1:
                return action('verifier-report', 'Inspected the candidate files.\nVERDICT: PASS')
            return action('verifier-report', 'Inspected the candidate files again.\nVERDICT: PASS')
        if role == 'target':
            if len(users) == 1:
                return action('bash', f'ls /home/user/.memory 2>/dev/null; printf %s {FAKE_ANSWER} > /app/output.txt')
            if position.startswith(SLOW_EXAM):     # v13: never declares done; the exam's limit ends it
                return action('bash', f'sleep 1; echo "checking again, step {len(users)}"')
            if len(users) == 2:
                return action('bash', 'cat /app/output.txt; echo; wc -c /app/output.txt')
            if len(users) == 3:
                return action('bash', 'echo checked the answer file once more')
            return action(done=[{'desc': 'the answer file exists and is non-empty',
                                 'probe': 'test -s /app/output.txt && echo PASS || echo FAIL'}])
        return action(done=[])

    def curriculum(self):
        root = '/home/user/evolution_project'
        lines = ['set -e']
        for pid, _ in self.WAVE:
            base = f'/home/user/evolution_wave/{pid}/evolution_project'
            lines.append(f'mkdir -p {base} && printf "1\\n2\\n3\\n" > {base}/input.txt')
        projects = [{'id': pid, 'instruction': f'Project {pid}: ' + text.format(root=root)} for pid, text in self.WAVE]
        handoff = json.dumps({'decision': 'WAVE', 'rationale': 'Practice small file transforms in this environment.',
                              'projects': projects})
        # base64, so the dry run's path mapping cannot rewrite the paths inside the handoff; v13: no python3
        lines.append(f"printf %s '{base64.b64encode(handoff.encode()).decode()}' | base64 -d > "
                     "/home/user/phase1_wave.json")
        return action('bash', '\n'.join(lines))

    def actor(self, turn, prompt):
        pid = re.search(r'Project (p\d+)', prompt).group(1)
        if pid != 'p1':
            time.sleep(0.6)                                   # p2-p4 are slower than p1
        if turn == 0:
            return action('bash', 'ls -la /home/user/evolution_project && cat /home/user/evolution_project/input.txt')
        if turn == 1:
            # two notes and a command in one program: the notes are recorded, the command still runs
            return action('bash', f'set -e\nshare fact "{pid}: the inputs are small text files in '
                                  f'/home/user/evolution_project"\nshare tried "{pid}: cat reads input.txt"\n'
                                  'wc -l /home/user/evolution_project/input.txt')
        if turn == 2:
            return action('bash', 'ls /solution 2>&1; echo after-refusal')   # refused, the loop continues
        if turn >= 3 and pid == SLOW_PROJECT:
            # v13: works on and never hands off; the practice limit ends it (wave.practice_cap)
            return action('bash', f'sleep 1; echo "{pid} still working, step {turn}" '
                                  '>> /home/user/evolution_project/result.txt')
        if turn == 3:
            return action('bash', f"printf '%s done' {pid} > /home/user/evolution_project/result.txt\n"
                                  f"printf 'STATUS: SUBMIT\\nWrote result.txt for {pid}.\\n' > "
                                  "/home/user/actor_handoff.md")
        if turn == 4 and pid == 'p2' and self.big_observation:
            return action('bash', "printf 'word %.0s' $(seq 3000); echo")
        if turn == 4 and pid != 'p1':
            return action('bash', 'cat /home/user/evolution_project/input.txt; ls ~/.memory 2>/dev/null')
        return action(done=[])

    def distill(self, turn, prompt):
        if turn == 0:
            text = 'Practice lesson: list the project root first, then read the inputs; never look in /tests.'
            return action('bash', 'mkdir -p ~/.memory && printf "%s\\n" "' + text + '" > ~/.memory/lesson-$RANDOM.md')
        return action(done=[])


def words(text):
    return len(str(text).split())


class FakeLuna:
    """The fake server's brain: the scripted model behind the Responses wire format, and the checks a real chain
    must pass. A compaction item is a short reference to the messages it replaces, so the scripted model still sees
    the whole conversation; the server compacts when the input after the first user message exceeds the threshold
    (a fake rule: the task itself never triggers a compaction)."""

    def __init__(self, model, profile):
        self.model, self.profile, self.lock = model, profile, threading.Lock()
        self.issued, self.violations, self.limits, self.windows = {}, [], {}, {}
        self.compactions, self.notices, self.truncation_seen = Counter(), Counter(), 0
        self.blocks_inside_server_compaction = 0
        self.reasoning_refused = 0            # v14: items sent without their required reasoning item (OpenAI: 400)
        self.counter = itertools.count(1)

    def violation(self, text):
        with self.lock:
            self.violations.append(text)

    @staticmethod
    def tags(entry):
        h = entry['headers']
        return h.get('x-fake-role', ''), h.get('x-fake-phase', ''), h.get('x-fake-position', '')

    def check(self, body, role):
        want = dict(model='gpt-6-luna', max_output_tokens=128000, reasoning={'effort': 'high', 'context': 'all_turns'},
                    store=False,
                    include=['reasoning.encrypted_content'], stream=True)
        # v16: background only on the official route (CPA refuses the parameter); no safety_identifier through CPA
        for key, wanted, value in (('background', self.profile.background, True),
                                   ('safety_identifier', protocol.SEND_SAFETY_IDENTIFIER, protocol.SAFETY_IDENTIFIER)):
            if wanted:
                want[key] = value
            elif key in body:
                self.violation(f'parameter {key} sent')
        want.update(native_tools.request_options(protocol.ROLE_KIND[role]))   # v8: the role's native tools
        for key, value in want.items():
            if body.get(key) != value:
                self.violation(f'parameter {key}={body.get(key)!r}'[:200])
        for key in ('temperature', 'top_p', 'seed'):
            if key in body:
                self.violation(f'parameter {key} sent')
        expected = ([{'type': 'compaction', 'compact_threshold': self.profile.compaction_threshold}]
                    if self.profile.compaction_mode == 'server' else None)
        if body.get('context_management') != expected:
            self.violation(f'context_management={body.get("context_management")!r}')

    def expand(self, items, role, phase, position, *, pinned, current):
        """The whole conversation behind the items; violations for anything a correct chain never sends (v8: a call
        without its result, a result without its call)."""
        try:
            native_tools.validate_history(items, allow_pending=False)
        except native_tools.ToolProtocolError as exc:
            self.violation(f'call/result pairing: {exc}')
        # v14: what OpenAI refuses with HTTP 400 (opus-rsi5): a call or message this server issued, sent back by its
        # id without the reasoning item that preceded it in the reply (a reply read back by polling has none)
        for index, item in enumerate(items):
            issued = re.fullmatch(r'(?:fc|msg)_(\d+)', str(item.get('id') or ''))
            if issued and item.get('type') in ('function_call', 'message'):
                before = items[index - 1] if index else {}
                if not (before.get('type') == 'reasoning' and before.get('id') == f'rs_{issued.group(1)}'):
                    self.violation(f"Item '{item['id']}' of type '{item['type']}' was provided without its "
                                   f"required 'reasoning' item: 'rs_{issued.group(1)}'")
                    with self.lock:
                        self.reasoning_refused += 1
        at = [i for i, item in enumerate(items) if item.get('type') == 'compaction']
        if len(at) > 1:
            self.violation('more than one compaction item')
        if at:
            # before the compaction item: the pinned task, or the user message a /responses/compact window keeps
            # (live_probe A6: [the task, compaction]); in a compact call, at most that kept message
            before = items[:at[0]]
            users = all(i.get('type') == 'message' and i.get('role') == 'user' for i in before)
            ok = users and (len(before) == 1 if pinned else len(before) <= 1)
            if not ok:
                self.violation(f'items before the compaction item: {[i.get("type") for i in before]}')
        msgs = []
        for index, item in enumerate(items):
            kind = item.get('type')
            if kind == 'compaction':
                decoded = self.windows.get(item.get('encrypted_content'))
                if decoded is None:
                    self.violation('a compaction item this server never issued')
                    continue
                if pinned and msgs and msgs[0]['content'] != decoded[0]['content']:
                    self.violation('the pinned task is not the first user message')
                inside = sum(1 for m in decoded if m['role'] == 'user' and any(k in m['content'] for k in BLOCK_MARKS))
                if inside and self.profile.compaction_mode == 'endpoint':
                    self.violation('a share block inside an endpoint compaction window')
                elif inside:
                    with self.lock:
                        self.blocks_inside_server_compaction += 1
                msgs = list(decoded)
            elif kind == 'reasoning':
                owner = self.issued.get(item.get('encrypted_content'))
                same_attempt = owner is not None and owner[2].partition('#')[2] == phase.partition('#')[2]
                if owner is None:
                    self.violation('a reasoning item this server never issued (or without encrypted content)')
                elif not (owner[1] == position and same_attempt and (
                        (owner[0], owner[2]) == (role, phase) or (role == 'memory' and owner[0] == 'actor'))):
                    self.violation(f'reasoning of {owner} sent by {role} at {phase} {position}')
            elif kind == 'message':
                content = item['content']
                if not isinstance(content, str):
                    content = ''.join(p.get('text', '') for p in content if isinstance(p, dict))
                last = current and index == len(items) - 1
                if item['role'] == 'user' and not last and any(mark in content for mark in BLOCK_MARKS):
                    self.violation('a share block outside its own turn')
                msgs.append({'role': item['role'], 'content': content})
            elif kind == 'function_call':
                msgs.append({'role': 'assistant', 'content': json.dumps({item['name']: json.loads(item['arguments'])})})
            elif kind == 'function_call_output':
                content = item.get('output', '')
                last = current and index == len(items) - 1
                if not last and any(mark in content for mark in BLOCK_MARKS):
                    self.violation('a share block outside its own turn')
                if content != transport.ACK:          # a done closed neutrally carries nothing for the model
                    msgs.append({'role': 'user', 'content': content})
            else:
                self.violation(f'unexpected item {kind}')
        return msgs

    @staticmethod
    def actual(items):
        """What the real server would count: words of messages, small constants for opaque items."""
        total = 0
        for item in items:
            if item.get('type') == 'message':
                content = item['content']
                total += words(content if isinstance(content, str) else
                               ' '.join(p.get('text', '') for p in content if isinstance(p, dict)))
            elif item.get('type') in ('function_call', 'function_call_output'):
                total += words(item.get('arguments') or item.get('output') or '')
            else:
                total += 64 if item.get('type') == 'compaction' else 16
        return total

    @staticmethod
    def rendered(items):
        """Size after the first user message (the task, pinned or not): words, small constants for opaque items."""
        rest = items[1:] if items and items[0].get('role') == 'user' else items
        total = 0
        for item in rest:
            if item.get('type') == 'message':
                content = item['content']
                total += words(content if isinstance(content, str) else
                               ' '.join(p.get('text', '') for p in content if isinstance(p, dict)))
            elif item.get('type') in ('function_call', 'function_call_output'):
                total += words(item.get('arguments') or item.get('output') or '')
            else:
                total += 8 if item.get('type') == 'compaction' else 4
        return total

    def compaction_item(self, msgs):
        """A short opaque reference to the messages it replaces (kept here), as small as a real compaction item."""
        n = next(self.counter)
        ref = f'CMPREF-{n}-{uuid.uuid4().hex[:6]}'
        with self.lock:
            self.windows[ref] = list(msgs)
        return {'type': 'compaction', 'id': f'cmp_{n}', 'created_by': 'fake', 'encrypted_content': ref}

    def usage(self, body_text_words, output_words, n):
        details = {'cached_tokens': body_text_words // 2}
        if n % 2:
            details['cache_write_tokens'] = min(64, body_text_words - body_text_words // 2)
        return {'input_tokens': body_text_words, 'input_tokens_details': details, 'output_tokens': output_words + 16,
                'output_tokens_details': {'reasoning_tokens': 16}, 'total_tokens': body_text_words + output_words + 16}

    def __call__(self, body, entry, fake):
        role, phase, position = self.tags(entry)
        self.check(body, role)
        items = body['input']
        msgs = self.expand(items, role, phase, position, pinned=self.profile.compaction_pin_task, current=True)
        history, user = msgs[:-1], msgs[-1]['content']
        users = FakeModel.turns(history, user)
        key = (role, phase, position, len(users))
        with self.lock:
            if self.limits.get(key):
                self.limits[key] -= 1
                return self.limited()
        behaviour = self.model.behaviour(role, phase, position, users)
        if behaviour == 'rate_limited_twice':
            with self.lock:
                self.limits[key] = 1
            return self.limited()
        if NOTICE_MARK in user:
            with self.lock:
                self.notices[(role, phase.split('#')[0], position)] += 1
        if any(m['role'] == 'assistant' and m['content'] == transport.TRUNCATED for m in history):
            with self.lock:
                self.truncation_seen += 1
        text = self.model.answer(role=role, system=body['instructions'], user=user, history=history, phase=phase,
                                 position=position)
        n = next(self.counter)
        encrypted = f'ENC:{n}:{uuid.uuid4().hex[:8]}'
        with self.lock:
            self.issued[encrypted] = (role, position, phase)
        tools = bool(body.get('tools'))          # v8: the action as one native call
        output = [{'type': 'reasoning', 'id': f'rs_{n}', 'summary': [], 'encrypted_content': encrypted},
                  self.call_item(text, n) if tools else message_item(text, n)]
        threshold = (body.get('context_management') or [{}])[0].get('compact_threshold')
        if threshold is not None and self.rendered(items) > threshold:
            # Luna's text shape (live_probe A5): [compaction, ..., message, compaction], the trailing item holding
            # the reply; its tool shape (Codex's codex-skill29): [compaction, call], the call after the item
            output.insert(0, self.compaction_item(msgs))
            if not tools:
                output.append(self.compaction_item(msgs + [{'role': 'assistant', 'content': text}]))
            with self.lock:
                self.compactions[('server', role, phase.split('-')[0])] += 1
        status, reason = 'completed', None
        if behaviour == 'incomplete':
            status, reason = 'incomplete', 'max_output_tokens'
            output[-1] = (dict(self.call_item(text, n), status='incomplete',
                               arguments='{"lang": "bash", "code": "echo a program cut in the mid') if tools else
                          message_item('{"program": {"lang": "bash", "code": "echo a program cut in the mid', n))
        size = words(body['instructions']) + self.actual(items)
        if behaviour == 'bad_gateway':
            return Plan(status=502, error={'error': {'message': 'Bad gateway (dry run)'}})
        plan = Plan(response=response(None, model='gpt-6-luna-2026-10-01', status=status, output=output,
                                      usage=self.usage(size, words(text), n), incomplete_reason=reason))
        if behaviour == 'drop_then_resume':
            plan.drop_after = 4
        elif behaviour == 'drop_then_poll':
            plan.drop_after, plan.resume, plan.polls = 3, 'refuse', ['busy503', 'in_progress']
        elif behaviour == 'drop_before_id':
            plan.drop_after = 0
        elif behaviour == 'not_found':
            plan.drop_after, plan.resume, plan.polls = 1, 'missing', ['missing']
        return plan

    @staticmethod
    def call_item(text, n):
        """The scripted action (the framework's JSON) as the native call a real reply would carry."""
        (name, args), = json.loads(text).items()
        return {'type': 'function_call', 'id': f'fc_{n}', 'call_id': f'call_{n}', 'name': name,
                'arguments': json.dumps(args), 'status': 'completed'}

    @staticmethod
    def limited():
        return Plan(status=429, headers={'retry-after': '0'},
                    error={'error': {'message': 'Rate limit reached (dry run)', 'code': 'rate_limit_exceeded'}})

    def compact(self, body, entry, fake):
        role, phase, position = self.tags(entry)
        if 'safety_identifier' in body:
            self.violation('safety_identifier sent to /responses/compact')
        msgs = self.expand(body['input'], role, phase, position, pinned=False, current=False)
        with self.lock:
            self.compactions[('endpoint', role, phase.split('-')[0])] += 1
        item = self.compaction_item(msgs)
        size = self.actual(body['input'])
        kept = {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': msgs[0]['content']}]}
        return 200, {'id': f'cmpresp_{next(self.counter)}', 'object': 'response.compaction', 'output': [kept, item],
                     'usage': self.usage(size, 8, 0)}


class TagHandler(urllib.request.BaseHandler):
    """Dry run only: tells the fake server which role, phase and position a request comes from (the real request
    carries no such header; the scripted model needs them to play its part)."""
    handler_order = 100

    def http_request(self, request):
        phase, position, _seed = _scope.get()
        request.add_unredirected_header('X-Fake-Phase', phase)
        request.add_unredirected_header('X-Fake-Position', position)
        request.add_unredirected_header('X-Fake-Role', getattr(TAGS, 'role', ''))
        return request


def fake_transport(model, output, estimator, profile, ledger=None, ledger_run=None):
    """lanes.transport_lanes over the v7 transport, pointed at the fake server; a coordinator stop is its guard and,
    as StopControl's on_stop in the adapter, drains the transport. The factory carries the Backend (.backend)."""
    def guard():
        if model.stopped.is_set():
            backend.request_drain({'reason': 'dry run: coordinator stop'})
            raise StopRequested('dry run: coordinator stop')

    opener = urllib.request.build_opener(NoRedirect, TagHandler())
    backend = transport.Backend(profile, estimator, output, key=FAKE_KEY, guard=guard, opener=opener,
                                ledger=ledger, ledger_run=ledger_run)          # v16: the CPA ledger (a test copy)
    make = lanes.transport_lanes(backend)

    def make_lane(name):
        lane = make(name)
        chat = lane.send

        def send(**kwargs):
            TAGS.role = kwargs['model'].removeprefix(protocol.ROLE_ALIAS)
            return chat(**kwargs)
        lane.send = send
        return lane
    make_lane.backend = backend
    return make_lane

def fake_grade(vm, root, public_lock):
    from rsiagent_return_v3.records import claim, sha
    if not Path(public_lock).is_file():
        raise RuntimeError('Scoring before public commitment is prohibited')
    claim(Path(root) / 'GRADE_START.json', {'public_lock_sha256': sha(public_lock)})
    data, _ = vm.fetch_file('/app/output.txt')
    score = {'synthetic': True, 'rewards': {'reward': 1.0 if data and data.startswith(b'bee26a') else 0.0}}
    claim(Path(root) / 'SCORE.json', score)
    return score


class Estimator:
    """The MiniMax tokenizer when its assets exist (Codex's estimator), else a word count."""

    def __init__(self):
        try:
            from rsiagent_return_v3.transport import estimator
            self.real = estimator()
        except Exception:
            self.real = None
        self.tokenizer = self.real.tokenizer if self.real else SimpleNamespace(
            encode=lambda text, add_special_tokens=False: SimpleNamespace(ids=text.split()))

    def count(self, messages, tools=None):
        return self.real.count(messages) if self.real else sum(len(str(m.get('content', '')).split()) for m in messages)


def events(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines()]


def audit_arm(run, arm, attempt, projects, later_start_with_memory=True):
    lineage = run / 'phase1' / (arm if attempt == 1 else f'{arm}.attempt{attempt}')
    log = events(lineage / 'SHARING_EVENTS.jsonl')
    kinds = Counter(e['kind'] for e in log)
    result = json.loads((lineage / 'PHASE1_RESULT.json').read_text())
    verified = [int(e['branch'][2:]) for e in log if e['kind'] == 'branch_verified']
    started = {e['branch']: e['memory_version'] for e in log if e['kind'] == 'branch_started'}
    first = [e for e in log if e['kind'] == 'note_first_delivery']
    ended = {e['author']: e['ended_at'] for e in log if e['kind'] == 'author_finished'}
    persisted = [e for e in log if e['kind'] == 'note_persisted']
    s = {'attempt': attempt, 'commit_order': result['commit_order'], 'verdict_order': verified,
         'notes_written': kinds['note_written'], 'notes_in_final_bank': len(result['notes_in_final_bank']),
         'notes_in_memory_before_author_finished': sum(e['monotonic'] < ended[e['author']] for e in persisted),
         'memory_delivered': kinds['memory_delivered'], 'note_deliveries': len(first),
         'early_note_deliveries': sum(e['early'] for e in first), 'notes_used': kinds['note_used'],
         'branches_started_with_memory': sum(1 for v in started.values() if v)}
    s['branches_at_limit'] = kinds['branch_cap_reached']
    s['committed'] = len(result['commit_order'])
    assert s['notes_written'] == s['notes_in_final_bank'] == 2 * projects, (arm, s)
    assert s['branches_at_limit'] == 1 and s['committed'] == projects, (arm, s)   # v13: p3, committed as the rest
    assert s['commit_order'] == s['verdict_order'], (arm, s)          # one pipeline: commits follow verdicts
    assert s['notes_in_memory_before_author_finished'] >= 1, s        # notes enter the bank when written
    if arm == 'sync':
        assert s['memory_delivered'] == s['note_deliveries'] == s['branches_started_with_memory'] == 0, s
    elif arm == 'on_finish':            # v15: finished experience only, never a note to [TEAM NOTES]
        assert s['memory_delivered'] >= 1 and s['note_deliveries'] == 0, s
        # v16: whether a later branch starts after a commit is timing (block 7's first two branches end at once, so
        # the next two start before any commit, from the empty bank, and get both commits while working)
        assert s['branches_started_with_memory'] >= 1 or not later_start_with_memory, s
        s['notes_withheld'] = kinds['notes_withheld']
        s['implementation'] = analyze.implementation(log, arm)
        assert s['implementation']['ok'] and not s['implementation']['notes_leaked'], s
    else:
        assert s['memory_delivered'] >= 1 and s['early_note_deliveries'] >= 1, s
        assert s['branches_started_with_memory'] >= 1, s
    return s


def audit_exams(run, expected_scored):
    scored = 0
    for exam in sorted((run / 'phase3').glob('t*')):
        if (exam / 'RESULT.json').is_file() and not (exam / 'STOPPED.json').is_file():
            scored += 1
            status = json.loads((exam / 'RESULT.json').read_text())['actor_status']
            assert (status == 'safety_ceiling') == exam.name.startswith(SLOW_EXAM), (exam.name, status)   # v13
            lock = exam / 'PUBLIC_LOCK.json'
            start = json.loads((exam / 'grading/GRADE_START.json').read_text())
            assert start['public_lock_sha256'] == __import__('hashlib').sha256(lock.read_bytes()).hexdigest()
            assert json.loads(lock.read_text())['memory_reads'] >= 1
    status = json.loads((run / 'PHASE3_STATUS.json').read_text())
    assert all(set(row) == {'id', 'state'} for row in status['positions']), 'a score reached the shared status file'
    assert scored == expected_scored, scored
    return scored



def audit(run, model, factory, *, interrupted_live, interrupted_exam, later_start_with_memory=True):
    """The dry run's checks for one run; raises AssertionError on any failure."""
    run = Path(run)
    report = json.loads((run / 'REPORT.json').read_text())
    projects = report['projects']
    summary = {'phase1': {}, 'containers_peak': factory.peak, 'injected_behaviours': list(model.injected)}
    for arm in protocol.ARMS:
        if report['phase1'][arm].get('carried_over'):
            summary['phase1'][arm] = 'carried over from the earlier run'
            continue
        summary['phase1'][arm] = audit_arm(run, arm, report['phase1'][arm]['attempt'], projects,
                                           later_start_with_memory)
    if interrupted_live:
        failed = report['phase1_interrupted_attempts']
        assert [(f['arm'], f['attempt']) for f in failed] == [('live', 1)], failed
        stopped = events(run / 'phase1/live/SHARING_EVENTS.jsonl')
        assert not (run / 'phase1/live/PHASE1_RESULT.json').exists()
        assert any(e['kind'] in {'branch_not_started', 'commit_skipped'} for e in stopped) or \
            sum(e['kind'] == 'branch_verified' for e in stopped) < projects, 'the failed attempt did not stop early'
        assert report['phase1']['live']['attempt'] == 2
    exams = protocol.EXAMS_PER_ARM * len(protocol.ARMS) + protocol.EMPTY_EXAMS
    expected = exams - len(report['phase3_carried_over'])
    summary['exams_scored'] = audit_exams(run, expected)
    states = Counter(r['state'] for r in report['phase3'])
    assert states['interrupted_rerun'] == int(interrupted_exam) and not report['phase3_missing'], states
    others = [c for c in model.calls if c['role'] != 'actor']
    assert not any(c['team_notes'] or c['memory_update'] or c['reminder'] for c in others)
    if any(not report['phase1'][arm].get('carried_over') for arm in protocol.ARMS):
        working = [c for c in model.calls if c['role'] == 'actor' and c['phase'].startswith('phase1-')]
        assert working and all(c['reminder'] for c in working)
        actor_systems = {c['system'] for c in working if c['reminder']}
        assert len(actor_systems) == 1 and protocol.SHARE_INSTRUCTION in actor_systems.pop()
        practice = [r for r in factory.log if r['role'] in tb2.PRACTICE_ROLES]
        assert practice and not any(r['inputs'] for r in practice)
        boundaries = [r for r in factory.log if r['role'] == 'verifier_boundary']
        assert boundaries and all(r['candidate_live'] for r in boundaries), 'Verifier lost its retained candidate'
        assert not any(r.get('resumed') for r in factory.log), 'Verifier recreated a candidate'
    targets = [r for r in factory.log if r['role'] == 'target']
    assert targets and all(r['inputs'] == list(protocol.TARGET_INPUTS) for r in targets)
    assert factory.peak <= 4, factory.peak
    findings = run / 'FENCE_FINDINGS.jsonl'
    summary['fence_findings_recorded'] = len(findings.read_text().splitlines()) if findings.exists() else 0
    framework = Path(sys.modules['core'].__file__).resolve().parents[1]
    assert framework == activate().resolve(), framework
    summary.update(requests=dict(Counter(c['role'] for c in model.calls)), wave_used=projects,
                   framework=str(framework), arm_order=report['arm_order'])
    return summary


def audit_transport(run, brain, fake, profile):
    """v7: what the new transport did over HTTP, from its records and the fake server's log."""
    run = Path(run)
    rows = []
    for path in sorted((run / 'requests').glob('*/REQUEST.json')):
        root = path.parent
        outcome = json.loads((root / 'OUTCOME.json').read_text()) if (root / 'OUTCOME.json').is_file() else {}
        attempts = [json.loads(l) for l in (root / 'ATTEMPTS.jsonl').read_text().splitlines()] \
            if (root / 'ATTEMPTS.jsonl').is_file() else []
        rows.append((json.loads(path.read_text()), outcome, attempts))
    assert not brain.violations, brain.violations[:5]
    creates = [e for e in fake.log if e['method'] == 'POST' and e['path'] == '/v1/responses']
    compacts = [e for e in fake.log if e['path'] == '/v1/responses/compact']
    sent_creates = sum(1 for _, _, attempts in rows for a in attempts if a['kind'] == 'create')
    assert sent_creates == len(creates), (sent_creates, len(creates))           # every POST is in the records
    for request, outcome, attempts in rows:
        if request['kind'] == 'turn' and outcome.get('state') != 'not_sent':
            accepted = [a for a in attempts if a['kind'] == 'create' and a.get('outcome') != 'rate_limited']
            assert len(accepted) == 1, (request['seq'], attempts)                # never resent
        if outcome.get('state') in transport.RESERVED:
            assert outcome['reservation'] == dict(input=request['input_reservation'], output=profile.output_cap)
            assert outcome['cash'] is None and outcome['cash_reserved']['amount'] > 0
        if outcome.get('state') == 'known':
            assert outcome['usage']['input'] >= 0 and outcome['cash']['amount'] is not None, outcome
    texts = [p.read_text(errors='replace') for p in run.rglob('*') if p.is_file()]
    assert not any(FAKE_KEY in t for t in texts), 'the key reached a record'
    requests_text = [p.read_text() for p in run.glob('requests/*/REQUEST.json')]
    assert not any('ENC:' in t for t in requests_text), 'an encrypted item outside the receipts'
    states = Counter(o.get('state', 'no_outcome') for _, o, _ in rows)
    recovered = Counter(o['recovered'] for _, o, _ in rows if o.get('recovered'))
    hows = Counter((r['role'], r['chain']['how']) for r, _, _ in rows if r.get('chain') and r['kind'] == 'turn')
    pinned = sum(1 for r, _, _ in rows if r.get('chain') and r['chain'].get('pinned'))
    notices = dict(with_memory=0, empty_exams=0, other_phases=0)
    for (role, phase, position), count in brain.notices.items():
        kind = ('other_phases' if phase != 'phase3' else
                'empty_exams' if position.split('-')[1] == 'empty' else 'with_memory')
        notices[kind] += count
    assert notices['empty_exams'] == notices['other_phases'] == 0, notices
    report = json.loads((run / 'REPORT.json').read_text())
    if any(not report['phase1'][arm].get('carried_over') for arm in protocol.ARMS):
        assert hows.get(('memory', 'fork'), 0) >= 1, hows       # each commit continues its own branch Actor
    assert not hows.get(('memory', 'new'), 0), hows              # and never starts over from the text history
    if profile.compaction_mode == 'endpoint':
        assert brain.blocks_inside_server_compaction == 0
    safety = sum(1 for r, _, _ in rows if r['kind'] == 'compact' and r.get('compact_reason') == 'safety')
    turns = [(r, o) for r, o, _ in rows if r['kind'] == 'turn']
    assert all(r.get('tool_kind') == protocol.ROLE_KIND[r['role']] for r, _ in turns), 'a turn without its tools'
    tool_errors = [o.get('native_tool_error') for _, o in turns if o.get('native_tool_error')]
    assert not tool_errors, tool_errors[:3]
    tools = dict(calls=dict(Counter(o['tool_call'] for _, o in turns if o.get('tool_call'))),
                 openings=dict(Counter(r['chain'].get('opening') for r, _ in turns)),
                 compaction_tails=sum(1 for r, _, _ in rows if r['kind'] == 'compact' and r['chain'].get('tail')))
    return dict(requests=len(rows), states=dict(states), recovered=dict(recovered), safety_compactions=safety,
                tools=tools,
                blocks_inside_server_compaction_items=brain.blocks_inside_server_compaction,
                rate_limited_attempts=sum(o.get('rate_limited_attempts') or 0 for _, o, _ in rows),
                creates=len(creates), endpoint_compactions=len(compacts),
                compactions={'/'.join(k): v for k, v in brain.compactions.items()}, pinned_requests=pinned,
                fold_notices=notices, truncation_seen_in_chain=brain.truncation_seen,
                conversations={f'{role}/{how}': n for (role, how), n in sorted(hows.items())},
                violations=len(brain.violations), cash=analyze.cash_total(list(analyze.requests(run))),
                unbound_items=sum(1 for t in requests_text for _ in re.finditer('"unbound": true', t)))


def audit_cpa(run, ledger_path, run_id, brain, server):
    """v16: the CPA block's own checks. Every request that went out holds exactly one row of the shared CPA ledger
    (a test copy), settled from its OUTCOME (a known estimate as spent, an unknown at its whole reservation), none
    left pending; no request body carries background, safety_identifier or context_management; and the fake
    server saw no share block outside the turn it was built for (FakeLuna.expand)."""
    import sqlite3
    run = Path(run)
    db = sqlite3.connect(ledger_path)
    try:
        rows = db.execute('SELECT state, reserved_usd, estimated_usd, actual_tokens, receipt FROM calls '
                          'WHERE run_id=?', (run_id,)).fetchall()
    finally:
        db.close()
    usd, tokens = protocol.cpa_reservation()
    settled = {}
    for state, reserved, estimated, actual, receipt in rows:
        assert state != 'pending' and reserved == usd, (state, reserved)
        settled[json.loads(receipt)['request_id']] = (state, estimated, actual)
    sent = {}
    for path in sorted(run.glob('requests/*/ATTEMPTS.jsonl')):
        lines = [json.loads(l) for l in path.read_text().splitlines()]
        if any(a['kind'] == 'create' for a in lines):
            sent[path.parent.name] = json.loads((path.parent / 'OUTCOME.json').read_text())
    assert set(settled) == set(sent), (len(settled), len(sent))
    for request_id, outcome in sent.items():
        state, estimated, actual = settled[request_id]
        if outcome['state'] == 'known':
            assert (state, estimated) == ('known', outcome['cash']['amount']), (request_id, state, outcome['cash'])
            assert actual == outcome['usage']['input'] + outcome['usage']['output']
        elif outcome['state'] == 'unknown':
            assert (state, estimated, actual) == ('unknown', None, None), (request_id, state)
        else:
            assert state in ('rejected', 'known_missing_usage'), (request_id, outcome['state'], state)
    creates = [e for e in server.log if e['method'] == 'POST' and e['path'] == '/v1/responses']
    for key in ('background', 'safety_identifier', 'context_management'):
        assert not any(key in e['body'] for e in creates), key
    assert not any(e['method'] == 'GET' or e['path'].endswith('/cancel') or e['path'].endswith('/compact')
                   for e in server.log), 'a lookup, cancel or compaction through CPA'
    assert not brain.violations, brain.violations[:5]
    return dict(ledger_rows=len(rows), ledger_states=dict(Counter(s for s, *_ in rows)), creates=len(creates),
                estimate_usd=round(sum(e or 0 for _, _, e, _, _ in rows), 6))


def block_run(output, name, *, block, model, profile, resume=(), ledger=None):
    """One run of a block behind its own fake server; a coordinator stop (the model's stop event) ends it with
    pilot.Stopped. Returns (factory, brain, server)."""
    work = Path(output) / 'local' / name
    image = work / 'image'
    (image / 'app').mkdir(parents=True)
    for path in protocol.TARGET_INPUTS:                # v13: none for this task
        (image / path.lstrip('/')).parent.mkdir(parents=True, exist_ok=True)
        (image / path.lstrip('/')).write_bytes(b'synthetic stand-in')
    factory = LocalFactory(work, {protocol.IMAGE: str(image)})
    run, estimator = Path(output) / 'runs' / name, Estimator()
    run.mkdir(parents=True)
    brain = FakeLuna(model, profile)
    server = FakeOpenAI(brain, compact=brain.compact, key=FAKE_KEY, echo_auth=True)
    make_lane = fake_transport(model, run, estimator, dataclasses.replace(profile, base_url=server.url),
                               ledger=ledger, ledger_run=name if ledger is not None else None)
    try:
        pilot.run(run, block=block, factory=factory, make_lane=make_lane, estimator=estimator, grader=fake_grade,
                  resume=[Path(output) / 'runs' / r for r in resume], stopping=model.stopped.is_set)
    finally:
        # as the adapter's exit: whatever is still in flight is cancelled by id and booked
        make_lane.backend.drain('coordinator stop' if model.stopped.is_set() else 'adapter exit')
        server.close()
    return factory, brain, server


def stopped_run(output, name, **kwargs):
    try:
        block_run(output, name, **kwargs)
    except pilot.Stopped as exc:
        return f'{type(exc).__name__}: {exc}'
    raise AssertionError('the stopped run did not stop')


def campaign_run(output, name, *, model, profile, resume=(), stopping=None):
    """v13: one campaign run (campaign.py) behind its own fake server, as the adapter runs it."""
    work = Path(output) / 'local' / name
    image = work / 'image'
    (image / 'app').mkdir(parents=True)
    factory = LocalFactory(work, {protocol.IMAGE: str(image)})
    run, estimator = Path(output) / 'runs' / name, Estimator()
    run.mkdir(parents=True)
    brain = FakeLuna(model, profile)
    server = FakeOpenAI(brain, compact=brain.compact, key=FAKE_KEY, echo_auth=True)
    make_lane = fake_transport(model, run, estimator, dataclasses.replace(profile, base_url=server.url))
    try:
        report = campaign.run(run, run_id=name, factory=factory, make_lane=make_lane, estimator=estimator,
                              grader=fake_grade, resume=[Path(output) / 'runs' / r for r in resume],
                              stopping=stopping or model.stopped.is_set)
    finally:
        make_lane.backend.drain('coordinator stop' if (stopping or model.stopped.is_set)() else 'adapter exit')
        server.close()
    return report, factory, brain, server


def campaign_runs(output, profile):
    """v13: c1 stops in block 2 (before its first arm, once its wave is authored); c2 continues the campaign."""
    runs = Path(output) / 'runs'
    saved = protocol.INTERIM_BLOCK, protocol.PRIMARY_BLOCKS
    protocol.INTERIM_BLOCK, protocol.PRIMARY_BLOCKS = None, 2          # v15: no interim stop; the campaign ends at 2
    try:
        first = FakeModel()
        wave = runs / 'c1/blocks/c1-b02/shared_wave/WAVE.json'
        try:
            campaign_run(output, 'c1', model=first, profile=profile, stopping=wave.exists)
        except pilot.Stopped as exc:
            stopped = f'{type(exc).__name__}: {exc}'
        else:
            raise AssertionError('the first campaign run did not stop')
        status = json.loads((runs / 'c1/CAMPAIGN_STATUS.json').read_text())
        assert [(r['block'], r['state']) for r in status['blocks']] == [(1, 'valid'), (2, 'stopped')], status
        assert not (runs / 'c1/REPORT.json').exists()
        second = FakeModel()
        report, factory, brain, server = campaign_run(output, 'c2', model=second, profile=profile, resume=['c1'])
        first_record = json.loads((runs / 'c1/CAMPAIGN.json').read_text())
        assert json.loads((runs / 'c2/CAMPAIGN.json').read_text())['origin'] == first_record['origin']
        states = [(r['block'], r['state']) for r in report['blocks']]
        assert states[:2] == [(1, 'valid'), (2, 'valid')], states
        assert report['interim'] is None and report['ended'] == 'primary_blocks', report
        assert report['valid_blocks'] == 2 and len(states) == 2, report
        resumed = json.loads((runs / 'c2/blocks/c2-b02/RESUME.json').read_text())
        assert resumed['runs'] == [str(runs / 'c1/blocks/c1-b02')], resumed
        assert 'PILOT_WAVE_REUSED' in {e['kind'] for e in events(runs / 'c2/blocks/c2-b02/EVENTS.jsonl')}
        assert not (runs / 'c2/requests').exists() and not (runs / 'c1/requests').exists(), 'a request outside a block'
        blocks = {}
        for spec in report['final_analysis']:
            root = Path(spec['runs'][-1])
            if root.parent.parent.name != 'c2':
                continue
            blocks[root.name] = audit(root, second, factory, interrupted_live=False, interrupted_exam=False)
        creates = sum(1 for e in server.log if e['method'] == 'POST' and e['path'] == '/v1/responses')
        sent = sum(1 for path in (runs / 'c2/blocks').glob('*/requests/*/ATTEMPTS.jsonl')
                   for line in path.read_text().splitlines() if json.loads(line)['kind'] == 'create')
        assert sent == creates and not brain.violations, (sent, creates, brain.violations[:3])
        specs = [(spec['block'], [Path(r) for r in spec['runs']]) for spec in report['final_analysis']]
        final = analyze.final(specs)
        assert final['valid_blocks'] == [b for b, _ in specs] and final['outcome'] == '判不出（有效块不足）', final
        return dict(first_run=stopped, first_run_blocks=status['blocks'], report=report, audits=blocks,
                    creates=creates, final=dict(valid_blocks=final['valid_blocks'], outcome=final['outcome']))
    finally:
        protocol.INTERIM_BLOCK, protocol.PRIMARY_BLOCKS = saved


# v16: the official Luna profile (v15's route), for the dry run's v15 parts and the tests of that route
OFFICIAL = load_profile('gpt-6-luna')


def dry_profile(base=None, **changes):
    """The Luna profile (v16: the run's CPA profile unless `base` says otherwise) with only the dry run's numbers
    changed: the fake server's address (set per run), short waits and, on the official route, a compaction threshold
    the scripted conversations cross. The CPA profile compacts nothing; its cap stays the profile's."""
    base = base or protocol.PROFILE
    numbers = dict(idle_seconds=5.0, poll_seconds=0.05, request_deadline_seconds=60.0, retry_initial=0.05,
                   retry_max=0.5, retry_wait_total_seconds=60.0)
    if base.background:
        numbers.update(compaction_mode='server', compaction_threshold=SERVER_THRESHOLD, input_hard_cap=DRY_HARD_CAP)
    return dataclasses.replace(base, **dict(numbers, **changes))


def archive(output, target):
    """The run records (not the scratch containers) as one tar.gz next to the audit, with its hash."""
    target.mkdir(parents=True, exist_ok=True)
    path = target / 'records.tar.gz'
    with tarfile.open(path, 'w:gz') as tar:
        tar.add(output / 'runs', arcname='runs')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (target / 'ARCHIVE.json').write_text(json.dumps({'sha256': digest}) + '\n')
    return digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--audit', type=Path, default=None, help='also write AUDIT.json and the records here')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(Path('/Volumes/Apple')) or (output.exists() and any(output.iterdir())):
        raise SystemExit('Use a fresh offline output directory')
    started, runs = time.monotonic(), output / 'runs'
    protocol.RERUN_PAUSE_SECONDS = (1, 1)      # the real pause before a rerun is one minute
    protocol.CAP_SECONDS = DRY_CAP_SECONDS     # v13: the real limit is the task's 900 s (exams)
    protocol.PRACTICE_TURNS = DRY_PRACTICE_TURNS   # v15: the real practice limit is 30 turns (or 2,700 s)
    default = dry_profile(OFFICIAL)            # v16: parts 1-5 are v15's, on the official route (server compaction)
    # 1. a whole block: two 429s, a dropped stream resumed, one recovered by polling after a busy poll, a live
    #    request without a response id (the attempt stops and reruns), an exam request whose id is not found and
    #    one answered 502 (each exam reruns), an exam reply cut at the output cap, and one observation so large that
    #    the transport compacts the earlier turns first (safety_compaction)
    model = FakeModel(big_observation=True, behaviours={('curriculum', 'curriculum', 'wave_001', 1): 'rate_limited_twice',
                                  ('actor', 'phase1-sync', 'ep001', 2): 'drop_then_resume',
                                  ('actor', 'phase1-sync', 'ep002', 2): 'drop_then_poll',
                                  ('actor', 'phase1-live', 'ep002', 3): 'drop_before_id',
                                  ('target', 'phase3', 't02-sync', 1): 'not_found',
                                  ('target', 'phase3', 't01-empty', 1): 'bad_gateway',
                                  ('target', 'phase3', 't01-live', 1): 'incomplete'})
    factory, brain, server = block_run(output, 'b1', block=1, model=model, profile=default)
    summary = {'block1': audit(runs / 'b1', model, factory, interrupted_live=True, interrupted_exam=2)}
    assert not model.behaviours, model.behaviours                     # every scripted behaviour happened
    summary['block1']['transport'] = t1 = audit_transport(runs / 'b1', brain, server, default)
    assert t1['states'].get('unknown') == 3 and t1['rate_limited_attempts'] == 2, t1
    assert t1['recovered'] == {'resume': 1, 'poll': 1}, t1
    assert t1['unbound_items'] >= 1, t1                        # v14: the polled reply's call went back without its id
    assert t1['truncation_seen_in_chain'] >= 1 and t1['fold_notices']['with_memory'] >= 1, t1
    assert t1['pinned_requests'] >= 1 and t1['safety_compactions'] >= 1, t1
    assert t1['endpoint_compactions'] == t1['safety_compactions'], t1        # server mode: only the safety net
    assert any(k.startswith('server/actor') for k in t1['compactions']), t1
    assert any(k.startswith('server/target') for k in t1['compactions']), t1
    # 2. a coordinator stop during the block's second arm, then a run that continues the block
    first = FakeModel(stop_phase='phase1-sync')
    summary['block2_first_run'] = stopped_run(output, 'b2a', block=2, model=first, profile=default)
    assert (runs / 'b2a/phase1/live/PHASE1_RESULT.json').exists()
    assert (runs / 'b2a/phase1/sync/STOPPED.json').exists()
    second = FakeModel()
    factory, brain, server = block_run(output, 'b2b', block=2, model=second, profile=default, resume=['b2a'])
    resumed = json.loads((runs / 'b2b/RESUME.json').read_text())
    assert resumed['attempt_numbers_used'] == {arm: 1 for arm in protocol.ARMS}, resumed
    assert resumed['interrupted_attempts'] == {arm: 0 for arm in protocol.ARMS}, resumed    # a stop is not counted
    assert sorted(resumed['arms_completed']) == ['live', 'on_finish']     # block 2: live, on_finish, then sync
    assert not any(c['role'] == 'curriculum' for c in second.calls), 'the continued run authored a new wave'
    assert (runs / 'b2b/phase1/sync.attempt2/PHASE1_RESULT.json').exists()
    summary['block2_continued'] = audit(runs / 'b2b', second, factory, interrupted_live=False, interrupted_exam=False)
    summary['block2_continued']['transport'] = audit_transport(runs / 'b2b', brain, server, default)
    # 3. a coordinator stop during the exams, then a run that takes every cut exam again from the start
    first = FakeModel(stop_phase='phase3')
    summary['block3_first_run'] = stopped_run(output, 'b3a', block=3, model=first, profile=default)
    cut = json.loads((runs / 'b3a/REPORT.json').read_text())
    assert cut['stopped'] and not cut['phase3_missing'], cut['phase3']
    assert len(list((runs / 'b3a/phase3').glob('t*/STOPPED.json'))) == len(cut['phase3']) >= 1
    second = FakeModel()
    factory, brain, server = block_run(output, 'b3b', block=3, model=second, profile=default, resume=['b3a'])
    summary['block3_continued'] = audit(runs / 'b3b', second, factory, interrupted_live=False, interrupted_exam=False)
    summary['block3_continued']['transport'] = audit_transport(runs / 'b3b', brain, server, default)
    # 4. a plain block in endpoint mode (POST /responses/compact on the earlier turns), still available, as the
    #    contrast: no block ever reaches a compaction there
    endpoint = dry_profile(OFFICIAL, compaction_mode='endpoint', compaction_threshold=ENDPOINT_THRESHOLD)
    model = FakeModel()
    factory, brain, server = block_run(output, 'b4', block=4, model=model, profile=endpoint)
    summary['block4_endpoint_mode'] = audit(runs / 'b4', model, factory, interrupted_live=False, interrupted_exam=False)
    summary['block4_endpoint_mode']['transport'] = t4 = audit_transport(runs / 'b4', brain, server, endpoint)
    assert t4['endpoint_compactions'] >= 1 and not any(k.startswith('server') for k in t4['compactions']), t4
    assert t4['blocks_inside_server_compaction_items'] == 0, t4
    # 5. v13: a campaign stopped in its second block, then a campaign run that continues it to its end (in the dry
    #    run the campaign ends at 2 valid blocks; v15 has no interim stop)
    summary['campaign'] = campaign_runs(output, default)
    # 6. v16: the CPA block (protocol.CPA_BLOCK) on the CPA profile, as the real CPA run: foreground streams, no
    #    compaction, the shared CPA ledger (a test copy). Two 429s waited out; a live Actor stream dropped after its
    #    response id (unknown, never looked up or resent: the attempt stops and reruns); an exam stream dropped
    #    before any id and an exam answered 502 (each unknown, the exam reruns); an exam reply cut at the output cap
    #    (Codex's notice)
    from claude_platform_v1.accounting import Ledger
    ledger_path = output / 'cpa-ledger' / 'usage.sqlite3'
    ledger = Ledger(ledger_path, dict(protocol.CPA_BUDGET, ledger_file=str(ledger_path)))
    limits = protocol.CPA_LIMITS['block']
    ledger.register('b7', protocol.CPA_LINE, limits['usd'], limits['requests'], limits['tokens'], limits['seconds'],
                    protocol.PROFILE.sha256)
    cpa = dry_profile()
    assert not cpa.background and cpa.compaction_mode == 'framework' and cpa.base_url.startswith('http://localhost')
    model = FakeModel(behaviours={('curriculum', 'curriculum', 'wave_001', 1): 'rate_limited_twice',
                                  ('actor', 'phase1-live', 'ep002', 3): 'drop_then_resume',
                                  ('target', 'phase3', 't02-sync', 1): 'drop_before_id',
                                  ('target', 'phase3', 't01-empty', 1): 'bad_gateway',
                                  ('target', 'phase3', 't01-live', 1): 'incomplete'})
    factory, brain, server = block_run(output, 'b7', block=protocol.CPA_BLOCK, model=model, profile=cpa,
                                       ledger=ledger)
    assert not model.behaviours, model.behaviours
    summary['block7_cpa'] = audit(runs / 'b7', model, factory, interrupted_live=True, interrupted_exam=2,
                                  later_start_with_memory=False)
    summary['block7_cpa']['transport'] = t7 = audit_transport(runs / 'b7', brain, server, cpa)
    assert t7['states'].get('unknown') == 3 and t7['rate_limited_attempts'] == 2 and not t7['recovered'], t7
    assert t7['truncation_seen_in_chain'] >= 1 and not t7['compactions'] and not t7['endpoint_compactions'], t7
    summary['block7_cpa']['cpa'] = audit_cpa(runs / 'b7', ledger_path, 'b7', brain, server)
    cpa_block = analyze.block(protocol.CPA_BLOCK, [runs / 'b7'])
    assert cpa_block['valid'], cpa_block.get('implementation')
    assert cpa_block['apart']['unknown_requests'] == 3, cpa_block['apart']
    summary['block7_cpa']['analysis'] = dict(valid=cpa_block['valid'], implementation=cpa_block['implementation'],
                                             apart=cpa_block['apart'])
    # the pre-registered analysis on these records (synthetic scores)
    specs = [(1, [runs / 'b1']), (2, [runs / 'b2a', runs / 'b2b']), (3, [runs / 'b3a', runs / 'b3b']),
             (4, [runs / 'b4'])]
    blocks = [analyze.block(number, block_runs) for number, block_runs in specs]
    assert all(b['valid'] for b in blocks), [(b['block'], b.get('implementation')) for b in blocks]
    assert blocks[0]['apart']['interrupted_attempts']['live'] > 0 and blocks[0]['apart']['unknown_requests'] == 3
    assert blocks[0]['apart']['rate_limited_attempts'] == 2 and blocks[0]['apart']['recovered'] == {'resume': 1,
                                                                                                       'poll': 1}
    assert blocks[0]['apart']['safety_compactions'] >= 1 and blocks[3]['apart']['endpoint_compactions'] >= 1
    assert all(b['tokens'][arm]['execution'] > 0 and b['tokens'][arm]['commit'] > 0
               for b in blocks for arm in protocol.ARMS)
    assert all(set(b['log_ratios']) == {'on_finish/sync', 'live/on_finish', 'live/sync'} for b in blocks)
    interim = analyze.interim(specs)
    assert interim == dict(valid_blocks=4, interim_due=False), interim          # v15: no interim stop
    final = analyze.final(specs)
    assert set(final['questions']) == {'on_finish/sync', 'live/on_finish'} and set(final['reported']) == {'live/sync'}
    summary['analysis'] = dict(interim=interim, **{k: final[k] for k in ('n', 'outcomes', 'E', 'cash_known_by_arm',
                                                                           'cash_complete')},
                               G={k: v['G'] for k, v in {**final['questions'], **final['reported']}.items()},
                               tokens={b['block']: b['tokens'] for b in blocks},
                               apart={b['block']: b['apart'] for b in blocks},
                               cash={b['block']: b['cash']['block'] for b in blocks})
    # round 3: every run drained its transport on exit (and on the stop); nothing stayed in flight
    summary['drains'] = drains = {path.parent.name: [json.loads(l) for l in path.read_text().splitlines()]
                                  for path in sorted(runs.glob('*/DRAINS.jsonl'))}
    assert set(drains) == {'b1', 'b2a', 'b2b', 'b3a', 'b3b', 'b4', 'b7', 'c1', 'c2'}, sorted(drains)
    assert all(not d['unsettled'] for records in drains.values() for d in records), drains
    assert all(d['seconds'] < transport.STOP_DRAIN_SECONDS for records in drains.values() for d in records)
    summary['rerun_pause_seconds_in_this_dry_run'] = list(protocol.RERUN_PAUSE_SECONDS)
    summary['cap_seconds_in_this_dry_run'] = protocol.CAP_SECONDS
    summary['dry_run_profile_changes'] = dict(idle_seconds=5.0, poll_seconds=0.05, request_deadline_seconds=60.0,
                                              retry_initial=0.05, retry_max=0.5, retry_wait_total_seconds=60.0,
                                              server_threshold=SERVER_THRESHOLD, input_hard_cap=DRY_HARD_CAP,
                                              endpoint_threshold_block4=ENDPOINT_THRESHOLD,
                                              base_url='local fake server')
    summary['seconds'] = round(time.monotonic() - started, 1)
    text = json.dumps(summary, indent=1, ensure_ascii=False) + '\n'
    (output / 'AUDIT.json').write_text(text)
    if args.audit:
        args.audit.parent.mkdir(parents=True, exist_ok=True)
        args.audit.write_text(text)
        archive(output, args.audit.parent)
    print(text)


SERVER_THRESHOLD = 150       # the fake server's words after the task: some turns compact, most carry reasoning
DRY_HARD_CAP = 9000          # the scripted requests stay below it; the 3,000-word observation does not (v8: 8000
                             # plus the native function definitions, about 900 by the local tokenizer)
ENDPOINT_THRESHOLD = 2100     # the earlier chain (instructions included): exam Actors cross it after 3 turns, Actors sooner


if __name__ == '__main__':
    main()

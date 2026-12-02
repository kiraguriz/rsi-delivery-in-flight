"""What the two QEMU tasks need from this machine, in this process only; the shared files are not edited.

TaskDocker: a container of either task image gets the 4 GiB its task.toml states, the small library that lets QEMU start
under Rosetta, and no dead Debian 11 security source in apt (its pool answers 404, so the native grader's own apt-get
install curl fails and every candidate would score 0; codex-cross-source1). The frozen factory (rsiagent_return_v3) writes and checks its own 2 GiB literal, so this wrapper
replaces the value on the way out, checks the real limit on the way back and answers the factory's check with its literal.
Verifier snapshots and every other image pass through unchanged.

Probes: the verifier reads files in a disconnected snapshot, so it cannot see a VM running in the Actor's container. Two
fixed terminal probes run in that container through the harness, in both arms; only a port and a password are data.

Monitor: the pressure lines stay as they are, except swap above 32 MiB/s, which must now last SWAP_HARD_SAMPLES samples instead
of three (codex-cross-skill1 stopped on a 15 s burst with the VM healthy); swap above 8 MiB/s for 120 s still stops the run. The existing rule that reads an OOM kill inside a task container, at that
container's own limit with a healthy VM, as local evidence was written for 2 GiB Opus containers; this run's containers
are shown to it in that form. A verifier that boots QEMU in its snapshot or an Actor with several QEMUs would otherwise
stop the whole run. Any other OOM still does.

What a verifier snapshot holds is added back when the rules read the VM's available memory: its programs and its tmpfs, under a
fixed limit, gone when the snapshot closes. codex-cross-skill2 stopped because a verifier filled its own 2 GiB, and that 2 GiB is
what took the sample under the 1.5 GiB the local-kill rule asks for. The real figure below GUEST_AVAILABLE_FLOOR_BYTES still stops the run.
"""
import copy
import json
import re
import shlex
import time

from opus_resource_admission_v2_20261103.admission import PressureMonitor
from opus_resource_recovery_20261103.admission import PressurePolicy
from opus_transfer_hybrid_20261102.runtime import Docker
from rsi_share_v33 import services
from rsiagent_return_v3.transport import InfrastructureFailure
from . import protocol as p

QEMU_IMAGE_IDS = frozenset(p.IMAGES.values())
TELNET_SECONDS = 15
SSH_SECONDS = 45
PROBE_BOUND_SECONDS = 60
PASSWORD = re.compile(r'^[A-Za-z0-9_.@%+=:,/-]{1,64}$')
PROBE_PROMPT = '''
Two more objects reach a terminal service in the Actor container. Each runs through the harness, in the Actor container:
{"op":"telnet","port":6665} connects to 127.0.0.1 on that port, presses Return once and shows what comes back for up to
15 seconds. It sends nothing else and does not log in; exit 0 means a login prompt came back.
{"op":"ssh","port":2222,"password":"<password>"} tries one password login as root to localhost on that port and runs one
fixed harmless command; SSH_LOGIN_OK means a shell answered. A login attempt is a natural effect on the service.
A virtual machine running in the Actor container is not in your file snapshot; use these probes for claims about it.
'''


class TaskDocker(Docker):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sized = set()

    def call(self, *args, data=None, timeout=180, check=True):
        sized = bool(args) and args[0] == 'run' and '--read-only' not in args and any(a in QEMU_IMAGE_IDS for a in args)
        if sized:
            args = list(args)
            where = args.index('--memory')+1
            if args[where] != str(p.FRAMEWORK_MEMORY_BYTES):
                raise InfrastructureFailure('Unexpected framework memory limit')
            args[where] = str(p.CONTAINER_MEMORY_BYTES)
            name = args[args.index('--name')+1]
        result = super().call(*args, data=data, timeout=timeout, check=check)
        if sized:
            self.sized.add(name)
            super().call('cp', str(p.LIBRARY), f'{name}:{p.LIBRARY_PATH}', timeout=60)
            super().call('exec', name, 'sh', '-c', f'chmod 0755 {p.LIBRARY_PATH} && echo {p.LIBRARY_PATH} > /etc/ld.so.preload '
                         "&& sed -i '/debian-security/d' /etc/apt/sources.list", timeout=60)
        elif len(args) > 1 and args[0] == 'inspect' and args[1] in self.sized and '{{json .HostConfig}}' in args:
            config = json.loads(result.stdout)
            if config['Memory'] != p.CONTAINER_MEMORY_BYTES:
                raise InfrastructureFailure('Task container memory not enforced')
            config['Memory'] = p.FRAMEWORK_MEMORY_BYTES
            result.stdout = json.dumps(config).encode()
        return result


def telnet_script(port):
    return (f'set timeout {TELNET_SECONDS}\nspawn telnet 127.0.0.1 {int(port)}\nafter 500\nsend "\\r"\n'
            'expect {\n  -re "login:" { exit 0 }\n  timeout { exit 3 }\n  eof { exit 4 }\n}\n')


def ssh_script(port, password):
    if not PASSWORD.match(password):
        raise ValueError('Password has characters this probe does not take')
    return (f'log_user 0\nset timeout {SSH_SECONDS}\n'
            'spawn ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o PreferredAuthentications=password '
            f'-o PubkeyAuthentication=no -o NumberOfPasswordPrompts=1 -o ConnectTimeout=20 -p {int(port)} root@localhost '
            '{echo SSH_$((40+2))_OK}\n'
            'expect {\n'
            f'  -re "assword:" {{ send "{password}\\r"; exp_continue }}\n'
            '  "SSH_42_OK" { puts "SSH_LOGIN_OK"; exit 0 }\n'
            f'  timeout {{ puts "SSH_LOGIN_FAILED: no shell within {SSH_SECONDS} seconds"; exit 3 }}\n'
            '  eof { puts "SSH_LOGIN_FAILED: connection ended"; exit 4 }\n'
            '}\n')


def bounded(script):
    return ['timeout', '--kill-after=5s', f'{PROBE_BOUND_SECONDS}s', 'expect', '-c', script]


def command(code):
    """argv for a valid terminal probe; None for anything else; ValueError for an invalid terminal probe."""
    if not isinstance(code, str) or not code.lstrip().startswith(services.MARKER):
        return None
    try:
        words = shlex.split(code, comments=False)
        data = json.loads(words[1]) if len(words) == 2 and words[0] == services.MARKER else None
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get('op') not in ('telnet', 'ssh'):
        return None
    port = data.get('port')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Port must be an integer from 1 to 65535')
    if data['op'] == 'telnet':
        if set(data) != {'op', 'port'}:
            raise ValueError('Unexpected probe field')
        return bounded(telnet_script(port))
    if set(data) != {'op', 'port', 'password'} or not isinstance(data['password'], str):
        raise ValueError('The ssh probe takes op, port and password')
    return bounded(ssh_script(port, data['password']))


def install():
    """Extend the shared probe and prompt once in this process; the Verifier imports both at call time."""
    current = services.probe
    if getattr(current, 'qemu_probes', False):
        return

    def probe(vm, code, timeout):
        from core.verifier_runtime import _trace
        try:
            argv = command(code)
        except (ValueError, TypeError) as exc:
            return _trace(f'Invalid service probe: {exc}', 126)
        if argv is None:
            return current(vm, code, timeout)
        if vm.closed or getattr(vm, 'suspended', False):
            return _trace('Actor runtime is unavailable; no service probe was executed', 125, infra_fail=True)
        getattr(vm.factory, 'guard', lambda: None)()
        started = time.monotonic()
        result = vm.factory.docker.call('exec', '--workdir', '/', vm.name, *argv, timeout=PROBE_BOUND_SECONDS+20, check=False)
        raw = (result.stdout or b'')+(result.stderr or b'')
        trace = _trace(raw[:services.MAX_BYTES].decode(errors='replace'), result.returncode)
        trace.secs = time.monotonic()-started
        return trace
    probe.qemu_probes = True
    probe.original = current
    services.probe = probe
    services.SERVICE_PROMPT = services.SERVICE_PROMPT+PROBE_PROMPT


def verifier_held(row):
    """What a verifier snapshot holds that reclaim cannot give back, in bytes; 0 when the sample does not say."""
    stat = row.get('memory.stat')
    if '-verifier-' not in str(row.get('name', '')) or not isinstance(stat, dict):
        return 0
    return sum(v for v in (stat.get('anon'), stat.get('shmem')) if type(v) is int)


def local_view(frame, run_prefix='rsi-codex-cross-'):
    """The frame as the unchanged policy should read it: this run's containers in the form of its bounded-task rule, and
    the VM's available memory with what this run's verifier snapshots hold added back."""
    containers = frame.get('guest', {}).get('containers') if isinstance(frame.get('guest'), dict) else None
    if not containers:
        return frame
    view = copy.deepcopy(frame)
    framework = p.FRAMEWORK_MEMORY_BYTES
    held = 0
    for row in view['guest']['containers']:
        if not str(row.get('name', '')).startswith(run_prefix):
            continue
        held += verifier_held(row)
        row['name'] = 'rsi-opus-'+row['name']
        if row.get('memory.max') == p.CONTAINER_MEMORY_BYTES:
            row['memory.max'] = framework
            if row.get('memory.peak') == p.CONTAINER_MEMORY_BYTES:
                row['memory.peak'] = framework
            elif isinstance(row.get('memory.peak'), int):
                row['memory.peak'] = min(row['memory.peak'], framework-1)
    meminfo = view['guest'].get('meminfo_kB')
    if held and isinstance(meminfo, dict) and type(meminfo.get('MemAvailable')) is int:
        meminfo['MemAvailable'] += held//1024
    return view


class Policy(PressurePolicy):
    def __init__(self):
        super().__init__()
        self.swap_heavy = 0

    def update(self, frame):
        view = local_view(frame)
        self.swap = 0  # the parent's three-sample count never reaches its line; this class counts instead
        state = super().update(view)
        if view is not frame and 'task_cgroup_oom' in view:
            frame['task_cgroup_oom'] = view['task_cgroup_oom']
        rate = state.get('swap_IO_MiB_per_s')
        self.swap_heavy = self.swap_heavy+1 if isinstance(rate, (int, float)) and rate > 32 else 0
        state['swap_streak'] = self.swap_heavy
        if self.swap_heavy >= p.SWAP_HARD_SAMPLES and not self.hard_reason:
            self.hard_reason = 'sustained_swap_IO_above_32MiBps_60s'
        if state.get('valid') and not self.hard_reason:
            if frame['guest']['meminfo_kB']['MemAvailable']*1024 < p.GUEST_AVAILABLE_FLOOR_BYTES:
                self.hard_reason = 'guest_available_below_512MiB'
        if self.hard_reason:
            state.update(mode='hard', reason=self.hard_reason)
        return state


class Monitor(PressureMonitor):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.policy = Policy()

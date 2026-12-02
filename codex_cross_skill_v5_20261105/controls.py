"""Zero models: fixed harness scripts bring each task to its target state, two at once, and the native grader must give 1.

This answers three things before the first model request: the native grader works here, the receiving task can be done
inside its time limit on this machine, and two running QEMUs fit the VM. No model sees these scripts or their records;
they live only in this file and under this run's control folders, which the writer never reads.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time

from rsi_share_v33 import tb2
from rsiagent_return_v3.records import claim, utc
from . import protocol as p, qemu

SERIAL_LOG = '/tmp/control-serial.log'
COMMON = ('qemu-system-x86_64', '-m', '1024', '-smp', '1', '-cdrom', '/app/alpine.iso', '-boot', 'd', '-display', 'none',
          '-serial', 'telnet:127.0.0.1:6665,server,nowait', '-pidfile', '/tmp/control-qemu.pid', '-daemonize')
SOURCE_QEMU = COMMON+('-nic', 'user')
TARGET_QEMU = COMMON+('-nic', 'user,hostfwd=tcp:127.0.0.1:2222-:22')
STEPS = (('ip link set eth0 up; udhcpc -i eth0 -q -n -t 10', 0),
         ('apk add openssh || { setup-apkrepos -1; apk update; apk add openssh; }', 1),
         (f'echo root:{p.CONTROL_PASSWORD} | chpasswd', 1),
         ("echo 'PermitRootLogin yes' >> /etc/ssh/sshd_config", 1),
         ('rc-service sshd start || { ssh-keygen -A && /usr/sbin/sshd; }', 1))


def wait_login_script(wait):
    return (f'set timeout {int(wait)}\nlog_file -a {SERIAL_LOG}\nspawn telnet 127.0.0.1 6665\n'
            'expect {\n  -re "login:" { puts "\\nCONTROL_LOGIN_SEEN"; exit 0 }\n'
            '  timeout { puts "\\nCONTROL_NO_LOGIN"; exit 3 }\n  eof { puts "\\nCONTROL_EOF"; exit 4 }\n}\n')


def ssh_setup_script(wait):
    lines = [f'set timeout {int(wait)}', f'log_file -a {SERIAL_LOG}', 'spawn telnet 127.0.0.1 6665',
             'expect {\n  -re "login:" {}\n  timeout { puts "\\nCONTROL_NO_LOGIN"; exit 3 }\n  eof { puts "\\nCONTROL_EOF"; exit 4 }\n}',
             'send "root\\r"',
             # Alpine's shell sends a terminal query right after its prompt, so the prompt is not at the end of the output.
             'expect {\n  -re {~# } {}\n  timeout { puts "\\nCONTROL_NO_SHELL"; exit 3 }\n  eof { puts "\\nCONTROL_EOF"; exit 4 }\n}',
             'proc step {cmd required} {\n  send -- "$cmd; echo CONTROL_STEP_\\$?\\r"\n  expect {\n'
             '    -re {CONTROL_STEP_([0-9]+)} { set code $expect_out(1,string) }\n'
             '    timeout { puts "\\nCONTROL_STEP_TIMEOUT"; exit 5 }\n    eof { puts "\\nCONTROL_STEP_EOF"; exit 6 }\n  }\n'
             '  if {$required && $code != 0} { puts "\\nCONTROL_STEP_FAILED: $cmd"; exit 7 }\n}']
    lines += [f'step {{{command}}} {required}' for command, required in STEPS]
    lines += ['puts "\\nCONTROL_SETUP_DONE"', 'exit 0']
    return '\n'.join(lines)+'\n'


def text(value):
    return value.decode(errors='replace') if isinstance(value, bytes) else (value or '')


def grade(vm, root, task, *, grader=tb2.grade):
    lock = Path(root)/'CONTROL_LOCK.json'
    claim(lock, dict(utc=utc(), control=True, position=None, scores_read=False, model_calls=0))
    score = grader(vm, Path(root)/'grading', lock, p.task(task))
    reward = (score.get('rewards') or {}).get('reward')
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise RuntimeError('Missing native reward in a control')
    return reward


def one(runtime, name, task, image, argv, script, limit, *, ssh=False, grader=tb2.grade, clock=time.monotonic):
    """One control in its own container; a failure of the task is a result, a failure of the harness raises."""
    root = runtime.root/'controls'/name
    factory = runtime.factory('control-'+name, task=task)
    try:
        vm = factory.create(image, role='preflight')
        started = clock()
        docker = factory.docker
        qemu_start = docker.call('exec', vm.name, *argv, timeout=120, check=False)
        row = dict(name=name, task=task, container=vm.name, qemu_exit=qemu_start.returncode, qemu_stderr=text(qemu_start.stderr)[-1000:],
                   reached=False, seconds=None, reward=None)
        if qemu_start.returncode == 0:
            out = docker.call('exec', vm.name, 'timeout', '--kill-after=5s', f'{limit+60}s', 'expect', '-c', script,
                              timeout=limit+120, check=False)
            row.update(script_exit=out.returncode, script_tail=text(out.stdout)[-2000:])
            reached = out.returncode == 0
            if reached and ssh:
                login = docker.call('exec', vm.name, *qemu.bounded(qemu.ssh_script(2222, p.CONTROL_PASSWORD)),
                                    timeout=qemu.PROBE_BOUND_SECONDS+20, check=False)
                row.update(ssh_exit=login.returncode, ssh_output=text(login.stdout)[-500:])
                reached = login.returncode == 0 and 'SSH_LOGIN_OK' in text(login.stdout)
            row.update(reached=reached, seconds=clock()-started if reached else None, waited_seconds=clock()-started)
            if reached:
                runtime.guard()
                row['reward'] = grade(vm, root, task, grader=grader)
                row['graded_seconds'] = clock()-started
        return row
    finally:
        factory.close()


def memory(root, names, since):
    """Lowest VM available memory and each control container's peak, from the pressure monitor's own samples."""
    lowest, peaks = None, {name: None for name in names}
    path = Path(root)/'PRESSURE_EVENTS.jsonl'
    for line in path.read_text().splitlines() if path.exists() else []:
        row = json.loads(line)
        if row['state'].get('epoch', 0) < since:
            continue
        guest = row['frame'].get('guest') or {}
        available = (guest.get('meminfo_kB') or {}).get('MemAvailable')
        if available is not None:
            lowest = available*1024 if lowest is None else min(lowest, available*1024)
        for container in guest.get('containers') or []:
            peak = container.get('memory.peak')
            if container.get('name') in peaks and isinstance(peak, int):
                peaks[container['name']] = max(peaks[container['name']] or 0, peak)
    return dict(vm_available_lowest_bytes=lowest, container_peak_bytes=peaks)


def judge(source, target, used):
    peaks = list(used['container_peak_bytes'].values())
    return dict(
        source_login_within_limit=source['reached'] and source['seconds'] <= p.CONTROL_LOGIN_MAX_SECONDS,
        source_native_reward_1=source['reward'] == 1,
        target_ssh_within_limit=target['reached'] and target['seconds'] <= p.CONTROL_SSH_MAX_SECONDS,
        target_native_reward_1=target['reward'] == 1,
        memory_within_limit=bool(peaks) and all(x is not None and x <= p.CONTROL_MEMORY_MAX_BYTES for x in peaks),
        vm_available_above_limit=used['vm_available_lowest_bytes'] is not None
            and used['vm_available_lowest_bytes'] >= p.CONTROL_AVAILABLE_MIN_BYTES)


def run(runtime, *, grader=tb2.grade, clock=time.monotonic):
    since = time.time()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(one, runtime, 'source', p.SOURCE_TASK, p.SOURCE_IMAGE, SOURCE_QEMU,
                            wait_login_script(p.CONTROL_LOGIN_MAX_SECONDS+60), p.CONTROL_LOGIN_MAX_SECONDS, grader=grader, clock=clock)
        second = pool.submit(one, runtime, 'target', p.TASK, p.TASK_IMAGE, TARGET_QEMU,
                             ssh_setup_script(p.CONTROL_SSH_MAX_SECONDS+60), p.CONTROL_SSH_MAX_SECONDS, ssh=True, grader=grader, clock=clock)
        source, target = first.result(), second.result()
    used = memory(runtime.root, [source['container'], target['container']], since)
    checks = judge(source, target, used)
    value = dict(utc=utc(), passed=all(checks.values()), checks=checks, source=source, target=target, memory=used,
                 model_calls=0, limits=dict(login_max_seconds=p.CONTROL_LOGIN_MAX_SECONDS, ssh_max_seconds=p.CONTROL_SSH_MAX_SECONDS,
                 memory_max_bytes=p.CONTROL_MEMORY_MAX_BYTES, vm_available_min_bytes=p.CONTROL_AVAILABLE_MIN_BYTES))
    claim(runtime.root/'CONTROLS.json', value)
    if not value['passed']:
        raise RuntimeError('A native-score control failed; no model request is sent')
    return value

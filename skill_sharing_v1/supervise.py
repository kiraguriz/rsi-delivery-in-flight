"""Global-flock queued launcher. No VM, Docker or model work occurs while waiting."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
from pathlib import Path
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
DEFAULT_OUTPUT = RUNTIME / 'skill-sharing-gate1'
DEFAULT_LOCK = RUNTIME / 'DUAL_APPROACH.lock'
PROFILE_CONFIG = Path.home() / '.colima/tb2/colima.yaml'
DOCKER = '/opt/homebrew/bin/docker'
COLIMA = '/opt/homebrew/bin/colima'
SCOPE = 'skill_sharing_gate_once'
LABEL = 'research.skill_sharing_v1'
ENV = {'LIMA_HOME': str(RUNTIME.parent / 'tb2-lima'),
       'DOCKER_CONFIG': str(RUNTIME / 'docker-config'), 'DOCKER_CONTEXT': 'colima-tb2',
       'DOCKER_DEFAULT_PLATFORM': 'linux/amd64', 'PYTHONDONTWRITEBYTECODE': '1',
       'PATH': '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        while block := f.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('w') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def command(argv, timeout=60):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return {'returncode': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}


def verify_inherited_lock():
    """Prove the inherited description owns the real shared exclusive flock."""
    try:
        fd = int(os.environ['SKILL_SHARING_LOCK_FD'])
        info = os.fstat(fd)
    except (KeyError, ValueError, OSError) as exc:
        raise RuntimeError('Missing inherited supervisor lock') from exc
    expected = os.stat(DEFAULT_LOCK, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or not stat.S_ISREG(expected.st_mode) or (info.st_dev, info.st_ino) != (expected.st_dev, expected.st_ino):
        raise RuntimeError('Inherited lock descriptor does not match the global lock path')
    # Probe first: attempting flock(fd) first could itself acquire an unlocked
    # file and mistakenly accept a merely inherited, but never locked, descriptor.
    with DEFAULT_LOCK.open('a') as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            fcntl.flock(probe, fcntl.LOCK_UN)
            raise RuntimeError('Global lock is not already held')
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise RuntimeError('Inherited description does not own the exclusive lock') from exc
    return {'fd': fd, 'device': info.st_dev, 'inode': info.st_ino,
            'owner': os.environ.get('SKILL_SHARING_RUN_OWNER', '')}


def validate_profile():
    # Reuse the existing profile only. Never create a new VM or alter its backend.
    values = {}
    for line in PROFILE_CONFIG.read_text().splitlines():
        match = re.fullmatch(r'(cpu|memory|runtime):\s*([^#]+?)\s*(?:#.*)?', line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"\'')
    if values != {'cpu': '6', 'memory': '10', 'runtime': 'docker'}:
        raise RuntimeError('Existing tb2 profile must remain 6 CPU / 10 GiB / Docker')


def require_stopped(status):
    if status['returncode'] == 0:
        raise RuntimeError("tb2 already running; preserve the other owner's VM")
    text = status['stdout'] + '\n' + status['stderr']
    if status['returncode'] != 1 or 'colima is not running' not in text:
        raise RuntimeError('tb2 status unknown; no VM startup attempted')


def expected_command(output):
    return [str(RUNTIME / 'venv/bin/python'), '-B', '-m', 'skill_sharing_v1.runner', '--live',
            '--output', str(output)]


def validate(config):
    if config.get('authorized') is not True or config.get('scope') != SCOPE:
        raise RuntimeError('Exact skill-sharing authorization required')
    if not config.get('confirmation', {}).get('user_message'):
        raise RuntimeError('Recorded user authorization required')
    if config.get('containers') != 4:
        raise RuntimeError('Container ceiling must remain four')
    deadline = config.get('hard_deadline_seconds')
    if not isinstance(deadline, (int, float)) or not 0 < deadline <= 86400:
        raise RuntimeError('Bounded work deadline required')
    output = Path(config.get('output', '')).resolve()
    if output != DEFAULT_OUTPUT.resolve():
        raise RuntimeError('Unexpected runtime output')
    if config.get('command') != expected_command(output) or Path(config.get('cwd', '')).resolve() != ROOT:
        raise RuntimeError('Unexpected controller command')
    approval_path = Path(config['approval_path']).resolve()
    freeze_path = Path(config['freeze_path']).resolve()
    if approval_path.parent != HERE or freeze_path.parent != HERE:
        raise RuntimeError('Authorization and freeze must belong to this route')
    approval = json.loads(approval_path.read_text())
    if approval.get('authorized') is not True or approval.get('scope') != SCOPE:
        raise RuntimeError('Live approval absent or wrong scope')
    if approval.get('freeze_sha256') != sha(freeze_path):
        raise RuntimeError('Approval is not bound to this freeze')
    budget = approval.get('budget', {})
    if not all(isinstance(budget.get(k), int) and budget[k] > 0
               for k in ('requests', 'tokens', 'wall_seconds')):
        raise RuntimeError('Explicit request, token and wall-time ceilings required')
    cleanup_budget = config.get('cleanup_timeout_seconds', 360)
    if not isinstance(cleanup_budget, (int, float)) or not 60 <= cleanup_budget <= 600:
        raise RuntimeError('Cleanup deadline must be between 60 and 600 seconds')
    if deadline < budget['wall_seconds']:
        raise RuntimeError('Supervisor deadline is shorter than the approved work budget')
    if Path(approval.get('output', '')).resolve() != output:
        raise RuntimeError('Approval output mismatch')
    files = json.loads(freeze_path.read_text()).get('files', {})
    if not files:
        raise RuntimeError('Freeze file manifest is empty')
    for raw, expected in files.items():
        if sha(raw) != expected:
            raise RuntimeError('Frozen input changed: ' + raw)
    bindings = config.get('bindings', {})
    if bindings.get(str(approval_path)) != sha(approval_path) or bindings.get(str(freeze_path)) != sha(freeze_path):
        raise RuntimeError('Supervisor bindings must include approval and freeze')
    for raw, expected in bindings.items():
        if sha(raw) != expected:
            raise RuntimeError('Supervisor binding changed: ' + raw)
    if (output / 'SUPERVISOR_START_CLAIM.json').exists() or (output / 'STATUS.json').exists():
        raise RuntimeError('Run already claimed; replay is forbidden')
    return output


def inventory(timeout=60):
    p = command([DOCKER, '--context', 'colima-tb2', 'ps', '-a', '--format', '{{json .}}'], timeout=timeout)
    if p['returncode']:
        raise RuntimeError('Container inventory unavailable')
    return [json.loads(x) for x in p['stdout'].splitlines() if x.strip()]


def classify(rows, owner):
    owned, unknown = [], []
    for row in rows:
        labels = row.get('Labels', '')
        if isinstance(labels, str):
            labels = dict(x.split('=', 1) for x in labels.split(',') if '=' in x)
        if labels.get(LABEL) == 'true' and labels.get('research.run_owner') == owner:
            owned.append(row)
        else:
            unknown.append(row)
    return owned, unknown


def terminate_group(controller):
    if controller is None or controller.poll() is not None:
        return
    try:
        os.killpg(controller.pid, signal.SIGTERM)
        controller.wait(timeout=15)
    except ProcessLookupError:
        return
    except subprocess.TimeoutExpired:
        os.killpg(controller.pid, signal.SIGKILL)
        controller.wait(timeout=10)


def cleanup(owner, started_vm, receipt, timeout=360):
    began = time.monotonic()
    deadline = began + timeout
    receipt['cleanup_budget_seconds'] = timeout
    def remaining(preferred=60):
        left = deadline - time.monotonic()
        if left <= 0:
            raise RuntimeError('Cleanup deadline reached; resources may remain')
        return min(preferred, left)
    try:
        try:
            rows = inventory(timeout=remaining())
        except RuntimeError:
            if started_vm:
                receipt['vm_stop'] = command([COLIMA, 'stop', '--profile', 'tb2'], timeout=remaining(300))
                if receipt['vm_stop']['returncode']:
                    raise RuntimeError('Partial VM start cleanup failed')
                return
            raise
        ours, _ = classify(rows, owner)
        for row in ours:
            p = command([DOCKER, '--context', 'colima-tb2', 'rm', '-f', row['ID']], timeout=remaining())
            if p['returncode']:
                raise RuntimeError('Own container cleanup failed')
        after = inventory(timeout=remaining())
        receipt['containers_remaining'] = after
        if started_vm and not after:
            receipt['vm_stop'] = command([COLIMA, 'stop', '--profile', 'tb2'], timeout=remaining(300))
            if receipt['vm_stop']['returncode']:
                raise RuntimeError('VM stop failed')
        elif after:
            receipt['vm_stop'] = {'skipped': 'Other containers preserved'}
            raise RuntimeError('Other containers preserved; VM stop was skipped')
    finally:
        receipt['cleanup_elapsed_seconds'] = time.monotonic() - began


def abort_receipt(output, receipt, controller=None):
    """Derived metadata only. Never rewrite results, STATUS or the transport journal."""
    output = Path(output)
    starts = {}
    positions = output / 'positions'
    if positions.is_dir():
        for folder in sorted(positions.iterdir()):
            if folder.is_dir() and not folder.is_symlink() and (folder / 'START.json').is_file():
                starts[folder.name] = {'start_exists': True, 'result_exists': (folder / 'RESULT.json').is_file()}
    state_path = output / 'STATUS.json'
    audit_errors = []
    state = {}
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text())
        except (ValueError, OSError) as exc:
            audit_errors.append('STATUS read failed: ' + type(exc).__name__)
    for position, entry in state.get('positions', {}).items():
        if entry.get('status') == 'started':
            starts.setdefault(position, {'start_exists': False, 'result_exists': False})['status_was_started'] = True
    provisional = {key: row for key, row in starts.items()
                   if not row['result_exists'] or row.get('status_was_started')}
    journal = output / 'transport/transport_events.jsonl'
    data = {'utc': utc(), 'supervisor_outcome': receipt['outcome'],
            'controller_terminated': controller is None or controller.poll() is not None,
            'provisional_unknown_positions': provisional,
            'started_positions_observed': len(starts),
            'transport_journal': str(journal),
            'transport_journal_sha256': sha(journal) if journal.is_file() else None,
            'requires_offline_accounting_audit': True, 'accounting_complete': False,
            'unknown_request_replay_forbidden': True, 'raw_records_modified': False,
            'audit_errors': audit_errors,
            'note': 'Derived conservative abort view. Reconcile durable requests and receipts offline; '
                    'retain full reservation for unresolved dispatches. Existing RESULT files remain authoritative evidence.'}
    with (output / 'ABORT_RECEIPT.json').open('x') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    return data


def run(config, config_path=None, *, poll_seconds=5):
    output = validate(config)
    lock_path = Path(config.get('lock_path', DEFAULT_LOCK))
    if lock_path != DEFAULT_LOCK:
        raise RuntimeError('Global lock path cannot be changed')
    owner = sha(config_path)[:24] if config_path else hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:24]
    state_path = output / 'SUPERVISOR_STATE.json'
    output.mkdir(parents=True, exist_ok=True)
    controller, started_vm, locked = None, False, False
    receipt = {'owner': owner, 'started_utc': utc(), 'outcome': 'waiting', 'unknown_positions_preserved': True,
               'hard_deadline_seconds': config.get('hard_deadline_seconds'),
               'cleanup_budget_seconds': config.get('cleanup_timeout_seconds', 360),
               'termination_budget_seconds': 25, 'startup_timeout_seconds': 900}
    def event(stage, **fields):
        with (output / 'supervisor.events.jsonl').open('a') as stream:
            stream.write(json.dumps({'utc': utc(), 'stage': stage, **fields}) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
    event('waiting_for_global_lock')
    stopped = {'signal': None}
    def on_signal(signum, frame):
        stopped['signal'] = signum
    previous = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, on_signal)
    try:
        with lock_path.open('a') as lock:
            try:
                while not stopped['signal']:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        save(state_path, {**receipt, 'stage': 'waiting_for_global_lock', 'updated_utc': utc()})
                        time.sleep(poll_seconds)
                if not locked:
                    receipt['outcome'] = 'cancelled_while_waiting'
                    return 1
                event('global_lock_acquired')
                validate(config)  # Recheck exact frozen inputs and unused claim after waiting.
                if stopped['signal']:
                    return 1
                os.environ.update(ENV)
                os.environ['SKILL_SHARING_RUN_OWNER'] = owner
                os.environ['SKILL_SHARING_LOCK_FD'] = str(lock.fileno())
                status = command([COLIMA, 'status', '--profile', 'tb2'])
                require_stopped(status)
                validate_profile()
                started_vm = True  # We confirmed it stopped; a partial start also belongs to us.
                receipt['vm_start'] = command([COLIMA, 'start', '--profile', 'tb2'], timeout=900)
                if receipt['vm_start']['returncode']:
                    raise RuntimeError('VM start failed')
                event('vm_started')
                if inventory():
                    raise RuntimeError('VM contains other containers; preserve them')
                if stopped['signal']:
                    raise RuntimeError('Interrupted before controller start')
                with (output / 'SUPERVISOR_START_CLAIM.json').open('x') as claim:
                    json.dump({'utc': utc(), 'owner': owner, 'config_sha256': sha(config_path) if config_path else None}, claim)
                    claim.flush()
                    os.fsync(claim.fileno())
                with (output / 'controller.log').open('a') as log:
                    controller = subprocess.Popen(config['command'], cwd=config['cwd'], stdout=log,
                                                  stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                                                  pass_fds=(lock.fileno(),))
                began = time.monotonic()
                receipt.update(outcome='running', controller_pid=controller.pid)
                event('controller_started', pid=controller.pid)
                save(state_path, receipt)
                while controller.poll() is None:
                    if stopped['signal'] or time.monotonic() - began >= config['hard_deadline_seconds']:
                        receipt['outcome'] = 'interrupted_unknown'
                        terminate_group(controller)
                        break
                    ours, unknown = classify(inventory(), owner)
                    if unknown or len(ours) > 4:
                        receipt['outcome'] = 'resource_violation_unknown'
                        terminate_group(controller)
                        break
                    time.sleep(poll_seconds)
                receipt['controller_exit_code'] = controller.returncode
                if receipt['outcome'] == 'running':
                    receipt['outcome'] = 'completed' if controller.returncode == 0 else 'failed_unknown'
            except BaseException as exc:
                receipt.update(outcome='failed_unknown', error=type(exc).__name__ + ': ' + str(exc))
                terminate_group(controller)
            finally:
                if started_vm:
                    try:
                        event('cleanup_started')
                        cleanup(owner, started_vm, receipt, timeout=config.get('cleanup_timeout_seconds', 360))
                    except Exception as exc:
                        receipt.update(cleanup_error=str(exc), outcome='cleanup_failed_unknown')
                if locked:
                    try:
                        if receipt['outcome'] != 'completed' and (output / 'SUPERVISOR_START_CLAIM.json').exists():
                            receipt['abort_receipt'] = 'ABORT_RECEIPT.json'
                            abort_receipt(output, receipt, controller)
                    except Exception as exc:
                        receipt['abort_receipt_error'] = str(exc)
                    finally:
                        fcntl.flock(lock, fcntl.LOCK_UN)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        receipt['finished_utc'] = utc()
        save(state_path, receipt)
        event('finished', outcome=receipt['outcome'])
    return 0 if receipt['outcome'] == 'completed' else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    path = Path(args.config).resolve()
    return run(json.loads(path.read_text()), path)


if __name__ == '__main__':
    sys.exit(main())

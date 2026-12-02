"""Bounded, zero-model native-container validation; run after offline tests.

Uses only a cached Python/curl task image and self-authored fixture services. It
does not read benchmark tests, run native scoring, call models, or register a run.
"""
import fcntl
import json
import os
import shlex
from pathlib import Path
import subprocess
import time

from rsiagent_return_v3.bootstrap import activate
activate()
from rsiagent_return_v3.records import claim, utc
from . import tb2, live_preflight, services, protocol

BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
ENV = dict(os.environ, LIMA_HOME='/Volumes/Apple/ResearchRuntime/tb2-lima',
           DOCKER_CONFIG=str(BASE/'docker-config'), DOCKER_CONTEXT='colima-tb2',
           DOCKER_DEFAULT_PLATFORM='linux/amd64', PYTHONDONTWRITEBYTECODE='1')
IMAGE = 'alexgshaw/code-from-image:20251031'
SERVER = '''import http.server, os
from pathlib import Path
Path('/app/service.pid').write_text(str(os.getpid()))
os.chdir('/app')
http.server.ThreadingHTTPServer(('127.0.0.1', 18080), http.server.SimpleHTTPRequestHandler).serve_forever()
'''


def code(**data):
    return 'rsi-probe ' + shlex.quote(json.dumps(data))


class Resources:
    def __init__(self, deadline):
        self.deadline = deadline
        self.held, self.created, self.peak = set(), 0, 0

    def acquire(self, run, name, memory_mb, cpu, timeout):
        if time.monotonic() >= self.deadline or self.created >= 12:
            raise RuntimeError('Validation budget exhausted')
        if len(self.held) >= 4:
            raise TimeoutError('Validation container pool full')
        self.held.add(name)
        self.created += 1
        self.peak = max(self.peak, len(self.held))
        return name

    def release(self, lease):
        self.held.remove(lease)


def run():
    started = time.monotonic()
    deadline = started + 1800
    run_id = 'verifier-services-' + time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    output = BASE/run_id
    output.mkdir(exist_ok=False)
    plan = json.loads((Path(__file__).parent/'VALIDATION_PLAN.json').read_text())
    claim(output/'PLAN.json', dict(plan, utc=utc()))
    locks = []
    started_vm = False
    factory = None
    result = dict(utc=utc(), output=str(output), passed=False, model_requests=0, native_scores=0)
    try:
        for name in ('DUAL_APPROACH.lock', 'DUAL_APPROACH_PAIR.lock'):
            handle = (BASE/name).open('a')
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BaseException:
                handle.close()
                raise
            locks.append(handle)
        for core in ('shared-nrp-v1_33', 'shared-nrp-v1_34'):
            if json.loads((BASE/core/'STATUS.json').read_text())['stage'] != 'closed':
                raise RuntimeError(f'{core} is not closed; preserve its environment')
        def colima(*args):
            return subprocess.run(['/opt/homebrew/bin/colima', *args, '--profile', 'tb2'],
                                  env=ENV, capture_output=True, text=True, timeout=600)
        state = colima('status')
        if state.returncode:
            if 'is not running' not in state.stderr:
                raise RuntimeError('Cannot establish VM state: ' + state.stderr[-500:])
            started_vm = True
            boot = colima('start')
            if boot.returncode:
                raise RuntimeError('VM start failed: ' + boot.stderr[-1000:])
        os.environ.update({k: ENV[k] for k in ('LIMA_HOME', 'DOCKER_CONFIG', 'DOCKER_CONTEXT',
                                               'DOCKER_DEFAULT_PLATFORM')})
        resources = Resources(deadline)
        def guard():
            if time.monotonic() >= deadline:
                raise RuntimeError('Validation deadline reached')
        factory = tb2.PilotFactory(resources, run_id, output, guard=guard)
        factory.docker.call('image', 'inspect', IMAGE, '--format', '{{.Id}}')
        vm = factory.create(IMAGE, role='practice')
        vm.write_bytes('/app/service.py', SERVER.encode())
        vm.write_bytes('/app/hello.html', b'original-service-marker\n')
        vm.write_bytes('/home/user/.memory/private_sentinel', b'private')
        vm.run_script('bash', 'nohup python3 /app/service.py >/app/service.log 2>&1 </dev/null &', timeout=20)
        for _ in range(40):
            check = services.probe(vm, code(op='http', port=18080, path='/hello.html'), 5)
            if check.exit_code == 0 and 'original-service-marker' in check.stdout:
                break
            time.sleep(.25)
        if check.exit_code:
            raise RuntimeError('Self-authored fixture service failed to start: ' + check.stdout[-1000:])
        original = vm.name
        pid = vm.fetch_file('/app/service.pid')[0]
        scratch = None
        observations = []
        for attempt in range(2):
            verifier = vm.make_verifier_executor(vm, hide_actor_memory=True, scratch_archive=scratch)
            try:
                observed = verifier('bash', code(op='http', port=18080, path='/hello.html'))
                if observed.exit_code or 'original-service-marker' not in observed.stdout:
                    raise RuntimeError('Verifier cannot observe the retained Actor service')
                isolation = verifier('bash', 'test ! -e /home/user/.memory/private_sentinel && '
                    '! (printf changed >/app/hello.html) 2>/dev/null && '
                    '! python3 -c "import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:18080/hello.html\', timeout=2)" 2>/dev/null && '
                    'echo ISOLATION_OK')
                if isolation.exit_code or 'ISOLATION_OK' not in isolation.stdout:
                    raise RuntimeError('File/private-memory/network isolation failed')
                if attempt == 0:
                    trace = verifier('bash', 'printf persisted > "$VERIFIER_SCRATCH/service-check"')
                else:
                    trace = verifier('bash', 'test "$(cat "$VERIFIER_SCRATCH/service-check")" = persisted')
                if trace.exit_code:
                    raise RuntimeError('Verifier scratch did not persist across inspections')
                scratch = verifier.export_scratch()
                observations.append(dict(inspection=attempt+1, live_http=True, isolation=True, scratch=True))
            finally:
                verifier.close()
            if vm.name != original or vm.fetch_file('/app/service.pid')[0] != pid:
                raise RuntimeError('Verification replaced the original container or service PID')
            alive = vm.run_script('bash', 'kill -0 "$(cat /app/service.pid)"')
            response = services.probe(vm, code(op='http', port=18080, path='/hello.html'), 5)
            if alive.exit_code or response.exit_code:
                raise RuntimeError('Verification killed the original service')
        stopped = vm.run_script('bash', 'kill "$(cat /app/service.pid)"')
        if stopped.exit_code:
            raise RuntimeError('Could not stop fixture service for negative control')
        verifier = vm.make_verifier_executor(vm, hide_actor_memory=True)
        try:
            negative = verifier('bash', code(op='http', port=18080, path='/hello.html'))
            if not negative.exit_code:
                raise RuntimeError('Stopped service was incorrectly observed as live')
        finally:
            verifier.close()
        vm.close()
        # The real target image has curl and no Python. Its unchanged isolation
        # preflights and retained process observation must work in that image too.
        target = factory.create(protocol.IMAGE, role='preflight')
        try:
            live_preflight._verifier_isolation(target)
        finally:
            target.close()
        target = factory.create(protocol.IMAGE, role='practice')
        try:
            live_preflight._refusal_and_release(target)
        finally:
            target.close()
        result.update(passed=True, image=IMAGE, observations=observations,
                      same_container=True, same_service_pid=True, stopped_service_detected=True,
                      target_image=protocol.IMAGE, target_image_isolation=True, target_image_process_observation=True,
                      peak_containers=resources.peak, containers_created=resources.created)
    except BaseException as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        raise
    finally:
        try:
            if factory:
                factory.close()
                result['resources_released'] = not factory.resources.held
        finally:
            if started_vm:
                stop = colima('stop')
                result['vm_stopped'] = stop.returncode == 0
                if stop.returncode:
                    result['cleanup_error'] = stop.stderr[-1000:]
            result['seconds'] = round(time.monotonic()-started, 3)
            result['utc'] = utc()
            claim(output/'RESULT.json', result)
            for handle in reversed(locks):
                fcntl.flock(handle, fcntl.LOCK_UN)
                handle.close()
            print(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == '__main__':
    run()

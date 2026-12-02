"""Bounded cycle lifecycle; scores and private trajectories are never read."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from . import budget

CORE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/shared-nrp-v1_36')
OWN_NAMES = ('opus-vercal', 'opus-screen3', 'opus-expvalue')


def utc():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(path.read_text())


def claim(path, data):
    with path.open('x') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def manager_is(pid):
    result = subprocess.run(['ps', '-p', str(pid), '-o', 'command='],
                            text=True, capture_output=True, timeout=10)
    return result.returncode == 0 and '-m shared_nrp_v1_36.manager' in result.stdout


def main(pid):
    start = read(budget.WORK_START_FILE)
    signalled = False
    reason = None
    while manager_is(pid):
        status = read(CORE / 'STATUS.json') if (CORE / 'STATUS.json').exists() else {}
        others = [name for name, run in status.get('runs', {}).items()
                  if run.get('state') in ('running', 'registered')
                  and not name.startswith(OWN_NAMES)]
        if others:
            claim(budget.RUNTIME / 'CLOSEOUT_HANDOFF.json', dict(utc=utc(), other_runs=others,
                  reason='Preserve another authorized run and its environment'))
            return
        state = read(budget.RUNTIME / 'STATE.json') if (budget.RUNTIME / 'STATE.json').exists() else {}
        usage = budget.snapshot()
        clear = not status.get('containers', {}).get('leases', [])
        settled = all(run.get('state') not in ('running', 'registered')
                      for run in status.get('runs', {}).values())
        ended = state.get('stage') in ('complete', 'stopped_requires_review')
        if time.time() >= start['work_deadline']:
            reason = 'Original five-hour work deadline reached'
        elif usage['total']['unresolved']:
            reason = 'Unknown/missing usage retained; stop new cycle work'
        elif ended and clear and settled:
            reason = 'Cycle gate finished and own resources settled'
        if reason and not signalled and manager_is(pid):
            stop = budget.RUNTIME / 'STOP_REQUEST.json'
            if not stop.exists():
                claim(stop, dict(utc=utc(), reason=reason))
            os.kill(pid, signal.SIGTERM)
            signalled = True
            claim(budget.RUNTIME / 'CLOSEOUT_REQUEST.json',
                  dict(utc=utc(), manager_pid=pid, reason=reason))
        if time.time() >= start['cleanup_deadline']:
            break
        time.sleep(10)
    status = read(CORE / 'STATUS.json') if (CORE / 'STATUS.json').exists() else {}
    env = dict(os.environ, LIMA_HOME='/Volumes/Apple/ResearchRuntime/tb2-lima')
    vm = subprocess.run(['/opt/homebrew/bin/colima', 'status', '--profile', 'tb2'],
                        env=env, capture_output=True, text=True, timeout=30)
    record = dict(utc=utc(), manager_pid=pid, manager_still_running=manager_is(pid),
        core_stage=status.get('stage'), containers=status.get('containers'),
        request_resources=status.get('request_resources'),
        tb2_stopped=vm.returncode != 0 and 'is not running' in vm.stderr,
        stop_signal_sent=signalled, reason=reason, cycle_usage=budget.snapshot())
    claim(budget.RUNTIME / 'CLOSEOUT.json', record)
    print(json.dumps(record, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main(int(sys.argv[1]))

"""Independent read-only resource/freeze audit, after the finite controller exits."""
import fcntl
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import protocol as p
from .analyze import read, save, sha


def main():
    cleanup = read(p.OUTPUT / 'CLEANUP.json')
    assert not cleanup['errors'] and cleanup['vm_stopped']
    pid = read(p.OUTPUT / 'PID.json')['pid']
    try:
        os.kill(pid, 0)
        raise RuntimeError('Controller PID is still present')
    except ProcessLookupError:
        pass
    locks = {}
    for path in (p.BASE / 'DUAL_APPROACH.lock', Path.home() / '.config/research-nrp/request.lock'):
        with path.open('r+') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle, fcntl.LOCK_UN)
        locks[str(path)] = 'available; acquired and released without changing contents'
    vm = subprocess.run(['/opt/homebrew/bin/colima', 'status', '--profile', 'tb2'], capture_output=True, text=True)
    assert vm.returncode != 0 and 'not running' in (vm.stdout + vm.stderr).lower()
    with sqlite3.connect((p.OUTPUT / 'resources.sqlite').as_uri() + '?mode=ro', uri=True) as db:
        leases = db.execute("SELECT COUNT(*) FROM leases WHERE state='held'").fetchone()[0]
        released = db.execute("SELECT COUNT(*) FROM leases WHERE state='released'").fetchone()[0]
        active = db.execute('SELECT COUNT(*) FROM runs WHERE active=1').fetchone()[0]
    assert leases == active == 0
    with sqlite3.connect('file:/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        unresolved = [dict(x) for x in db.execute("SELECT id,run_id,state,reserved_tokens,reserved_usd FROM calls WHERE state IN ('pending','unknown','known_missing_usage')")]
        own = [dict(x) for x in db.execute('SELECT state, COUNT(*) AS n FROM calls WHERE run_id=? GROUP BY state', (p.RUN_ID,))]
    assert unresolved == read(p.OUTPUT / 'WORK_START.json')['prior_ledger']['unknowns']
    assert all(x['state'] == 'known' for x in own)
    freeze = read(p.HERE / 'FREEZE.json')
    # The freeze stores absolute source paths and their SHA-256 digests.
    files = freeze['files']
    for path, digest in files.items():
        assert sha(path) == digest, path
    assert sha(p.HERE / 'FREEZE.json') == read(p.OUTPUT / 'WORK_START.json')['freeze_sha256']
    result = dict(utc=datetime.now(timezone.utc).isoformat(), controller_pid=pid,
                  controller_exited=True, locks=locks, vm_stopped=True,
                  leases=leases, released_lease_history= released,
                  active_resource_runs=active, new_request_states=own,
                  historical_unresolved_unchanged=unresolved, frozen_files_verified=len(files),
                  freeze_sha256=sha(p.HERE / 'FREEZE.json'),
                  cleanup_sha256=sha(p.OUTPUT / 'CLEANUP.json'))
    save(p.OUTPUT / 'FINAL_RESOURCE_CHECK.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

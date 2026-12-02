"""The re-screen's recovery tool, unchanged: close a run whose controller died with its session, so the next attempt can start.

`--close` removes that run's own containers and stops the VM under both locks, and writes the end records the controller would
have written. It does not touch the shared ledgers. `--release` is a separate step that needs the user's own words: it marks that
run's open ledger rows unknown_released (their outcome stays unknown, their risk stays booked, they are never resent). Reads no
score: RESULT.json is only tested for existence.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from . import protocol as p

LOCKS = (p.BASE/'DUAL_APPROACH.lock', Path.home()/'.config/research-nrp/request.lock')
COLIMA, DOCKER = '/opt/homebrew/bin/colima', '/opt/homebrew/bin/docker'
ENV = {'LIMA_HOME': '/Volumes/Apple/ResearchRuntime/tb2-lima', 'DOCKER_CONFIG': str(p.BASE/'docker-config'), 'DOCKER_CONTEXT': 'colima-tb2'}


def sh(*args, timeout=300):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, env={**os.environ, **ENV})


def close(run_id):
    root = p.OUT_ROOT/run_id
    if (root/'TERMINAL.json').exists():
        raise RuntimeError('This run ended by itself')
    now = datetime.now(timezone.utc).isoformat()
    handles = []
    for path in LOCKS:
        handle = path.open('r+')
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        handles.append(handle)
    names = sh(DOCKER, 'ps', '-a', '--format', '{{.Names}}').stdout.split()
    prefix = 'rsi-'+run_id+'-'
    if [n for n in names if not n.startswith(prefix)]:
        raise RuntimeError('Foreign containers preserved: '+str(names))
    removed = [dict(name=n, ok=sh(DOCKER, 'rm', '-f', n, timeout=240).returncode == 0) for n in names]
    left = sh(DOCKER, 'ps', '-a', '--format', '{{.Names}}').stdout.split()
    stop = sh(COLIMA, 'stop', '--profile', 'tb2').returncode
    status = sh(COLIMA, 'status', '--profile', 'tb2')
    stopped = status.returncode != 0 and 'not running' in (status.stdout+status.stderr).lower()
    kinds = dict(completed=[], interrupted_known=[], interrupted_unknown=[], interrupted_docker=[], grade_failed=[], cut_off_by_controller_death=[])
    for folder in sorted((root/'positions').glob('*')):
        if p.split(folder.name)[0] is None or not (folder/'START.json').exists():
            continue
        has = lambda n: (folder/(n+'.json')).exists()
        kind = ('interrupted_unknown' if has('INTERRUPTED_UNKNOWN') else 'interrupted_docker' if has('INTERRUPTED_DOCKER') else 'grade_failed' if has('GRADE_FAILED')
                else 'cut_off_by_controller_death' if not has('RESULT') else 'interrupted_known' if has('INTERRUPTED_KNOWN') else 'completed')
        kinds[kind].append(folder.name)
    started = p.read(root/'WORK_START.json')
    last = json.loads((root/'PRESSURE_EVENTS.jsonl').read_text().splitlines()[-1])['state']['epoch']
    failure = dict(utc=now, type='ControllerDied', detail='The controller was killed when its session ended; last pressure sample at epoch '+str(last))
    (root/'FAILURE.json').write_text(json.dumps(failure))
    (root/'CLEANUP.json').write_text(json.dumps(dict(utc=now, passed=stopped and not left, errors=[], vm_stopped=stopped, environment_owned=True,
        elapsed_seconds=last-started['epoch'], removed=removed, recovered_after_controller_death=True)))
    (root/'TERMINAL.json').write_text(json.dumps(dict(utc=now, failure=failure, cleanup_errors=[], locks_released=True, result=kinds, all_positions_accounted=False,
        unstarted=[r for r in started['rows'] if not (root/'positions'/r/'START.json').exists()], no_automatic_additions=True, recovered_after_controller_death=True)))
    (root/'STATUS.json').write_text(json.dumps(dict(utc=now, stage='stopped_requires_review', pid=None, **kinds)))
    for handle in handles:
        handle.close()
    print(json.dumps(dict(run=run_id, stop=stop, stopped=stopped, left=left, removed=len(removed), kinds={k: len(v) for k, v in kinds.items()})))


def release(path, run_id, why, now):
    """Open rows of this run only; every other row, and every total, stays as it was."""
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN IMMEDIATE')
        rows = [dict(r) for r in db.execute("SELECT * FROM calls WHERE run_id=? AND state IN ('pending','unknown')", (run_id,))]
        others = lambda: hashlib.sha256(json.dumps([dict(r) for r in db.execute('SELECT * FROM calls WHERE run_id<>? ORDER BY id', (run_id,))], sort_keys=True).encode()).hexdigest()
        total = lambda: list(db.execute('SELECT COUNT(*),SUM(COALESCE(estimated_usd,reserved_usd)),SUM(COALESCE(actual_tokens,reserved_tokens)) FROM calls').fetchone())
        before, totals = others(), total()
        db.execute('CREATE TABLE IF NOT EXISTS capacity_releases(request_id TEXT PRIMARY KEY, audit_json TEXT NOT NULL)')
        for row in rows:
            audit = dict(utc=now, authorization=why, request_id=row['id'], outcome='unknown', capacity_released=True, replay_prohibited=True, original=row)
            db.execute('INSERT INTO capacity_releases VALUES (?,?)', (row['id'], json.dumps(audit, ensure_ascii=False, sort_keys=True)))
            db.execute("UPDATE calls SET state='unknown_released' WHERE id=?", (row['id'],))
        assert others() == before and total() == totals
        db.commit()
        return [dict(id=r['id'], was=r['state'], reserved_tokens=r['reserved_tokens'], reserved_usd=r['reserved_usd']) for r in rows]
    finally:
        db.close()


def release_rows(run_id, why):
    now = datetime.now(timezone.utc).isoformat()
    released = {k: release(v, run_id, why, now) for k, v in p.LEDGERS.items()}
    (p.OUT_ROOT/run_id/'LEDGER_RELEASE.json').write_text(json.dumps(dict(utc=now, authorization=why, released=released), ensure_ascii=False, indent=1))
    print(json.dumps({k: len(v) for k, v in released.items()}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--close', action='store_true')
    parser.add_argument('--release', help="The user's own words approving the release")
    args = parser.parse_args()
    if args.close:
        close(args.run)
    elif args.release:
        release_rows(args.run, args.release)
    else:
        parser.error('Use --close or --release')

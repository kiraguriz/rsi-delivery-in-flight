"""Persist local framework regression evidence; never contacts a model or VM."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from datetime import datetime,timezone
from .test_lifecycle import LifecycleTests

HERE=Path(__file__).resolve().parent
AUTH=json.loads((HERE/'AUTHORIZATION.json').read_text())
ROOT=Path(AUTH['runtime'])/'offline-acceptance'


def main():
    os.umask(0o077);ROOT.mkdir(exist_ok=False)
    cases=[('normal_pending',{},None),
        ('unknown',dict(unknown=True),'Unknown or missing usage'),
        ('missing_usage',dict(unknown=True,bad_state='known_missing_usage'),'Unknown or missing usage'),
        ('false_drain',dict(false_drain=True),'Durable requests remain unresolved'),
        ('grade_failure',dict(grade_failure=True),'Synthetic grading failure'),
        ('archive_failure',dict(archive_failure=True),'Synthetic archive failure'),
        ('late_public_lock',dict(bad_lock=True),'Public lock must precede scoring')]
    rows=[];suite=LifecycleTests()
    for name,options,expected in cases:
        folder=ROOT/name;folder.mkdir()
        error=None
        try:suite.execute(folder,**options)
        except Exception as exc:error=str(exc)
        assert error is None if expected is None else expected in (error or ''),(name,error)
        cleanup=json.loads((folder/'CLEANUP.json').read_text());assert cleanup['resource_cleanup_passed']
        scores=list(folder.rglob('SYNTHETIC_SCORE.json'));assert len(scores)==(2 if expected is None else 0)
        with sqlite3.connect(folder/'luna.sqlite') as db:
            states=dict(db.execute('SELECT state,COUNT(*) FROM calls GROUP BY state'))
            risk=db.execute("SELECT state,reserved_tokens,reserved_usd FROM calls WHERE id='background-settlement'").fetchone()
        if name=='unknown':assert risk==('unknown',1178000,.306)
        if name=='missing_usage':assert risk==('known_missing_usage',1178000,.306)
        rows.append(dict(name=name,expected_error=expected,observed_error=error,passed=True,
            synthetic_score_callbacks=len(scores),resource_cleanup_passed=True,fixture_ledger_states=states))
    files={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest()
        for f in sorted(ROOT.rglob('*')) if f.is_file()}
    out=dict(utc=datetime.now(timezone.utc).isoformat(),passed=True,real_model_http=0,real_vm_starts=0,
        real_native_scores=0,original_actor_verifier_loops_used=True,vm_and_grader_are_simulated=True,
        original_frozen_live_controller_not_modified=True,source=str(HERE),runtime=str(ROOT),scenarios=rows,files=files)
    with (HERE/'OFFLINE_ACCEPTANCE.json').open('x') as f:json.dump(out,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in out.items() if k!='files'},ensure_ascii=False))


if __name__=='__main__':main()

"""Final read-only phase/ledger audit. Never inspect a running phase's scores."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from . import budget

BASE = budget.RUNTIME.parent
ROOT = Path(__file__).resolve().parent.parent


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    state = read(budget.RUNTIME / 'STATE.json')
    close = read(budget.RUNTIME / 'CLOSEOUT.json')
    if state['stage'] not in ('complete', 'stopped_requires_review'):
        raise RuntimeError('Cycle has not ended; do not read comparative scores')
    if close.get('manager_still_running') or close.get('containers', {}).get('leases'):
        raise RuntimeError('Own resources are not settled')
    plan = read(budget.PLAN_FILE)
    phases, hashes = {}, {}
    for name in ('opus-vercal1', 'opus-vercal2', 'opus-screen3', 'opus-expvalue1', 'opus-expvalue2'):
        out = BASE / name
        if not out.exists():
            phases[name] = dict(started=False)
            continue
        if not (out / 'PUBLIC_LOCK.json').exists():
            raise RuntimeError('Started phase lacks its public commitment: ' + name)
        report = read(out / 'REPORT.json')
        hashes[str(out / 'PUBLIC_LOCK.json')] = sha(out / 'PUBLIC_LOCK.json')
        hashes[str(out / 'REPORT.json')] = sha(out / 'REPORT.json')
        lock = read(out / 'PUBLIC_LOCK.json')
        for rel, expected in lock.get('position_locks', {}).items():
            if sha(out / rel) != expected:
                raise RuntimeError('Position lock differs from phase commitment')
        phases[name] = dict(started=True, report=report)
    patterns = [re.compile(value) for value in plan['run_patterns'].values()]
    with sqlite3.connect(budget.LEDGER_FILE.as_uri() + '?mode=ro', uri=True) as db:
        records = db.execute(
            'SELECT run_id,state,COUNT(*),SUM(actual_tokens),SUM(estimated_usd),'
            'SUM(CASE WHEN actual_tokens IS NULL THEN reserved_tokens ELSE 0 END),'
            'SUM(CASE WHEN estimated_usd IS NULL THEN reserved_usd ELSE 0 END) '
            'FROM calls GROUP BY run_id,state').fetchall()
    ledger = [dict(run=name, state=kind, requests=count, known_tokens=tokens,
                   known_model_estimate_usd=usd, risk_tokens=risk_tokens, risk_usd=risk_usd)
              for name, kind, count, tokens, usd, risk_tokens, risk_usd in records
              if any(pattern.fullmatch(name) for pattern in patterns)]
    if any(row['state'] == 'pending' for row in ledger):
        raise RuntimeError('Request still pending; preserve its risk and reconcile before final audit')
    screen = phases.get('opus-screen3', {})
    screen_match = None
    if screen.get('report', {}).get('totals'):
        total = screen['report']['totals']
        actual = [row for row in ledger if row['run'] == 'opus-screen3']
        screen_match = (sum(row['requests'] for row in actual) == total['requests']
                        and sum(row['known_tokens'] or 0 for row in actual) == total['tokens'])
        if not screen_match:
            raise RuntimeError('Screen ledger and report differ')
    freezes = {}
    for name in ('shared_nrp_v1_36', 'verifier_calibration_20261101', 'rsi_share_v20',
                 'nonsecurity_screen3_20261101', 'experience_value_20261101', 'rsi_share_v21'):
        path = ROOT / name / 'FREEZE.json'
        if not path.exists():
            continue
        frozen = read(path)['files']
        changed = [name for name, value in frozen.items()
                   if sha(Path(name)) != (value.get('sha256') if isinstance(value, dict) else value)]
        freezes[name] = dict(files=len(frozen), changed=changed)
        if changed:
            raise RuntimeError('Frozen input changed: ' + name)
    result = dict(utc=datetime.now(timezone.utc).isoformat(), state=state, closeout=close,
                  phases=phases, ledger=ledger, budget_usage=budget.snapshot(),
                  screen_ledger_match=screen_match, freezes=freezes, source_sha256=hashes,
                  cash_note=plan['cash_note'],
                  accounting_note='Reused source attribution is not added again to all-cycle cash.')
    target = budget.RUNTIME / 'FINAL_AUDIT.json'
    with target.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(dict(audit=str(target), ledger=ledger, freezes=freezes), ensure_ascii=False))


if __name__ == '__main__':
    main()

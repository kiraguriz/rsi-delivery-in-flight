"""Read-only cumulative guard; per-run CPA reservations remain atomic upstream."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import time

HERE = Path(__file__).resolve().parent
PLAN_FILE = HERE / 'PLAN.json'
RUNTIME = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/experiment-optimization-20261101')
WORK_START_FILE = RUNTIME / 'WORK_START.json'
WORK_START = WORK_START_FILE
LEDGER_FILE = Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3')


class CycleBudgetError(RuntimeError):
    pass


def snapshot():
    plan = json.loads(PLAN_FILE.read_text())
    patterns = {phase: re.compile(pattern) for phase, pattern in plan['run_patterns'].items()}
    phases = {phase: dict(requests=0, tokens=0, usd=0.0, unresolved=0, runs=[])
              for phase in patterns}
    with sqlite3.connect(LEDGER_FILE.as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute(
            "SELECT run_id,COUNT(*),COALESCE(SUM(COALESCE(actual_tokens,reserved_tokens)),0),"
            "COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0),"
            "SUM(CASE WHEN state IN ('unknown','known_missing_usage') THEN 1 ELSE 0 END) "
            "FROM calls WHERE run_id LIKE 'opus-vercal%' OR run_id LIKE 'opus-screen3%' "
            "OR run_id LIKE 'opus-expvalue%' GROUP BY run_id").fetchall()
    for name, count, tokens, usd, unresolved in rows:
        for phase, pattern in patterns.items():
            if pattern.fullmatch(name):
                totals = phases[phase]
                totals['requests'] += count
                totals['tokens'] += tokens
                totals['usd'] += usd
                totals['unresolved'] += unresolved
                totals['runs'].append(name)
                break
    total = {key: sum(phase[key] for phase in phases.values())
             for key in ('requests', 'tokens', 'usd', 'unresolved')}
    return dict(phases=phases, total=total)


def begin():
    plan = json.loads(PLAN_FILE.read_text())
    if WORK_START_FILE.exists():
        raise CycleBudgetError('Original cycle origin already exists; never reset it')
    if snapshot()['total']['requests']:
        raise CycleBudgetError('Run namespace already consumed; preserve its records')
    origin = time.time()
    record = dict(utc=datetime.now(timezone.utc).isoformat(), origin=origin,
                  work_deadline=origin + plan['work_seconds'],
                  cleanup_deadline=origin + plan['work_seconds'] + plan['cleanup_seconds'])
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with WORK_START_FILE.open('x') as stream:
        json.dump(record, stream, indent=2)
        stream.write('\n')
    return record


def guard():
    plan = json.loads(PLAN_FILE.read_text())
    if not WORK_START_FILE.exists():
        raise CycleBudgetError('Cycle origin must be fixed before any real call')
    start = json.loads(WORK_START_FILE.read_text())
    if time.time() >= start['work_deadline'] or (RUNTIME / 'STOP_REQUEST.json').exists():
        raise CycleBudgetError('Original cycle work deadline or stop reached')
    run = os.environ.get('SHARED_NRP_RUN_ID', '')
    phase = next((key for key, pattern in plan['run_patterns'].items()
                  if re.fullmatch(pattern, run)), None)
    if phase is None:
        raise CycleBudgetError('A registered cycle run identity is required')
    usage = snapshot()
    if usage['total']['unresolved']:
        raise CycleBudgetError('Unknown/missing usage retained; stop new cycle calls')
    for actual, limits in ((usage['total'], plan['global_limits']),
                           (usage['phases'][phase], plan['phase_limits'][phase])):
        if (actual['requests'] >= limits['max_requests']
                or actual['tokens'] >= limits['max_tokens']
                or actual['usd'] >= limits['budget_usd'] - 1e-9):
            raise CycleBudgetError('Cumulative cycle/phase limit reached; do not reset on repair')


if __name__ == '__main__':
    print(json.dumps(begin(), sort_keys=True))

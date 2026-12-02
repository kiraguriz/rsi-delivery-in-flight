"""Operator-side phase allocation before signed enrollment; no budget resets."""
import importlib
import json
from pathlib import Path
import re

from . import budget


def validate_allocation(approval, plan, usage):
    name = approval['run_id']
    phase = next((key for key, pattern in plan['run_patterns'].items()
                  if re.fullmatch(pattern, name)), None)
    if phase is None or usage['total']['unresolved']:
        raise RuntimeError('Unknown run identity or unsettled unknown outcome')
    if name in usage['phases'][phase]['runs']:
        raise RuntimeError('A consumed run ID cannot be enrolled again')
    requested = approval['cpa_limits']
    for previous, limits in ((usage['phases'][phase], plan['phase_limits'][phase]),
                             (usage['total'], plan['global_limits'])):
        for used_key, limit_key in (('usd', 'budget_usd'), ('requests', 'max_requests'),
                                   ('tokens', 'max_tokens')):
            if previous[used_key] + requested[limit_key] > limits[limit_key] + 1e-9:
                raise RuntimeError('New run allocation exceeds remaining cumulative phase/cycle budget')
    return phase


def enroll(approval_path):
    approval_path = Path(approval_path).resolve()
    approval = json.loads(approval_path.read_text())
    plan = json.loads(budget.PLAN_FILE.read_text())
    usage = budget.snapshot()
    phase = validate_allocation(approval, plan, usage)
    core = importlib.import_module(plan['core'] + '.common')
    status = json.loads((core.RUNTIME / 'STATUS.json').read_text())
    if status['stage'] not in ('running', 'ready_waiting_for_authorized_run', 'enabled_idle') or any(run.get('state') in ('running', 'registered')
                                         for run in status.get('runs', {}).values()):
        raise RuntimeError('Previous real phase must settle before new enrollment')
    with budget.sqlite3.connect(budget.LEDGER_FILE.as_uri() + '?mode=ro', uri=True) as db:
        unsettled = db.execute(
            "SELECT run_id FROM calls WHERE state IN ('pending','unknown','known_missing_usage') "
            "AND (run_id LIKE 'opus-vercal%' OR run_id LIKE 'opus-screen3%' "
            "OR run_id LIKE 'opus-expvalue%')").fetchall()
    if any(re.fullmatch(pattern, name) for name, in unsettled
           for pattern in plan['run_patterns'].values()):
        raise RuntimeError('Previous cycle request has not settled; never replay it')
    registration = importlib.import_module(plan['core'] + '.registration')
    packet = registration.enroll(core.HERE / 'ACTIVATION.json', approval_path)
    receipt = dict(phase=phase, run_id=approval['run_id'], previous_usage=usage,
                   allocated_limits=approval['cpa_limits'], packet_path=str(packet))
    with (budget.RUNTIME / ('ADMISSION_' + approval['run_id'] + '.json')).open('x') as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return packet


if __name__ == '__main__':
    import sys
    print(enroll(sys.argv[1]))

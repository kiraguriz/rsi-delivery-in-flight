"""Independent run-only watchdog, using public metadata and exact-session IPC.

No model requests, score reads, container operations or process termination.
The bounded coordinator owns shutdown; the Actor transport owns cancellation.
"""
import argparse
import json
import math
import os
import time
from pathlib import Path

from rsiagent_return_v3.records import claim, save, utc
from .budget import LIMITS
from .protocol import RUN_ID, BUDGET_PATH, OUTPUT


def inspect(state, *, now, session, output, core_status=None):
    """Pure policy decision; all clocks derive from the durable origin."""
    if not isinstance(state, dict) or state.get('schema') != 'skill-stream12-budget/1':
        raise ValueError('Missing exact campaign budget schema')
    if state.get('limits') != LIMITS:
        raise ValueError('Campaign limits changed')
    if core_status and core_status.get('session_id') != session:
        raise ValueError('Different coordinator session')
    if core_status and core_status.get('stage') in ('closed', 'closed_before_activation', 'stopped_requires_review') and core_status.get('finished_utc'):
        return dict(stage='closed', request_stop=False, reason=None)
    origin = state.get('origin')
    if origin is None:
        return dict(stage='prepared', request_stop=False, reason=None)
    if type(origin) not in (int, float) or not math.isfinite(origin) or origin > now + 1:
        raise ValueError('Invalid budget origin')
    elapsed = now - origin
    reason = None
    if state.get('halted'):
        reason = 'multitask_budget_halted'
    if not state.get('preflight_finished') and elapsed >= LIMITS['preflight_seconds']:
        reason = reason or 'multitask_preflight_deadline'
    if elapsed >= LIMITS['work_seconds']:
        reason = reason or 'multitask_work_deadline'
    groups = state.get('groups', {})
    active = [(gid, g) for gid, g in groups.items() if not g.get('finished')]
    if len(active) > 1 or len(groups) > LIMITS['max_groups']:
        reason = reason or 'multitask_group_admission_violation'
    pending = [t for t in state.get('tickets', {}).values() if t.get('generation') and
        t.get('state')=='pending']
    for gid, group in active:
        group_elapsed = now - group['origin']
        if group_elapsed >= LIMITS['group_seconds']:
            reason = reason or 'multitask_group_deadline'
    if state.get('http_attempts', 0) > LIMITS['max_http_attempts'] or state.get('model_attempts', 0) > LIMITS['max_model_attempts']:
        reason = reason or 'multitask_attempt_ceiling_exceeded'
    risk=[t for t in state.get('tickets',{}).values() if t.get('generation') and t.get('state') in ('pending','known_terminal_unmetered')]
    tokens = state.get('actual_tokens', 0) + sum(t['tokens'] for t in risk)
    cost = state.get('actual_cash_usd', 0) + sum(t['cash'] for t in risk)
    if not math.isfinite(tokens) or not math.isfinite(cost) or min(tokens, cost) < 0:
        raise ValueError('Invalid budget accounting totals')
    if tokens > LIMITS['max_tokens'] or (LIMITS['max_cash_usd'] is not None and cost > LIMITS['max_cash_usd']):
        reason = reason or 'multitask_financial_ceiling_exceeded'
    final = elapsed >= LIMITS['work_seconds'] + LIMITS['closeout_seconds']
    return dict(stage='closeout_deadline' if final else 'stopping' if reason else 'working',
        elapsed=elapsed, work_deadline=origin + LIMITS['work_seconds'],
        closeout_deadline=origin + LIMITS['work_seconds'] + LIMITS['closeout_seconds'],
        request_stop=bool(reason), reason=reason,
        active_groups=[gid for gid, _ in active], pending_generation=len(pending),
        token_risk=tokens, model_cash_risk=cost,known_terminal_unmetered=sum(t.get('state')=='known_terminal_unmetered' for t in risk))


def stop_file(path, *, session, reason):
    record = dict(schema='skill-multitask-watch-stop/1', session_id=session,
        run_id=RUN_ID, reason=reason, utc=utc(), do_not_start_new_requests=True)
    try:
        claim(path, record)
    except FileExistsError:
        previous = json.loads(Path(path).read_text())
        if (previous.get('session_id'), previous.get('run_id')) != (session, RUN_ID):
            raise RuntimeError('Refuse to overwrite another session stop')


def read(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Watch target cannot be a symlink')
    return json.loads(path.read_text())


def run(config):
    cfg = read(config)
    session = cfg['session_id']
    runtime = Path(cfg['runtime'])
    if cfg.get('multitask_budget_path') != str(BUDGET_PATH):
        raise ValueError('Coordinator must bind the same budget path')
    OUTPUT.mkdir(parents=True, exist_ok=True)
    ready = dict(schema='skill-multitask-watch/1', utc=utc(), pid=os.getpid(),
        session_id=session, run_id=RUN_ID, budget_path=str(BUDGET_PATH),
        coordinator_config=str(Path(config).resolve()))
    claim(OUTPUT/'WATCH_READY.json', ready)
    failures = 0
    while True:
        try:
            status = read(runtime/'STATUS.json') if (runtime/'STATUS.json').exists() else None
            row = inspect(read(BUDGET_PATH), now=time.time(), session=session,
                output=OUTPUT, core_status=status)
            failures = 0
        except (OSError, ValueError, KeyError, TypeError) as exc:
            failures += 1
            row = dict(stage='unreadable', request_stop=failures >= 3,
                reason='multitask_watch_unreadable', error=type(exc).__name__,
                consecutive_read_failures=failures)
        if row['request_stop']:
            stop_file(OUTPUT/'COORDINATOR_STOP_REQUEST.json', session=session, reason=row['reason'])
            stop_file(runtime/'BOUNDED_STOP_REQUEST.json', session=session, reason=row['reason'])
        save(OUTPUT/'WATCH_HEARTBEAT.json', dict(ready, utc=utc(), **row))
        if row['stage'] in ('closed', 'closeout_deadline'):
            claim(OUTPUT/'WATCH_EXIT.json', dict(ready, utc=utc(), **row))
            return 0 if row['stage'] == 'closed' else 1
        time.sleep(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    raise SystemExit(run(parser.parse_args().config))

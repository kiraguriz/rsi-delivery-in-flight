"""Replay immutable screening verdicts. Only an ended, publicly sealed group can be scored."""
from dataclasses import dataclass
import json
import subprocess
import sys

from . import budget, images, launch, plan, records
from rsi_bline_v2_20261118.analyze import native_score

RESULTS = plan.HERE / 'results'
LATE_ENVIRONMENT = plan.HERE / 'LATE_ENVIRONMENT.json'
# Structural symptoms alone never establish an infrastructure cause.
INFRA = {'host_vm_restart': ('host reboot', 'vm reboot', 'vm restart', 'virtual machine restarted', 'host restarted'),
         'provider_outage': ('proxy unavailable for entire leg', 'endpoint unavailable for entire leg'),
         'docker_daemon': ('cannot connect to the docker daemon', 'error response from daemon: daemon',
                           'docker daemon unavailable'),
         'ledger': ('database is locked', 'database disk image is malformed', 'sqlite3.operationalerror'),
         'host_disk': ('no space left on device',),
         'driver': ('driver exception', 'driver invariant failed')}
TASK_STOP = ('task container oom', 'task container killed', 'task container was killed',
             'task container was oomkilled', 'task container ran out of memory',
             'download failed')


SCREEN_RULINGS = plan.HERE / 'SCREEN_RULINGS.json'


def ruling(cell):
    """Claude's committed ruling for a group whose public record names no single cause (design: undetermined -> Claude)."""
    if not SCREEN_RULINGS.exists():
        return None
    found = [r for r in records.committed(SCREEN_RULINGS)['rulings'] if r['cell'] == cell]
    if len(found) > 1 or found and found[0]['category'] not in ('task', 'infra'):
        raise ValueError(f'{cell}: invalid screen ruling')
    return found[0] if found else None


def late_environment():
    """Tasks found after stage 0 to score 0 even when done (LATE_ENVIRONMENT.json): no second pass for them."""
    if not LATE_ENVIRONMENT.exists():
        return frozenset()
    return frozenset(t['short'] for t in records.committed(LATE_ENVIRONMENT)['tasks'])


def classify(review):
    process = review['processes'][-1]
    if len(review['groups']) > 1:
        raise ValueError('Screen cell has more than one group')
    group = (review['groups'] or [{}])[0]
    reasons = list(group.get('reasons', ['group did not start']))
    preflight = (process.get('preflight_fault') or {}).get('kind')
    pressure = process.get('pressure')  # collect exposes only hard stops here.
    stop_evidence = [s for s in (process.get('failure'), process.get('abandoned_reason')) if s]
    failure = process.get('failure')
    failure_type = process.get('failure_type')
    if isinstance(failure, dict):
        failure_type = failure.get('type', failure_type)
    budget_stop = (process.get('stop_reason') or process.get('not_started') or failure_type == 'BudgetError'
                   or isinstance(failure, str) and failure.partition(':')[0] == 'BudgetError')
    stopped = bool(stop_evidence or process.get('failure_type') or process.get('abandoned') or
                   pressure or preflight or budget_stop)
    if not reasons and not stopped:
        return 'clean', []
    if preflight == 'false_positive':
        return 'task', ['环境不过', *reasons]
    if budget_stop:
        hits = current_shortfalls(review['cell_id'])
        return ('limit' if hits else 'task'), [*hits, process.get('stop_reason') or 'group budget stop',
                                               *stop_evidence, *reasons]
    if preflight == 'retryable':
        retries = sum((p.get('preflight_fault') or {}).get('kind') == 'retryable'
                      for p in review['processes'][:-1])
        if retries < plan.PREFLIGHT_RESTARTS:
            raise RuntimeError('Preflight restart pending; preserve the scene')

    cause = ' '.join(str(s).lower() for s in stop_evidence)
    infra = {key for key, markers in INFRA.items() if any(m in cause for m in markers)}
    reported = set(process.get('infrastructure_faults', []))
    infra.update(reported & {'ledger', 'driver', 'host_disk'})
    task = [m for m in TASK_STOP if m in cause]
    if pressure and (group.get('group') in (process.get('pressure_groups') or []) or
                     pressure.startswith('owned_task')):
        task.append(pressure)
    # A daemon warning can explain an otherwise unattributed stop. An explicit
    # stopping cause (including an explicit daemon failure) takes precedence.
    if stopped and not task and 'docker_daemon' in reported:
        infra.add('docker_daemon')
    if stopped:
        if infra and not task:
            return 'infra', [*sorted(infra), *stop_evidence, *reasons]
        if task and not infra:
            return 'task', [*task, *stop_evidence, *reasons]
        if preflight == 'retryable':
            if infra:
                return 'infra', [*sorted(infra), *stop_evidence, *reasons]
            return 'task', ['环境不过', *stop_evidence, *reasons]
    elif 'host_disk' in reported and not any(
            f in ('task container OOM', 'external download failed')
            for r in review.get('rows', []) for f in r.get('position_faults', [])) and any(
            f.startswith('docker interruption') for r in review.get('rows', []) for f in r.get('position_faults', [])):
        # A position fault of the task's own alongside it is left for Claude (design: both sides -> stop).
        # The leg ran to its end, but the host volume filled and Docker could not commit or export a container.
        return 'infra', ['host_disk', *reasons]
    elif not reported and not infra:
        faults = {fault for row in review.get('rows', [])
                  if not (row.get('started') and row.get('ended') and row.get('end_epoch') is not None)
                  for fault in row.get('position_faults', [])}
        task = sorted(faults & {'task container OOM', 'external download failed'})
        position_infra = any(marker in fault.lower() for fault in faults
                             for markers in INFRA.values() for marker in markers)
        if task and not position_infra:
            return 'task', [*task, *reasons]
    decided = ruling(review.get('cell_id'))
    if decided is not None:
        # Only reached when the rules above name no single cause.
        return decided['category'], ['Claude ruling (SCREEN_RULINGS.json)', *stop_evidence, *reasons]
    raise RuntimeError(f'Unknown public fault; preserve the scene: {stop_evidence}, {reasons}, '
                       f'infrastructure={sorted(reported | infra)}, task={task}')


def gates(public, first, second, seconds, category):
    group = (public['groups'] or [{}])[0]
    ids = {f'b01-sh-a{k}' for k in range(1, 9)}
    paired = (set(first) == set(second) == ids and
              all(type(v) is int and v in (0, 1) for v in [*first.values(), *second.values()]))
    stable = paired and first == second
    hold = group.get('hold') or {}
    # The raw HOLD roster uses the scheduler's registration order. The screening
    # definition also requires a start before the source end and survival to publication.
    peers = [p['id'] for p in group.get('peers', []) if p['start_epoch'] < hold['source_epoch']
             and not p['ended_before_ready'] and p['end_epoch'] is not None]
    if not set(peers) <= set(hold.get('in_flight', [])):
        raise ValueError('Screen peers disagree with HOLD')
    source = first.get(group.get('source_position'))
    process = (next(p for p in public['processes'] if p['process'] == group['process'])
               if group else public['processes'][-1])
    cost = process['cost_by_provider']['haiku']['usd']
    elapsed = group.get('seconds')
    checks = [category == 'clean' and paired, bool(group.get('has_note')) and len(peers) >= 2,
              source == 1, stable, cost is not None and 0 <= cost <= .40 and
              elapsed is not None and 0 <= elapsed <= 2*seconds+600]
    return dict(gates=checks, passed=all(checks), in_flight=len(peers), registered_in_flight=len(hold.get('in_flight', [])),
                wrong_in_flight=sum(first.get(p) == 0 for p in peers),
                source_first=source, stable=stable, haiku_usd=group.get('haiku_usd'), process_haiku_usd=cost, seconds=elapsed,
                first_correct=sum(v == 1 for v in first.values()))


def next_effort(valid):
    if not valid or any(not (r['gates'][0] and r['gates'][3]) for r in valid):
        return 'stop'
    total = sum(r['first_correct'] for r in valid)
    return 'none' if total >= 7*len(valid) else 'medium' if total == 0 else 'stop'


def state(rows, replacements_before=0):
    valid = []
    replaced = replacements_before
    for row in rows:
        category = row['category']
        if category == 'limit':
            return 'partial', 'stop', '撞上上限，没筛完'
        if category == 'task':
            return 'rejected', 'stop', '题自身故障或环境不过'
        if category == 'infra':
            if replaced:
                return 'rejected', next_effort(valid), '顶替次数已用完'
            replaced += 1
            continue
        if category != 'clean':
            raise ValueError('Unknown screening category')
        valid.append(row)
        if not row['passed']:
            return 'rejected', next_effort(valid), '有效组未过五条门槛'
        if len(valid) == 2:
            if sum(r['wrong_in_flight'] for r in valid) >= 2:
                return 'selected', 'stop', '两组过关，在途做错至少两人'
            return 'rejected', next_effort(valid), '在途做错不足两人'
    return 'pending', 'stop', '待第二个有效组' if valid else '待第一个有效组'


@dataclass
class Step:
    cell: str
    pass_number: int
    index: int
    previous: list
    replacements: int


def replay(stage, history, *, cap=False, late=frozenset()):
    rows = stage['tasks']
    if [(r['task'], r['short']) for r in rows] != [(n,s) for n,s,_ in plan.CANDIDATES] or any(
            r['status'] not in ('pass', 'fail') for r in rows):
        raise ValueError('Invalid stage 0 roster')
    points, selected, untested, shifts, spent = [], [], [], {}, {}
    reached = None
    consumed = set()
    first_pending = None
    for turn in (1, 2):
        for q, row in enumerate(rows, 1):
            short = row['short']
            effort = 'low' if turn == 1 else shifts.get(short, 'stop')
            if row['status'] != 'pass' or effort == 'stop' or turn == 2 and short in late:
                continue
            key = dict(task=row['task'], short=short, effort=effort)
            group_rows = []
            previous = spent.get(short, 0)
            while True:
                status, shift, reason = state(group_rows, previous)
                if status != 'pending':
                    if status == 'partial':
                        reached = dict(pass_number=turn, index=q)
                    break
                cell = f'gs-{effort}-{short}-{len(group_rows)+1}'
                if cell not in history:
                    if reached is None and len(selected) < 3:
                        first_pending = Step(cell, turn, q, group_rows, previous)
                        if not cap:
                            if set(history) != consumed:
                                raise ValueError('Out-of-order screening verdict')
                            return first_pending
                        reached = dict(pass_number=turn, index=q)
                    if not group_rows:
                        untested.append(key)
                    reason = '撞上上限' if reached else '已入选三个'
                    status = 'partial' if group_rows else 'unscreened'
                    break
                if reached or len(selected) >= 3:
                    raise ValueError('Verdict after screening stopped')
                verdict = history[cell]
                if verdict['cell'] != cell:
                    raise ValueError('Verdict identity differs')
                consumed.add(cell)
                group_rows.append(verdict)
            if group_rows:
                points.append(dict(**key, status=status, reason=reason, groups=group_rows))
            if status == 'selected':
                selected.append(key)
            if turn == 1:
                shifts[short] = shift
            spent[short] = previous + sum(v['category'] == 'infra' for v in group_rows)
    if set(history) != consumed:
        raise ValueError('Orphan screening verdict')
    return dict(schema='rsi-hline/1-selection', points=points, selected=selected, unscreened=untested,
                stage0_failed=[r['task'] for r in rows if r['status'] == 'fail'], open_formal=len(selected)>=2,
                late_environment_failed=[r['task'] for r in rows if r['short'] in late],
                limit=reached, M=len(points), K=len(selected), X=sum(r['status']=='fail' for r in rows),
                R=len(untested), P=(reached or {}).get('pass_number'), Q=(reached or {}).get('index'))


def history():
    out = {}
    for path in RESULTS.glob('gs-*/SCREEN_VERDICT.json'):
        value = records.read(path)
        if value['public_sha256'] != records.digest(path.with_name('PUBLIC_REVIEW.json')):
            raise ValueError('Screen review changed')
        out[path.parent.name] = value
    return out


def shortfalls(cell, usage, caps=budget.SCREEN_CAPS):
    limits = budget.CELL_LIMITS[cell]
    # Reserve the whole clock the leg claims (block, admission and final margins, cleanup), so that a group
    # admitted here is never cut short by the screening clock and then read as its own budget stop.
    reserve = dict(hours=(budget.work_seconds(cell) + 1800) / 3600,
                   haiku_usd=4.32, muse_usd=5*budget.MUSE_RESERVE, max_requests=limits['max_requests'],
                   max_tokens=limits['max_tokens'])
    return [k for k in caps if round(usage[k] + reserve[k], 9) > caps[k]]


def current_shortfalls(cell):
    hits = shortfalls(cell, budget.round_use(screening=True))
    return hits + ['round.' + k for k in shortfalls(cell, budget.round_use(), budget.ROUND_CAPS)]


def verdict(step, public, score=native_score, data=None):
    category, reasons = classify(public)
    expected = {f'b01-sh-a{i}' for i in range(1, 9)}
    if (public['cell_id'] != step.cell or public.get('scores_read') is not False
            or not public.get('reviewer_comment') or not all(p['terminal'] or p['abandoned'] for p in public['processes'])):
        raise ValueError('Expected sealed public screen of the requested cell')
    processes = {p['process'] for p in public['processes']}
    if any(r['id'] not in expected or r['process'] not in processes for r in public['rows']):
        raise ValueError('Unexpected screening position')
    first, second = {}, {}
    for r in public['rows']:
        if r['started']:
            if r['id'] in first:
                raise ValueError('Repeated screen attempt')
            first[r['id']] = score(data or budget.OUT_ROOT, r, grading='grading')
            second[r['id']] = score(data or budget.OUT_ROOT, r, grading='grading2')
    value = dict(cell=step.cell, category=category, reasons=reasons,
                 **gates(public, first, second, plan.POINTS[step.cell]['seconds'], category))
    status, shift, reason = state([*step.previous, value], step.replacements)
    started = [r for r in public['rows'] if r['started']]
    value['started_positions'] = [r['id'] for r in started]
    value['missing_first'] = [k for k,v in first.items() if v is None]
    value['missing_second'] = [k for k,v in second.items() if v is None]
    value['group_cost_usd'] = sum(g.get('total_usd', 0.) for g in public['groups'])
    value['process_costs'] = {p['process']: p.get('cost_by_provider') for p in public['processes']}
    return dict(value, status=status, second_pass=shift if step.pass_number==1 else 'stop', reason=reason)


def line(v):
    checks = ', '.join(f'gate{i} '+('ok' if ok else 'FAIL') for i, ok in enumerate(v['gates'], 1))
    return f"{v['cell']}: {checks} -> {v['status']} ({v['second_pass']})"


def one(step):
    from . import drive, write_lock
    cell = step.cell
    path = RESULTS / cell / 'PUBLIC_REVIEW.json'
    if not path.exists():
        if not (plan.HERE / f'LOCK.{cell}.json').exists():
            write_lock.child(cell, '--cell')
        drive.run_cell(cell, screening=True)
    cmd = [sys.executable, '-B', '-m', __package__+'.review']
    env = launch.environment(cell, 1)
    public = json.loads(subprocess.check_output([*cmd, '--show'], cwd=plan.HERE.parent, env=env))
    category, _ = classify(public)
    if not path.exists():
        subprocess.run([*cmd, '--lock', '--out', str(path.parent), '--comment', '公开故障分类 '+category],
                       cwd=plan.HERE.parent, env=env, check=True, stdout=subprocess.DEVNULL)
    sealed = records.read(path)
    if any(sealed.get(k) != v for k, v in public.items()):
        raise ValueError('Screen review differs from current public evidence')
    result = verdict(step, sealed)
    records.once(path.with_name('SCREEN_VERDICT.json'), dict(result, public_sha256=records.digest(path)))
    print(line(result), flush=True)


class ScreenLimit(RuntimeError):
    pass


def main():
    stage = records.committed(plan.STAGE0)
    late = late_environment()
    with records.exclusive(RESULTS):
        while not plan.SELECTION.exists():
            known = history()
            step = replay(stage, known, late=late)
            if isinstance(step, Step):
                # Recover a completed group even when the clock has since expired.
                hits = []
                if not plan.runs(step.cell, budget.OUT_ROOT):
                    hits = current_shortfalls(step.cell)
                if not hits:
                    try:
                        one(step)
                    except ScreenLimit as exc:
                        hits = [str(exc)]
                    else:
                        continue
                selection = replay(stage, known, cap=True, late=late)
                selection['limits_hit'] = hits
            else:
                selection = step
            records.once(plan.SELECTION, dict(selection, stage0_sha256=records.digest(plan.STAGE0)))
        images.cleanup(records.read(plan.SELECTION))


if __name__ == '__main__':
    plan.check_environment()
    main()

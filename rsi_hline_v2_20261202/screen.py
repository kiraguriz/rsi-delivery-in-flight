"""Replay immutable screening verdicts. Only an ended, publicly sealed group can be scored."""
from dataclasses import dataclass
import hashlib
import json
import subprocess
import time
from pathlib import Path
import sys

from . import budget, evidence, images, launch, plan, records, screen_clock, stage0
from rsi_bline_v2_20261118.analyze import native_score

RESULTS = plan.HERE / 'results'
# Structural symptoms alone never establish an infrastructure cause.
INFRA = {'host_vm_restart': ('host reboot', 'vm reboot', 'vm restart', 'virtual machine restarted', 'host restarted'),
         'provider_outage': ('proxy unavailable for entire leg', 'endpoint unavailable for entire leg'),
         'docker_daemon': ('cannot connect to the docker daemon', 'error response from daemon: daemon',
                           'docker daemon unavailable'),
         'ledger': ('database is locked', 'database disk image is malformed', 'sqlite3.operationalerror'),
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
    if not found:
        return None
    row = found[0]
    folder = RESULTS / cell
    scene = folder / 'FAULT_SCENE.json'
    committed_at = ruling_time(SCREEN_RULINGS, row)
    marker = folder / 'SCORES_READ.json'
    before = records.read(marker)['epoch'] if marker.exists() else time.time()
    if (row.get('scene_sha256') != records.digest(scene) or not records.read(scene)['files']
            or not records.read(scene)['epoch'] <= row['epoch'] <= before
            or not int(row['epoch']) <= committed_at <= before or not row.get('reason')):
        raise ValueError('Ruling lacks matching evidence or predates neither score access nor its marker')
    return row


def ruling_time(path, row):
    # Walk the current first-parent history to the introduction of this exact row.
    git = ['git', '-C', str(path.parent)]
    commits = subprocess.check_output([*git, 'log', '--first-parent', '--format=%H %ct', '--', path.name], text=True)
    introduced = None
    for entry in commits.splitlines():
        sha, stamp = entry.split()
        content = subprocess.check_output([*git, 'show', f'{sha}:./{path.name}'], text=True)
        if row not in json.loads(content)['rulings']:
            break
        introduced = int(stamp)
    if introduced is None:
        raise ValueError('Ruling has no matching committed entry')
    return introduced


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
    budget_stop = (process.get('admission_refusal') or process.get('stop_reason') or process.get('not_started') or failure_type == 'BudgetError'
                   or isinstance(failure, str) and failure.partition(':')[0] == 'BudgetError')
    stopped = bool(stop_evidence or process.get('failure_type') or process.get('abandoned') or
                   pressure or preflight or budget_stop)
    if not reasons and not stopped:
        return 'clean', []
    if preflight == 'false_positive':
        return 'task', ['late_self_check_failed', *reasons]
    if budget_stop:
        refusal = process.get('admission_refusal') or {}
        level = refusal.get('level')
        if (level not in ('group', 'process', 'screen', 'round', 'ledger_hard_cap', 'deadline', 'shared_lanes')
                or refusal.get('ledger') not in ('muse', 'haiku', 'combined')
                or refusal.get('item') not in ('requests', 'tokens', 'usd', 'lanes', 'clock')
                or level == 'shared_lanes' and refusal.get('item') != 'lanes'):
            raise RuntimeError('Missing or unknown admission refusal; preserve the scene')
        if level == 'shared_lanes':
            return unknown_fault(review, [refusal, *stop_evidence], reasons)
        return ('task' if level in ('group', 'process') else 'limit'), [refusal, *stop_evidence, *reasons]
    if group.get('audit_error'):
        return 'task', reasons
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
    position_faults = {f for r in review.get('rows', []) for f in r.get('position_faults', [])}
    causal_faults = position_faults if infra or reported or stopped else {
        f for r in review.get('rows', []) if not (r.get('ended') and r.get('end_epoch') is not None)
        for f in r.get('position_faults', [])}
    task.extend(sorted(causal_faults & {'task container OOM', 'external download failed'}))
    if task:
        return 'task', [*task, *sorted(infra), *stop_evidence, *reasons]
    if stopped:
        if infra:
            return 'infra', [*sorted(infra), *stop_evidence, *reasons]
        if preflight == 'retryable':
            return 'task', ['late_self_check_failed', *stop_evidence, *reasons]
    elif 'host_disk' in reported and any(f.startswith('docker interruption') for f in position_faults):
        return 'infra', ['host_disk', *reasons]
    if not stop_evidence and not pressure and not preflight and not process.get('failure_type') and not any(
            f.startswith('docker interruption') for f in causal_faults):
        return 'task', reasons
    return unknown_fault(review, stop_evidence, reasons, reported | infra, task)


def unknown_fault(review, stop_evidence, reasons, infrastructure=(), task=()):
    decided = ruling(review.get('cell_id'))
    if decided is not None:
        # Only reached when the rules above name no single cause.
        return decided['category'], ['Claude ruling (SCREEN_RULINGS.json)', *stop_evidence, *reasons]
    raise RuntimeError(f'Unknown public fault; preserve the scene: {stop_evidence}, {reasons}, '
                       f'infrastructure={sorted(infrastructure)}, task={list(task)}')


def gates(public, first, second, seconds, category):
    group = (public['groups'] or [{}])[0]
    ids = {f'b01-sh-a{k}' for k in range(1, 9)}
    unknown = {r['id'] for r in public['rows'] if 'INTERRUPTED_UNKNOWN' in r.get('marks', [])
               and not set(r.get('marks', [])) & {'GRADE_FAILED', 'GRADE2_FAILED', 'INTERRUPTED_DOCKER'}}
    missing = {rid for rid in ids if first.get(rid) is None and second.get(rid) is None}
    known = ids - missing
    paired = (set(first) == set(second) == ids and missing == unknown and len(missing) <= 1
              and all(type(scores[rid]) is int and scores[rid] in (0, 1)
                      for rid in known for scores in (first, second)))
    stable = all(type(first.get(rid)) is int and type(second.get(rid)) is int
                 and first[rid] in (0, 1) and first[rid] == second[rid] for rid in known)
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
              source == 1, stable, cost is not None and 0 <= cost <= .55 and
              elapsed is not None and 0 <= elapsed <= 2*seconds+600]
    return dict(gates=checks, passed=all(checks), in_flight=len(peers), registered_in_flight=len(hold.get('in_flight', [])),
                wrong_in_flight=sum(first.get(p) == 0 for p in peers),
                source_first=source, stable=stable, haiku_usd=group.get('haiku_usd'), process_haiku_usd=cost, seconds=elapsed,
                first_correct=sum(v == 1 for v in first.values()))


def next_effort(valid):
    if not valid or any(not (r['gates'][0] and r['gates'][3]) for r in valid):
        return 'stop'
    total = sum(r['first_correct'] for r in valid)
    return 'medium' if total == 0 else 'stop'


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


def replay(stage, history, *, cap=False):
    rows = stage['tasks']
    if [(r['task'], r['short']) for r in rows] != [(n,s) for n,s,_ in plan.CANDIDATES] or any(
            r['status'] not in ('pass', 'fail', 'unchecked') for r in rows):
        raise ValueError('Invalid stage 0 roster')
    points, selected, untested, shifts, spent = [], [], [], {}, {}
    reached = None
    consumed = set()
    first_pending = None
    for turn in (1, 2):
        for q, row in enumerate(rows, 1):
            short = row['short']
            effort = 'low' if turn == 1 else shifts.get(short, 'stop')
            if row['status'] == 'fail' or effort == 'stop':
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
                cell = f'hs-{effort}-{short}-{len(group_rows)+1}'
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
    return dict(schema='rsi-hline/2-selection', points=points, selected=selected, unscreened=untested,
                stage0_failed=[r['task'] for r in rows if r['status'] == 'fail'], open_formal=len(selected)>=2,
                late_self_check_failed=sum('late_self_check_failed' in v.get('reasons', ()) for v in history.values()),
                limit=reached, M=len(points), K=len(selected), X=sum(r['status']=='fail' for r in rows),
                C=sum(r['status'] != 'unchecked' for r in rows),
                U=sum(r['status'] == 'unchecked' and not r.get('environment_started') for r in rows),
                environment_incomplete=[r['short'] for r in rows if r['status'] == 'unchecked' and r.get('environment_started')],
                R=len(untested), P=(reached or {}).get('pass_number'), Q=(reached or {}).get('index'))


def history():
    out = {}
    # Reconstruct each group's preceding attempts and the task's used replacement
    # from verified verdicts. replay() separately enforces global visit order.
    prior = {}
    used = {}
    def order(path):
        cell = path.parent.name
        point = plan.POINTS[cell]
        return (plan.EFFORTS.index(point['effort']), point['short'], int(cell.rsplit('-', 1)[1]))
    for path in sorted(RESULTS.glob('hs-*/SCREEN_VERDICT.json'), key=order):
        cell = path.parent.name
        point = plan.POINTS[cell]
        turn = plan.EFFORTS.index(point['effort']) + 1
        group_rows = prior.setdefault((turn, point['short']), [])
        previous = used.get(point['short'], 0) if turn == 2 else 0
        step = Step(cell, turn, 0, group_rows, previous)
        public = path.with_name('PUBLIC_REVIEW.json')
        sealed = records.read(public)
        evidence.verify_inputs(sealed, budget.OUT_ROOT)
        category, reasons = classify(sealed)
        provenance = reading_decision(public, category, reasons)
        marker = records.read(path.with_name('SCORES_READ.json'))
        if any(marker.get(k) != v for k, v in provenance.items()):
            raise ValueError('Screen reading decision changed')
        value = dict(verdict(step, sealed, classification=(category, reasons)), public_sha256=provenance['public_sha256'])
        if records.value_digest(value) != records.value_digest(records.read(path)):
            raise ValueError(f'{cell}: screening verdict differs from public review and grades')
        if turn == 1 and category == 'infra':
            used[point['short']] = used.get(point['short'], 0) + 1
        group_rows.append(value)
        out[cell] = value
    return out


def shortfalls(cell, usage, caps=budget.SCREEN_CAPS, *, hours=None):
    limits = budget.cell_limits(cell)
    # Reserve the whole clock the leg claims (block, admission and final margins, cleanup), so that a group
    # admitted here is never cut short by the screening clock and then read as its own budget stop.
    reserve = dict(hours=(budget.work_seconds(cell) + 1800) / 3600,
                   haiku_usd=4.32, muse_usd=5*budget.MUSE_RESERVE, max_requests=limits['max_requests'],
                   max_tokens=limits['max_tokens'])
    if hours is not None:
        reserve['hours'] = hours
    return [k for k in caps if round(usage[k] + reserve[k], 9) > caps[k]]


def current_shortfalls(cell):
    hits = shortfalls(cell, budget.round_use(screening=True))
    return hits + ['round.' + k for k in shortfalls(cell, budget.round_use(), budget.ROUND_CAPS)]


def verdict(step, public, score=native_score, data=None, classification=None):
    category, reasons = classification if classification is not None else classify(public)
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


def reading_decision(path, category, reasons):
    ruled = any(str(reason).startswith('Claude ruling') for reason in reasons)
    return dict(public_sha256=records.digest(path), category=category, reasons=reasons,
                ruling_sha256=records.value_digest(ruling(path.parent.name)) if ruled else None)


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
    public_hash = hashlib.sha256(json.dumps(public, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    try:
        category, reasons = classify(public)
    except RuntimeError:
        scene = path.with_name('FAULT_SCENE.json')
        files = {}
        for proc in public['processes']:
            root = budget.OUT_ROOT / proc['process']
            for name in ('FAILURE.json', 'TERMINAL.json', 'PRESSURE.json', 'ABANDONED.json',
                         'PREFLIGHT_FAULT.json', 'DOCKER_EVENTS.jsonl', 'SCHEDULE.jsonl',
                         'transport/ADMISSION_REFUSAL.json', 'STORAGE_FAULT.json'):
                if (root / name).is_file():
                    files[str(Path(root.name) / name)] = records.digest(root / name)
        if not scene.exists():
            records.once(scene, dict(epoch=time.time(), files=files, public_sha256=public_hash))
        raise
    scene = path.with_name('FAULT_SCENE.json')
    if scene.exists():
        frozen = records.read(scene)
        if frozen['public_sha256'] != public_hash:
            raise ValueError('Public fault evidence changed since capture')
        for name, digest in frozen['files'].items():
            if records.digest(budget.OUT_ROOT / name) != digest:
                raise ValueError('Fault evidence changed')
    if not path.exists():
        subprocess.run([*cmd, '--lock', '--out', str(path.parent), '--comment', '公开故障分类 '+category],
                       cwd=plan.HERE.parent, env=env, check=True, stdout=subprocess.DEVNULL)
    sealed = records.read(path)
    if any(sealed.get(k) != v for k, v in public.items()):
        raise ValueError('Screen review differs from current public evidence')
    marker = path.with_name('SCORES_READ.json')
    provenance = reading_decision(path, category, reasons)
    if marker.exists():
        if any(records.read(marker).get(k) != v for k, v in provenance.items()):
            raise ValueError('Screen reading decision changed after score access')
    else:
        records.once(marker, dict(epoch=time.time(), **provenance))
    result = verdict(step, sealed, classification=(category, reasons))
    records.once(path.with_name('SCREEN_VERDICT.json'), dict(result, public_sha256=records.digest(path)))
    print(line(result), flush=True)


class ScreenLimit(RuntimeError):
    pass


def cleanup_excluded(stage, known, final=None):
    done = set()
    for row in stage['tasks']:
        if row['status'] == 'fail':
            done.add(row['short'])
    for cell, verdict in known.items():
        if verdict['status'] == 'rejected' and verdict['second_pass'] == 'stop':
            done.add(plan.POINTS[cell]['short'])
    if final:
        done.update(r['short'] for r in stage['tasks'])
        done.difference_update(r['short'] for r in final['selected'])
    existing = [(row['short'], images.directory(row['short'])/'IMAGE.json') for row in stage['tasks']]
    protect = [records.read(path) for short, path in existing if short not in done and path.exists()]
    for short, path in existing:
        if short in done and path.exists() and not path.with_name('IMAGE_CLEANUP.json').exists():
            with screen_clock.measure(budget.OUT_ROOT, 'cleanup ' + short):
                images.cleanup(short, protect)


def main():
    from . import judgment
    frozen = records.committed(plan.STAGE0)
    records.verify_sources()
    if frozen != json.loads(json.dumps(stage0.lock(frozen))):
        raise ValueError('Frozen screen protocol differs')
    auth = records.committed(plan.HERE/'AUTHORIZATION.screen.json')
    records.check_binding(auth, 'screen', plan.STAGE0)
    start = time.time()
    remaining, level = budget.screen_hours_left(budget.round_use(screening=True), budget.round_use())
    with records.exclusive(RESULTS), screen_clock.deadline_scope(start + remaining*3600, level), \
            screen_clock.measure(budget.OUT_ROOT, 'screen driver'):
        while not plan.SELECTION.exists():
            known = history()
            stage = stage0.snapshot(frozen)
            try:
                cleanup_excluded(stage, known)
            except screen_clock.Expired:
                selection = replay(stage, known, cap=True)
                selection['limits_hit'] = ['hours']
                break
            step = replay(stage, known)
            if isinstance(step, Step):
                hits = []
                if not plan.runs(step.cell, budget.OUT_ROOT):
                    hits = current_shortfalls(step.cell)
                if not hits:
                    row = stage['tasks'][step.index-1]
                    if row['status'] == 'unchecked':
                        try:
                            with screen_clock.measure(budget.OUT_ROOT, 'environment ' + row['short']):
                                stage0.ensure(row)
                        except screen_clock.Expired:
                            stage = stage0.snapshot(frozen)
                            hits = ['hours']
                        else:
                            continue
                    else:
                        try:
                            one(step)
                        except ScreenLimit as exc:
                            hits = [str(exc)]
                        else:
                            continue
                selection = replay(stage, known, cap=True)
                selection['limits_hit'] = hits
            else:
                selection = step
            break
        if not plan.SELECTION.exists():
            records.once(plan.SELECTION, dict(selection, cannot_infer=judgment.CANNOT_INFER, stage0_sha256=records.digest(plan.STAGE0),
                environment={r['short']: records.digest(images.directory(r['short'])/'ENVIRONMENT.json')
                             for r in stage['tasks'] if r['status'] != 'unchecked'}))
        try:
            cleanup_excluded(stage0.snapshot(frozen), history(), records.read(plan.SELECTION))
        except screen_clock.Expired:
            print('Screen deadline reached; remaining image cleanup deferred', flush=True)



if __name__ == '__main__':
    plan.check_environment()
    main()

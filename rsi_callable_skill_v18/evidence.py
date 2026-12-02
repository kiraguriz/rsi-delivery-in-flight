"""Public host receipts and block descriptions; no private transcript analysis."""
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from .artifacts import digest
from .protocol import groups, ARMS
from .library import wire_notice_proof


def read(path):
    return json.loads(Path(path).read_text())


def notice_received(roots, notice):
    """Host-verified Actor boundary plus the actual known target request receipt."""
    request_id = notice.get('request_id')
    if (notice.get('actor_system_verified') is not True or not isinstance(request_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]+', request_id)):
        return False
    matches = [root/'requests'/request_id for root in roots
               if (root/'requests'/request_id/'REQUEST.json').exists()]
    if not matches:
        return False
    identities = []
    for path in matches:
        if not (path/'OUTCOME.json').exists():
            return False
        request, outcome = read(path/'REQUEST.json'), read(path/'OUTCOME.json')
        catalog=notice.get('notice_payload')
        if not isinstance(catalog,dict):return False
        proof=wire_notice_proof(request.get('body'),catalog)
        if proof is None or any(notice.get(k)!=proof[k] for k in ('wire_notice_sha256','wire_current_sha256')):return False
        if catalog.get('revision')!=notice.get('revision') or [x.get('version') for x in catalog.get('items',[])]!=notice.get('peer_versions'):return False
        identities.append((request.get('position'), request.get('role'), outcome.get('state')))
    return all(identity == (notice.get('owner'), 'target', 'known') for identity in identities)


def chains(root, group, roots=None):
    root = Path(root); roots = roots or [root]
    event_path = root/'groups'/group['id']/'library/EVENTS.jsonl'
    if not event_path.exists():
        return []
    events = [json.loads(line) for line in event_path.read_text().splitlines()]
    positions = {p['id']: p for p in group['positions']}; rows = []; seen = set()
    for index, start in enumerate(events):
        if start['kind'] != 'call_started' or not start.get('cross_task'):
            continue
        call_id, owner, version, publisher = (start[k] for k in ('call_id', 'owner', 'version', 'publisher'))
        if call_id in seen:
            raise RuntimeError('Duplicate host call identity')
        seen.add(call_id)
        record = dict(group=group['id'], arm=group['arm'], call_id=call_id, owner=owner,
            publisher=publisher, version=version, verified=False,
            useful_to_solution='not_established_by_a_call_receipt')
        publications = [(i, e) for i, e in enumerate(events[:index])
                        if e['kind']=='published' and e['version']==version]
        returns = [(i, e) for i, e in enumerate(events[index+1:], index+1)
                   if e['kind'] in ('call_returned','call_error') and e['call_id']==call_id]
        if len(publications)!=1 or len(returns)!=1:
            record['reason']='incomplete_publication_or_return'; rows.append(record); continue
        pub_i, pub = publications[0]; end_i, end = returns[0]
        call_root = root/'positions'/owner/'sharing/calls'/call_id
        library_root = event_path.parent/'versions'/version
        required = [library_root/'PACKAGE.json', library_root/'VALIDATION.json',
                    call_root/'START.json', call_root/'OUTCOME.json']
        if not all(p.exists() for p in required):
            record['reason']='missing_host_receipt'; rows.append(record); continue
        package, validation, call, outcome = map(read, required)
        expected_hashes = {name: hashlib.sha256(text.encode()).hexdigest() for name,text in package['files'].items()}
        identities_ok = (call['call_id']==call_id and call['owner']==owner and call['publisher']==publisher
            and call['version']==version and call['package_sha256']==digest(package)
            and pub.get('owner')==publisher and pub['package_sha256']==digest(package)
            and validation.get('passed') is True and validation.get('package_sha256')==digest(package)
            and digest(dict(owner=publisher,package=package))==version
            and end.get('owner')==owner and end.get('version')==version
            and isinstance(call.get('input_sha256'), str)
            and re.fullmatch(r'[0-9a-f]{64}', call['input_sha256']) is not None
            and call.get('input_sha256')==start.get('input_sha256'))
        if not identities_ok:
            raise RuntimeError('Cross-task call receipt identity mismatch')
        task_active = (start.get('owner_inflight') is True
            and not any(e['kind']=='actor_finished' and e['owner']==owner for e in events[index:end_i+1]))
        notices = [e for e in events[pub_i:index] if e['kind']=='catalog_notice' and e['owner']==owner
            and version in e.get('peer_versions',[]) and e.get('owner_inflight') is True
            and notice_received(roots, e)]
        reads = [e for e in events[pub_i:index] if e['kind']=='artifact_read'
                 and e['owner']==owner and e['version']==version]
        different_tasks = owner in positions and publisher in positions and positions[owner]['task']!=positions[publisher]['task']
        returned = (end['kind']=='call_returned' and end.get('passed') is True and outcome.get('passed') is True
                    and outcome.get('installed_sha256')==expected_hashes)
        record.update(verified=bool(different_tasks and task_active and notices and returned),
            different_original_tasks=different_tasks, recipient_task_active_through_return=task_active,
            publisher_task_active_at_call=not any(e['kind']=='actor_finished' and e['owner']==publisher for e in events[:index]),
            catalog_notice_observed=bool(notices), actor_card_received=bool(notices),
            notice_request_ids=sorted({e['request_id'] for e in notices}),
            full_artifact_read_observed=bool(reads), pinned_guest_execution_returned=returned,
            public_check_environments=[{k:r[k] for k in ('image','passed','cases') if k in r}
                                       for r in validation.get('environments', [])],
            published_utc=pub.get('utc'), called_utc=start.get('utc'), returned_utc=end.get('utc'),
            elapsed=outcome.get('elapsed'), input_sha256=call['input_sha256'], package_sha256=digest(package))
        rows.append(record)
    return rows


def local_costs(roots):
    import math

    def seconds(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0

    def attempts(paths, prefix):
        result = dict(attempts=len(paths), started_attempts=0, outcome_receipts=0,
            failures=0, unknown_outcomes=0, missing_outcomes=0, orphan_outcomes=0,
            incomplete_attempts=0, known_wall_seconds=0)
        for path in paths:
            started = (path/'START.json').is_file()
            ended = (path/'OUTCOME.json').is_file()
            outcome = read(path/'OUTCOME.json') if ended else {}
            elapsed = outcome.get('elapsed')
            result['started_attempts'] += started
            result['outcome_receipts'] += ended
            result['failures'] += outcome.get('passed') is False
            result['unknown_outcomes'] += type(outcome.get('passed')) is not bool
            result['missing_outcomes'] += not ended
            result['orphan_outcomes'] += ended and not started
            result['incomplete_attempts'] += not (
                started and ended and seconds(elapsed) and type(outcome.get('passed')) is bool)
            if seconds(elapsed):
                result['known_wall_seconds'] += elapsed
        result['wall_seconds'] = result['known_wall_seconds'] if not result['incomplete_attempts'] else None
        return {prefix+'_'+key:value for key,value in result.items()}

    records = []
    for root in roots:
        for p in (root/'positions').glob('*/sharing'):
            publications = sorted(path for path in p.glob('publications/*') if path.is_dir())
            calls = sorted(path for path in p.glob('calls/*') if path.is_dir())
            record = dict(position=p.parent.name, **attempts(publications, 'publication'),
                          **attempts(calls, 'callable'))
            check_count = 0; known_check_seconds = 0
            checks_complete = record['publication_incomplete_attempts'] == 0
            missing_trace_times = 0
            for publication in publications:
                checks = [read(f) for f in publication.glob('checks/**/check-*.json')]
                check_count += len(checks)
                for check in checks:
                    elapsed = check.get('trace', {}).get('secs')
                    if seconds(elapsed):
                        known_check_seconds += elapsed
                    else:
                        missing_trace_times += 1
                validation = publication/'VALIDATION.json'
                declared = read(validation).get('cases') if validation.is_file() else None
                if type(declared) is not int or declared < 0 or declared != len(checks):
                    checks_complete = False
            checks_complete = checks_complete and not missing_trace_times
            record.update(declared_public_checks=check_count, saved_public_checks=check_count,
                self_check_known_guest_seconds=known_check_seconds,
                self_check_guest_seconds=known_check_seconds if checks_complete else None,
                self_check_cost_complete=bool(checks_complete),
                self_check_missing_trace_times=missing_trace_times,
                local_cost_complete=not record['publication_incomplete_attempts']
                    and not record['callable_incomplete_attempts'] and bool(checks_complete))
            records.append(record)
    return records


def group_time(roots, identity):
    starts = [root/'groups'/identity/'START.json' for root in roots if (root/'groups'/identity/'START.json').exists()]
    ends = [root/'groups'/identity/'END.json' for root in roots if (root/'groups'/identity/'END.json').exists()]
    if len(starts)>1 or len(ends)>1:
        raise RuntimeError('A group was replayed across continuation')
    if ends:
        end = read(ends[0])
        normal = bool(starts) and end.get('errors') == []
        return dict(ended=True, complete=normal, normal_complete=normal,
                    wall_seconds=end['elapsed'] if normal else None,
                    observed_wall_seconds=end['elapsed'], end_errors=end.get('errors'), elapsed_so_far=None,
                    started_utc=read(starts[0]).get('utc') if starts else None, ended_utc=end.get('utc'))
    started_utc = read(starts[0]).get('utc') if starts else None
    elapsed = None
    if started_utc:
        start = datetime.fromisoformat(started_utc.replace('Z', '+00:00'))
        elapsed = max(0, (datetime.now(timezone.utc)-start).total_seconds())
    return dict(ended=False, complete=False, normal_complete=False, wall_seconds=None,
                observed_wall_seconds=None, end_errors=None,
                elapsed_so_far=elapsed, started_utc=started_utc, ended_utc=None)


def details(roots, positions, usage):
    from .analyze import combine_costs, cost_complete
    planned = groups()
    all_chains = [c for root in roots for group in planned for c in chains(root, group, roots)]
    if len({c['call_id'] for c in all_chains}) != len(all_chains):
        raise RuntimeError('Duplicate call identity across groups or continuation')
    pairs = []
    for pair in sorted({g['pair'] for g in planned}):
        arms = {}
        for arm in ARMS:
            group = next(g for g in planned if g['pair']==pair and g['arm']==arm)
            rows = [p for p in positions if p['pair']==pair and p['arm']==arm]
            cost = combine_costs([p['cost'] for p in rows])
            timing = group_time(roots, group['id'])
            if not (len(rows)==len(group['positions']) and all(p['state']=='scored' for p in rows)):
                timing.update(complete=False, normal_complete=False, wall_seconds=None)
            arms[arm] = dict(started=sum(p['state']!='not_started' for p in rows),
                scored=sum(p['state']=='scored' for p in rows), success=sum(p['success'] is True for p in rows),
                expected_positions=len(group['positions']), states={p['task']:p['state'] for p in rows},
                task_success={p['task']:p['success'] for p in rows}, cost=cost,
                full_model_cost_known=bool(rows) and all(cost_complete(p['cost']) for p in rows),
                exact_tokens=cost['exact_total'], estimated_tokens=cost['estimated_total'],
                unknown_requests=cost['unknown'], gateway_unknown_usage_attempts=cost['gateway_model_usage_unknown_attempts'],
                group_time=timing, group_wall_seconds=timing['wall_seconds'])
        comparisons = {}
        for control in ('none',):
            baseline, skills = arms[control], arms['skills_live']
            complete = all(a['scored']==a['expected_positions'] for a in (baseline, skills))
            exact = all(a['full_model_cost_known'] for a in (baseline, skills))
            tasks = sorted(set(baseline['task_success']) | set(skills['task_success']))
            per_task = {task:dict(control=baseline['task_success'].get(task), skills=skills['task_success'].get(task),
                difference=(int(skills['task_success'][task])-int(baseline['task_success'][task]))
                    if baseline['task_success'].get(task) is not None and skills['task_success'].get(task) is not None else None)
                for task in tasks}
            complete_times = complete and all(a['group_time']['normal_complete'] for a in (baseline, skills))
            comparisons['skills_live_vs_'+control] = dict(control=control,
                priority='primary' if control=='none' else 'secondary', tasks=per_task,
                outcomes_complete=complete, full_model_cost_known=exact,
                success_difference=skills['success']-baseline['success'] if complete else None,
                observed_same_task_non_decrease=all(t['difference']>=0 for t in per_task.values()) if complete else None,
                # Positive means baseline consumed more; it is not a causal saving.
                descriptive_token_difference=baseline['exact_tokens']-skills['exact_tokens'] if complete and exact else None,
                observed_exact_token_subtotal_difference=baseline['exact_tokens']-skills['exact_tokens']
                    if baseline['cost']['logical_requests'] and skills['cost']['logical_requests'] else None,
                group_wall_difference=baseline['group_wall_seconds']-skills['group_wall_seconds'] if complete_times else None,
                descriptive_only=True)
        calls = [c for c in all_chains if c['group']==f'g{pair:02d}-skills_live' and c['verified']]
        pairs.append(dict(pair=pair, arms=arms, comparisons=comparisons,
            complete=all(a['scored']==a['expected_positions'] for a in arms.values()),
            full_model_cost_known=all(a['full_model_cost_known'] for a in arms.values()),
            verified_in_task_cross_task_calls=len(calls), observation_only_no_equivalence_or_causal_claim=True))
    return dict(verified_call_chains=all_chains, pairs=pairs, local_costs=local_costs(roots),
        unit_of_comparison='one selected task family, two conditions, two independent repetitions; all three costs per flow',
        time_note='Check/call times are inside group wall time; concurrent request elapsed is not model compute or group elapsed.',
        causal_note='Actor card receipt is exposure, a pinned returned call is execution; neither establishes solution benefit.',
        all_started_positions_preserved=True)

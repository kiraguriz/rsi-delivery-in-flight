"""Descriptive development-block outcomes and separately typed complete costs."""
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from rsiagent_return_v3.records import save, sha, utc
from .protocol import manifest, ARMS
from .continuation import data_roots,settled_outcome,manual_http_count

COST_FIELDS = ('requests', 'logical_requests', 'exact_requests', 'estimated_requests',
    'exact_input', 'exact_output', 'estimated_input', 'estimated_output', 'unknown',
    'other', 'missing_usage', 'unknown_reservation', 'infrastructure_errors', 'not_sent',
    'truncated_requests', 'physical_attempts_confirmed', 'physical_attempts_unknown',
    'gateway_failed_attempts', 'gateway_sent_prompt_estimate', 'gateway_prompt_estimate_missing',
    'gateway_model_usage_unknown_attempts', 'gateway_failed_attempt_wall_seconds',
    'rate_limit_attempts', 'attempt_usage_missing', 'cached_input_known', 'cached_input_missing',
    'cache_write_known', 'cache_write_missing', 'reasoning_known', 'reasoning_missing',
    'cash_known', 'cash_missing', 'known_http_errors', 'known_no_usage', 'accounting_unresolved',
    'known_terminal_unmetered_requests','known_terminal_reservation_tokens','known_terminal_reservation_cash_usd')


def empty_cost():
    return dict.fromkeys(COST_FIELDS, 0)


def cost_complete(row):
    """No records is missing evidence, not a measured zero-token experiment."""
    return bool(row and row.get('logical_requests', 0) > 0
        and row.get('exact_requests', 0) + row.get('not_sent', 0) == row['logical_requests']
        and not any(row.get(k, 0) for k in ('estimated_requests', 'unknown', 'other',
            'missing_usage', 'gateway_model_usage_unknown_attempts', 'physical_attempts_unknown', 'attempt_usage_missing', 'accounting_unresolved')))


def finish_cost(row):
    row['exact_total'] = row['exact_input'] + row['exact_output']
    row['estimated_total'] = row['estimated_input'] + row['estimated_output']
    row['full_model_cost_known'] = cost_complete(row)
    row['model_total_tokens'] = row['exact_total'] if row['full_model_cost_known'] else None
    for field in ('cached_input', 'cache_write', 'reasoning'):
        row[field] = row[field+'_known'] if row['logical_requests'] and not row[field+'_missing'] else None
    row['cash_usd'] = row['cash_known'] if row['logical_requests'] and not row['cash_missing'] else None
    row['physical_attempts'] = row['physical_attempts_confirmed'] if not row['physical_attempts_unknown'] else None
    return row


def combine_costs(rows):
    result = empty_cost()
    for row in rows:
        for key in COST_FIELDS:
            result[key] += row.get(key, 0)
    return finish_cost(result)


def _nonnegative(value, label, integer=True):
    if (type(value) not in ((int,) if integer else (int, float))
            or value < 0 or not math.isfinite(value)):
        raise RuntimeError('Invalid cost metadata: ' + label)
    return value


def costs(root):
    groups = defaultdict(empty_cost)
    paths = [p for source in data_roots(root) for p in (source/'requests').glob('*/REQUEST.json')]
    seen = {}
    for p in paths:
        outcome = p.parent/'OUTCOME.json'
        signature = (sha(p), sha(outcome) if outcome.exists() else None)
        if p.parent.name in seen:
            if seen[p.parent.name] != signature:
                raise RuntimeError('Conflicting duplicate request identity across continuation')
            continue
        seen[p.parent.name] = signature
        # Request bodies are neither interpreted nor emitted: use host metadata only.
        request = json.loads(p.read_text())
        row = json.loads(outcome.read_text()) if outcome.exists() else {'state': 'unknown'}
        row=settled_outcome(p,row)
        state = row['state']; item = empty_cost()
        item['requests'] = item['logical_requests'] = 1
        for key in ('gateway_failed_attempts', 'gateway_sent_prompt_estimate',
                    'gateway_prompt_estimate_missing', 'gateway_model_usage_unknown_attempts',
                    'gateway_failed_attempt_wall_seconds'):
            item[key] = _nonnegative(row.get(key, 0), key, key != 'gateway_failed_attempt_wall_seconds')
        attempts = item['gateway_failed_attempts']
        item['gateway_model_usage_unknown_attempts'] = max(attempts, item['gateway_model_usage_unknown_attempts'])
        item['physical_attempts_confirmed'] = attempts
        item['infrastructure_errors'] = int(state in ('infrastructure_error','known_http_error','known_no_usage'))
        item['accounting_unresolved'] = int(row.get('usage_accounting_complete') is False)
        item['not_sent'] = int(state == 'not_sent')
        item['truncated_requests'] = int(row.get('finish_reason') == 'length')
        normalized = row.get('normalized_usage')
        for field in ('cached_input', 'cache_write', 'reasoning'):
            value = normalized.get(field) if isinstance(normalized, dict) else None
            if value is None: item[field+'_missing'] = 1
            else: item[field+'_known'] = _nonnegative(value, field)
        cash = row.get('cash_usd')
        if cash is None: item['cash_missing'] = 1
        else: item['cash_known'] = _nonnegative(cash, 'cash_usd', integer=False)
        provider_attempts = row.get('provider_attempts')
        if provider_attempts is not None:
            if not isinstance(provider_attempts, list): raise RuntimeError('Invalid provider attempts')
            item['physical_attempts_confirmed'] = _nonnegative(row.get('http_attempt_count',len(provider_attempts)), 'http_attempt_count')
            item['rate_limit_attempts'] = sum(a.get('http_status') == 429 for a in provider_attempts)
            item['attempt_usage_missing'] = sum(a.get('usage_known') is not True
                for a in provider_attempts if a.get('http_status') == 429 and a.get('model_generation_attempt',True))
        usage = row.get('usage')
        if normalized is not None:
            if not isinstance(normalized, dict): raise RuntimeError('Invalid normalized usage')
            # Missing fields remain missing; known subtotals never become a zero claim.
            values = (normalized.get('input'), normalized.get('output'))
            usage = dict(prompt_tokens=values[0], completion_tokens=values[1]) if all(v is not None for v in values) else None
        if usage is not None:
            if not isinstance(usage, dict):
                raise RuntimeError('Invalid usage metadata')
            for key in ('prompt_tokens', 'completion_tokens'):
                _nonnegative(usage.get(key), key)
            if type(usage.get('estimated', False)) is not bool:
                raise RuntimeError('Invalid usage estimate marker')
            if state != 'known':
                raise RuntimeError('Usage conflicts with non-known request outcome')
        if state == 'known':
            if provider_attempts is None: item['physical_attempts_confirmed'] += 1
            if usage is None:
                item['missing_usage'] = item['other'] = 1
            else:
                prefix = 'estimated_' if usage.get('estimated') else 'exact_'
                item[prefix+'requests'] = 1
                item[prefix+'input'] = usage['prompt_tokens']
                item[prefix+'output'] = usage['completion_tokens']
        elif state == 'not_sent':
            pass
        elif state in ('known_http_error','known_no_usage'):
            item['known_http_errors' if state=='known_http_error' else 'known_no_usage'] = 1
            item['missing_usage'] = 1
            item['unknown_reservation'] = sum(_nonnegative(request.get(k), k)
                for k in ('input_reservation', 'output_reservation'))
            if provider_attempts is None: item['physical_attempts_confirmed'] += 1
        elif (state == 'infrastructure_error' and attempts
              and row.get('infrastructure_kind') == 'gateway_retries_exhausted'):
            pass  # Final 503 is already recorded; do not add a phantom attempt.
        else:
            item['unknown'] = 1
            item['unknown_reservation'] = sum(_nonnegative(request.get(k), k)
                for k in ('input_reservation', 'output_reservation'))
            if state == 'invalid_receipt' or row.get('status') is not None:
                if provider_attempts is None: item['physical_attempts_confirmed'] += 1
            elif provider_attempts is None:
                item['physical_attempts_unknown'] = 1
        if row.get('known_terminal_unmetered'):
            item['known_terminal_unmetered_requests']=1
            item['unknown_reservation']=item['known_terminal_reservation_tokens']=row['known_terminal_reservation_tokens']
            item['known_terminal_reservation_cash_usd']=row['known_terminal_reservation_cash_usd']
        for key in set(('all', request['phase'], 'position:'+request['position'], 'role:'+request['role'])):
            for field in COST_FIELDS:
                groups[key][field] += item[field]
    if manual_http_count(data_roots(root)):
        for key in ('all','none','position:g01-none-2','role:target'):groups[key]['physical_attempts_confirmed']+=1
    return {key: finish_cost(value) for key, value in groups.items()}


def input_count_costs(roots):
    rows=[]
    for source in roots:
        for path in (source/'counts').glob('*/COUNTREQUEST.json'):
            request=json.loads(path.read_text());outcome_path=path.parent/'OUTCOME.json'
            outcome=json.loads(outcome_path.read_text()) if outcome_path.exists() else dict(state='unknown')
            starts=list((path.parent/'http_attempts').glob('*.START.json'))
            ends=list((path.parent/'http_attempts').glob('*.END.json'))
            rows.append(dict(id=path.parent.name,position=request.get('position'),role=request.get('role'),
                state=outcome['state'],http_attempts=len(starts),http_outcomes=len(ends),
                elapsed=outcome.get('elapsed'),input_tokens_measurement=outcome.get('input_tokens'),
                model_generation=False,model_tokens_consumed=None,cash_usd=None,cash_status='unknown'))
    times=[r['elapsed'] for r in rows if isinstance(r['elapsed'],(int,float)) and r['elapsed']>=0]
    return dict(requests=len(rows),physical_http_attempts=sum(r['http_attempts'] for r in rows),
        known=sum(r['state']=='known' for r in rows),unknown=sum(r['state']=='unknown' for r in rows),
        incomplete_http_receipts=sum(r['http_attempts']!=r['http_outcomes'] for r in rows),
        known_wall_seconds=sum(times),wall_seconds=sum(times) if len(times)==len(rows) else None,
        cash_usd=None,cash_status='unknown' if rows else 'not_observed',
        measured_input_tokens_are_consumption=False,rows=rows)


def budget_summary(root):
    for name in ('BUDGET_FINAL.json','BUDGET_SNAPSHOT.json'):
        path=Path(root)/name
        if path.exists():
            state=json.loads(path.read_text());tickets=state.get('tickets',{})
            pending=[row for row in tickets.values() if row.get('generation') and row.get('state') not in ('settled','not_sent','known_http_error')]
            reserved_tokens=sum(row.get('tokens',0) for row in pending)
            reserved_cash=sum(row.get('cash',0) for row in pending)
            return dict(source=name,physical_http_attempts=state.get('http_attempts'),
                generation_compact_attempts=state.get('model_attempts'),actual_tokens=state.get('actual_tokens'),
                actual_model_cash_usd=state.get('actual_cash_usd'),pending_or_unknown_reservation_tokens=reserved_tokens,
                pending_or_unknown_reservation_cash_usd=reserved_cash,
                known_terminal_unmetered_tickets=sum(row.get('state')=='known_terminal_unmetered' for row in pending),
                active_pending_generation=sum(row.get('state')=='pending' for row in pending),
                token_authorization_used=state.get('actual_tokens',0)+reserved_tokens,
                cash_authorization_used=state.get('actual_cash_usd',0)+reserved_cash,
                input_count_cash_status=state.get('input_count_cash'),reservations_are_actual_consumption=False)
    return None


def task_success_guard(positions,complete):
    tasks=sorted({p['task'] for p in positions})
    counts={task:{arm:sum(p.get('success') is True for p in positions if p['task']==task and p['arm']==arm) for arm in ARMS} for task in tasks}
    return counts,bool(complete and all(row['skills_live']>=row['none'] for row in counts.values()))


def analyze(root):
    root = Path(root); roots = data_roots(root); usage = costs(root); positions = []
    count_costs=input_count_costs(roots)
    for planned in manifest()['positions']:
        candidates = [p/'positions'/planned['id'] for p in roots
                      if (p/'positions'/planned['id']/'START.json').exists()]
        if len(candidates) > 1:
            raise RuntimeError('A consumed position was replayed')
        pr = candidates[0] if candidates else root/'positions'/planned['id']
        row = dict(**planned, state='not_started', success=None, native_score_observed=False,
                   implementation_version='v17' if candidates and candidates[0].is_relative_to(data_roots(root)[0]) and len(data_roots(root))>1 else 'v18',
                   cost=usage.get('position:'+planned['id'], finish_cost(empty_cost())))
        if (pr/'START.json').exists():
            row['state'] = 'infrastructure_unscored' if planned['id'].startswith('g01-none-') and len(roots)>1 else 'interrupted_or_unfinished'
            if json.loads((pr/'START.json').read_text()).get('position') != planned:
                raise RuntimeError('Started position identity differs from protocol')
        if (pr/'RESULT.json').exists():
            result = json.loads((pr/'RESULT.json').read_text())
            if row['state']=='not_started' or result.get('position') != planned:
                raise RuntimeError('Result has no matching started position')
            lock = pr/'PUBLIC_LOCK.json'; gs = pr/'grading/GRADE_START.json'
            native = pr/'grading/SCORE.json'
            if (not lock.exists() or (native.exists() and not gs.exists())
                    or (gs.exists() and json.loads(gs.read_text()).get('public_lock_sha256') != sha(lock))):
                raise RuntimeError('Missing or changed pre-score public lock')
            public = json.loads(lock.read_text())
            if public.get('official_score_read') is not False:
                raise RuntimeError('Public lock does not precede native score')
            row.update(state='native_grade_incomplete_budget' if result.get('state')=='native_grade_incomplete_budget' else 'unscored_result', score_lock_verified=gs.exists(),
                       wall_seconds=result.get('active_wall_seconds'), verifier_route=public.get('verifier_route'))
            # The real adapter writes SCORE.json after Harbor.verify returns.
            # It has no NATIVE_STATUS contract; do not invent such evidence.
            if native.exists():
                score = json.loads(native.read_text())
                if score != result.get('score'):
                    raise RuntimeError('Native score receipt differs from position result')
                reward = score.get('rewards', {}).get('reward')
                if type(reward) not in (int, float) or reward not in (0, 1):
                    raise RuntimeError('Invalid native reward')
                row.update(state='scored', success=reward == 1, native_score_observed=True)
        positions.append(row)
    from .evidence import details, notice_received
    evidence = details(roots, positions, usage)
    arms = {}
    for arm in ARMS:
        rows = [p for p in positions if p['arm'] == arm]
        events = [json.loads(line) for source in roots
            for path in (source/'groups').glob(f'*-{arm}/library/EVENTS.jsonl')
            for line in path.read_text().splitlines()]
        counts = Counter(e['kind'] for e in events)
        verified = [c for c in evidence['verified_call_chains'] if c['arm'] == arm and c['verified']]
        groups_for_arm = [b['arms'][arm] for b in evidence['pairs']]
        local = [r for r in evidence['local_costs'] if r['position'] in {p['id'] for p in rows}]
        local_totals = {key:sum(r[key] for r in local) for key in (
            'publication_attempts', 'publication_started_attempts', 'publication_outcome_receipts',
            'publication_unknown_outcomes', 'publication_missing_outcomes', 'publication_orphan_outcomes',
            'publication_incomplete_attempts', 'publication_known_wall_seconds',
            'callable_attempts', 'callable_started_attempts', 'callable_outcome_receipts',
            'callable_unknown_outcomes', 'callable_missing_outcomes', 'callable_orphan_outcomes',
            'callable_incomplete_attempts', 'callable_known_wall_seconds',
            'self_check_known_guest_seconds', 'self_check_missing_trace_times')}
        for key in ('publication_wall_seconds', 'callable_wall_seconds', 'self_check_guest_seconds'):
            local_totals[key] = sum(r[key] for r in local) if all(r[key] is not None for r in local) else None
        local_totals['local_cost_complete'] = all(r['local_cost_complete'] for r in local)
        local_totals['self_check_cost_complete'] = all(r['self_check_cost_complete'] for r in local)
        all_end = all(g['group_time']['complete'] for g in groups_for_arm)
        arms[arm] = dict(success=sum(p['success'] is True for p in rows),
            failure=sum(p['success'] is False for p in rows),
            not_started=sum(p['state']=='not_started' for p in rows),
            interrupted=sum(p['state'] in ('interrupted_or_unfinished', 'infrastructure_unscored','unscored_result','native_grade_incomplete_budget') for p in rows),
            cost=usage.get(arm, finish_cost(empty_cost())), published=counts['published'],
            publication_failures=counts['publication_failed'],
            peer_catalog_notices=sum(e['kind']=='catalog_notice' and bool(e.get('peer_versions'))
                and e.get('owner_inflight') is True and notice_received(roots, e) for e in events),
            peer_reads=sum(e['kind']=='artifact_read' and e.get('cross_task') is True for e in events),
            inflight_cross_task_calls=len(verified), successful_cross_task_returns=len(verified),
            verified_cross_task_calls=len(verified),
            raw_cross_task_call_starts=sum(e['kind']=='call_started' and e.get('cross_task') is True for e in events),
            **local_totals,
            group_wall_seconds=sum(g['group_time']['wall_seconds'] for g in groups_for_arm) if all_end else None,
            known_completed_group_wall_seconds=sum(g['group_time']['wall_seconds'] for g in groups_for_arm
                                                  if g['group_time']['complete']),
            observed_ended_group_wall_seconds=sum(g['group_time']['observed_wall_seconds'] for g in groups_for_arm
                                                 if g['group_time']['ended']),
            summed_task_seconds=sum(p['wall_seconds'] for p in rows if p.get('wall_seconds') is not None))
    gates=[]
    all_positions=all(p['state']=='scored' for p in positions)
    result = dict(utc=utc(), positions=positions, arms=arms, usage=usage,
        complete_comparison=all_positions, all_twelve_positions_scored=all_positions,
        completed_as_planned=all_positions,
        completion_kind='single_round_complete' if all_positions else 'incomplete_or_budget_stopped',
        full_model_cost_known=cost_complete(usage.get('all')) and all(
            cost_complete(p['cost']) for p in positions if p['state']!='not_started'),
        detailed_evidence=evidence, stage_gates=gates, cost_evidence_roots=[str(p) for p in roots],
        input_count_costs=count_costs,campaign_budget=budget_summary(root),
        observed_physical_http_attempts=manual_http_count(roots)+sum(len(list((source/area).glob('*/http_attempts/*.START.json'))) for source in roots for area in ('requests','counts')),
        input_count_cash_is_unknown=bool(count_costs['requests']),
        supplemental_reconciliation_http_attempts=manual_http_count(roots),
        version_effect='Original3 v17 interrupted/unscored plus9 v18; known terminal missing billing retained; no complete benefit comparison',
        primary_comparison='skills_live_vs_none', secondary_comparison=None,
        cash_price='per_request_frozen_provider_table', cash_usd=usage.get('all', {}).get('cash_usd'),
        normalized_usage_fields=['input','cached_input','output','reasoning','cache_write'],
        reasoning_already_in_output=True, unknown_reservations_are_actual_consumption=False,
        limits=['One selected task family, one main target and two independent repetitions; exploratory only.',
                'All three task costs include creators, extraction, public checks, Actor and Verifier.',
                'A returned call establishes execution. Own-input and downstream-use semantics need public-program review.',
                'No literal matched wire seed: the Responses API receives no seed.',
                'Unknown usage and cash remain separately reserved; reservations are not consumption.'])
    c_positions=[p for p in positions if p['arm']=='skills_live' and p['task']=='git-multibranch']
    c_calls={p['id']:[c for c in evidence['verified_call_chains'] if c['owner']==p['id'] and c['verified']] for p in c_positions}
    mechanism_path=root/'MECHANISM_LOCK.json'
    mechanism=None
    if mechanism_path.exists():
        mechanism=json.loads(mechanism_path.read_text())
        if mechanism.get('official_scores_read') is not False:
            raise RuntimeError('Mechanism audit must be locked before reviewer reads native scores')
        if set(mechanism.get('positions',{}))!={p['id'] for p in c_positions}:
            raise RuntimeError('Mechanism lock must cover exactly both C recipients')
        for p in c_positions:
            row=mechanism['positions'][p['id']];pr=root/'positions'/p['id']
            if row.get('public_lock_sha256')!=sha(pr/'PUBLIC_LOCK.json') or row.get('public_audit_sha256')!=sha(pr/'PUBLIC_AUDIT.json'):
                raise RuntimeError('Mechanism lock public evidence changed')
            if row.get('own_inputs') is True and row.get('downstream_result_used') is True:
                allowed={c['call_id'] for c in c_calls[p['id']]}
                if not allowed.intersection(row.get('call_ids',[])):
                    raise RuntimeError('Positive semantics require a verified different-task call')
    mechanism_pass=bool(mechanism and all(mechanism['positions'][p['id']].get('own_inputs') is True
        and mechanism['positions'][p['id']].get('downstream_result_used') is True for p in c_positions))
    complete=all_positions and result['full_model_cost_known']
    non_decrease=complete and all(pair['comparisons']['skills_live_vs_none']['success_difference']>=0 for pair in evidence['pairs'])
    task_counts,task_non_decrease=task_success_guard(positions,complete)
    non_decrease=bool(non_decrease and task_non_decrease)
    token_nonincrease=complete and all(pair['comparisons']['skills_live_vs_none']['descriptive_token_difference']>=0 for pair in evidence['pairs'])
    result['exploratory_gate']=dict(primary_target='git-multibranch',required_recipients=2,
        verified_C_call_counts={k:len(v) for k,v in c_calls.items()},public_semantic_lock_present=mechanism is not None,
        both_C_own_inputs_and_downstream_use=mechanism_pass,all_three_tasks_full_model_cost_known=complete,
        no_success_decline=bool(non_decrease),task_success_counts=task_counts,no_task_success_decline=task_non_decrease,no_token_increase=bool(token_nonincrease),
        passed=bool(mechanism_pass and complete and non_decrease and token_nonincrease),
        pending_public_semantics=mechanism is None,claim_scope='one family, one main target, two repetitions; exploratory only')
    save(root/'ANALYSIS.json', result)
    return result

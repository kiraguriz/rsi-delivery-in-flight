"""All sixteen fixed slots and complete costs; native scores decide success, never the verifier.

Primary question, S versus N on the receiving task, over the counted pairs (a pair counts when neither of its positions
ended by an unknown Luna request). It passes only if the run completed with every position accounted, at least
PAIRS_MIN pairs count, S ran the skill in at least SKILL_RAN_FRACTION of the counted pairs (public locks), S solved at
least as many candidates as N (final native scores), and the median S first-submission time is at most TIME_RATIO_MAX
of the median N first-submission time. First-submission time runs from the position's start to the framework's first
verifier call; a position that never submits counts as ACTOR_SECONDS. Positions ended by a time limit, three cut-off
verifier replies, an incomplete Luna reply or a request too large to send are scored as they are.
The second judgment (total time and tokens with the writer both lower for S) is reported beside the gate and never
changes it. Actor time, verifier time, intervals and the source positions are descriptive.
A CPA refusal (rejected at $0, never forwarded; see transport) is accounted, and so is the one unknown request that
ended each unknown-ended position (its reserved risk stays in the totals).

The round has three runs: codex-cross-skill1 (pairs 1-3 scored, pair 4 cut by the host stop), codex-cross-skill2 (pair 5 cut by the
out-of-memory rule) and codex-cross-skill3 (pairs 6-8). The cut pairs are accounted, unscored and out of the comparison; their costs
stay in the totals.
"""
import json
import math
import random
from datetime import datetime
from statistics import median
from . import protocol as p
from rsiagent_return_v3.records import claim, utc
from opus_hybrid_calibration_20261102.financial_audit import audit
from opus_git_static_v6_20261103.analyze import position_cost

ARMS = ('N', 'S')


def jsonl(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def cpa_refused(call, refused_ids):
    """A refused attempt: rejected at $0 and 0 tokens, and recorded as a CPA refusal by the client."""
    return (call['state'] == 'rejected' and call['id'] in refused_ids and call['actual_tokens'] == 0
            and call['estimated_usd'] == 0)


def accounted(call, refused_ids, unknown_ids=()):
    """Known with full usage, a logged CPA refusal, or the unknown request that ended its own position."""
    known = call['state'] == 'known' and call['actual_tokens'] is not None and call['estimated_usd'] is not None
    lost = call['state'] == 'unknown' and call['id'] in unknown_ids
    return known or lost or cpa_refused(call, refused_ids)


def outcome(row):
    """Final native result for the gate; None when the position has no native score (unknown-ended or unstarted)."""
    return row.get('reward') if row.get('reward') in (0, 1) else None


def verifier_time(start, active, queue, delivery):
    """Seconds inside verifier sessions and their count, from public schedule records only.

    A session runs from its verifier slot request (slot time minus its wait) to the Actor's next request, or
    to the public lock; overlapping sessions are merged so no second is counted twice.
    """
    end = start+active
    requests = sorted(x['epoch'] for x in delivery if x.get('kind') == 'request_input')
    slots = sorted(datetime.fromisoformat(x['utc']).timestamp()-(x.get('seconds') or 0)
                   for x in queue if x.get('kind') == 'verifier_slot_wait')
    spans = []
    for s in slots:
        s = min(max(s, start), end)
        stop = next((r for r in requests if r > s), end)
        spans.append((s, min(stop, end)))
    total, last = 0., None
    for a, b in sorted(spans):
        if last is not None and a < last:
            a = last
        if b > a:
            total += b-a
            last = b
    return total, len(slots)


def ratio_interval(pairs, key, *, resamples=p.BOOTSTRAP_RESAMPLES, seed=p.SEED):
    """Pair-resampled 95% percentile interval of median(S)/median(N); descriptive."""
    values = [(x['S'].get(key), x['N'].get(key)) for x in pairs]
    if not values or any(s is None or n is None for s, n in values):
        return None
    rng = random.Random(seed)
    out = []
    for _ in range(resamples):
        draw = [values[rng.randrange(len(values))] for _ in values]
        n = median(v[1] for v in draw)
        if n:
            out.append(median(v[0] for v in draw)/n)
    if not out:
        return None
    out.sort()
    return [out[int(.025*(len(out)-1))], out[int(.975*(len(out)-1))]]


def decision(rows, *, writer_tokens, source_tokens, accounting_complete, cleanup_passed, run_completed):
    arms = {a: [r for r in rows if r['arm'] == a] for a in ARMS}
    ended = (len(rows) == 2*p.PAIRS and all(len(v) == p.PAIRS for v in arms.values()) and all(
        r.get('interrupted_unknown') or r.get('interrupted_host') or (outcome(r) in (0, 1) and r.get('tokens') is not None
                                                                      and r.get('first_submission_seconds') is not None)
        for r in rows))
    all_accounted = bool(run_completed and ended)
    pairs, counted = [], []
    for i in range(1, p.PAIRS+1):
        pair = {r['arm']: r for r in rows if r['pair'] == i}
        ok = (set(pair) == set(ARMS) and not any(pair[a].get('interrupted_unknown') or pair[a].get('interrupted_host') for a in ARMS)
              and all(outcome(pair[a]) in (0, 1) for a in ARMS))
        if ok:
            counted.append(pair)
        pairs.append({a: dict(outcome=outcome(pair[a]) if a in pair else None,
                              submitted=bool(pair.get(a, {}).get('submitted')),
                              first_submission_seconds=pair.get(a, {}).get('first_submission_seconds'),
                              interrupted_unknown=bool(pair.get(a, {}).get('interrupted_unknown')),
                              tokens=pair.get(a, {}).get('tokens'), actor_seconds=pair.get(a, {}).get('actor_seconds'),
                              active_seconds=pair.get(a, {}).get('active_seconds'))
                      for a in ARMS} | dict(pair=i, counted=ok))
    n = len(counted)
    use = {a: [x[a] for x in counted] for a in ARMS}
    success = {a: sum(outcome(r) == 1 for r in v) for a, v in use.items()}
    ran = sum(bool(r.get('skill_ran')) for r in use['S'])
    ran_min = math.ceil(p.SKILL_RAN_FRACTION*n)

    def mid(arm, key, source=use):
        values = [r.get(key) for r in source[arm]]
        return median(values) if values and all(v is not None for v in values) else None

    def total(arm, key, source=use):
        values = [r.get(key) for r in source[arm]]
        return sum(values) if values and all(v is not None for v in values) else None

    def ratio(key, source=use):
        s, m = mid('S', key, source), mid('N', key, source)
        return s/m if s is not None and m else None

    primary_ratio = ratio('first_submission_seconds')
    checks = dict(all_sixteen_accounted=all_accounted, accounting_complete=accounting_complete,
                  cleanup_passed=cleanup_passed, complete_pairs=n, complete_pairs_min_met=n >= p.PAIRS_MIN,
                  S_ran_skill=ran, S_ran_skill_min=ran_min, S_ran_skill_min_met=n > 0 and ran >= ran_min,
                  S_final_success_at_least_N=success['S'] >= success['N'],
                  S_over_N_median_first_submission_seconds=primary_ratio,
                  S_first_submission_at_most_fraction=primary_ratio is not None and primary_ratio <= p.TIME_RATIO_MAX)
    passed = all_accounted and accounting_complete and cleanup_passed and all(checks[k] for k in (
        'complete_pairs_min_met', 'S_ran_skill_min_met', 'S_final_success_at_least_N',
        'S_first_submission_at_most_fraction'))
    tokens = {a: total(a, 'tokens') for a in ARMS}
    total_time = {a: mid(a, 'active_seconds') for a in ARMS}
    second = dict(
        median_total_seconds=total_time,
        S_total_time_lower=None if None in total_time.values() else total_time['S'] < total_time['N'],
        tokens=tokens, writer_tokens=writer_tokens, S_tokens_with_writer=None if tokens['S'] is None else tokens['S']+writer_tokens,
        S_tokens_with_writer_lower=None if None in tokens.values() else tokens['S']+writer_tokens < tokens['N'])
    second['passed'] = bool(all_accounted and second['S_total_time_lower'] and second['S_tokens_with_writer_lower'])
    # Reported beside it, not part of it: the source positions, added to S.
    second['source_tokens'] = source_tokens
    second['S_tokens_with_writer_and_sources'] = None if tokens['S'] is None else tokens['S']+writer_tokens+source_tokens
    second['S_tokens_with_writer_and_sources_lower'] = (None if None in tokens.values()
                                                        else second['S_tokens_with_writer_and_sources'] < tokens['N'])
    return dict(passed=bool(passed),
        primary='S versus N on the receiving task over counted pairs; native scores decide success; the time to the first '
                'submission is the primary cost',
        checks=checks, success=success,
        median_first_submission_seconds={a: mid(a, 'first_submission_seconds') for a in ARMS},
        never_submitted={a: sum(not r.get('submitted') for r in use[a]) for a in ARMS},
        pairs=pairs, second_judgment=second,
        descriptive=dict(
            intervals_95=dict(first_submission=ratio_interval(counted, 'first_submission_seconds'),
                              actor=ratio_interval(counted, 'actor_seconds'),
                              total=ratio_interval(counted, 'active_seconds')),
            median_actor_seconds={a: mid(a, 'actor_seconds') for a in ARMS},
            S_over_N_median_actor_seconds=ratio('actor_seconds'),
            S_over_N_median_active_seconds=ratio('active_seconds'),
            median_verifier_seconds={a: mid(a, 'verifier_seconds') for a in ARMS},
            S_over_N_median_actor_seconds_without_cpa_waits=ratio('actor_seconds_without_cpa_waits'),
            tokens_median={a: mid(a, 'tokens') for a in ARMS},
            actor_tokens={a: total(a, 'actor_tokens') for a in ARMS},
            verifier_tokens={a: total(a, 'verifier_tokens') for a in ARMS},
            active_seconds_total={a: total(a, 'active_seconds') for a in ARMS},
            verifier_sessions={a: total(a, 'verifier_sessions') for a in ARMS},
            inspections={a: total(a, 'inspections') for a in ARMS}, programs={a: total(a, 'programs') for a in ARMS},
            time_limit_endings={a: sum(r.get('actor_status') == 'safety_ceiling' for r in use[a]) for a in ARMS},
            cap_ended={a: sum(r.get('interrupted_cause') == 'verifier_cap' for r in arms[a]) for a in ARMS},
            incomplete_ended={a: sum(r.get('interrupted_cause') == 'luna_incomplete' for r in arms[a]) for a in ARMS},
            input_bound_ended={a: sum(r.get('interrupted_cause') == 'luna_input_bound' for r in arms[a]) for a in ARMS},
            unknown_ended={a: sum(bool(r.get('interrupted_unknown')) for r in arms[a]) for a in ARMS},
            host_stopped={a: sum(bool(r.get('interrupted_host')) for r in arms[a]) for a in ARMS},
            pairs_left_out=[x['pair'] for x in pairs if not x['counted']],
            skill_read={a: sum(bool(r.get('skill_read')) for r in use[a]) for a in ARMS},
            skill_copied={a: sum(bool(r.get('skill_copied')) for r in use[a]) for a in ARMS},
            cpa_refusals={a: sum(r.get('cpa_refusals') or 0 for r in arms[a]) for a in ARMS},
            cpa_wait_seconds={a: sum(r.get('cpa_wait_seconds') or 0 for r in arms[a]) for a in ARMS}),
        evidence_scope='One pair of tasks, at most six pairs of positions, a receiving task that contains the source task; '
                       'no significance or generalization claim')


def position_row(pos, calls, refusals=(), output=None):
    output = output or p.OUTPUT
    root = output/'positions'/pos['id']
    row = dict(pos, started=(root/'START.json').exists(), reward=None, submitted=False,
               native_original_candidate=False, first_submission_seconds=None,
               tokens=None, estimated_usd=None, active_seconds=None, actor_seconds=None, verifier_seconds=None,
               verifier_sessions=None, actor_seconds_without_cpa_waits=None, skill_ran=None, skill_read=None, skill_copied=None,
               interrupted_known=(root/'INTERRUPTED_KNOWN.json').exists(), interrupted_cause=None,
               interrupted_unknown=(root/'INTERRUPTED_UNKNOWN.json').exists(), unknown_request_id=None,
               interrupted_host=pos['pair'] in p.HOST_STOPPED_PAIRS,
               actor_status=None, inspections=None, inspection_log=None, programs=None, cpa_refusals=None, cpa_wait_seconds=None)
    if not row['started']:
        return row
    if row['interrupted_known']:
        row['interrupted_cause'] = p.read(root/'INTERRUPTED_KNOWN.json')['cause']
    if row['interrupted_unknown']:
        row['unknown_request_id'] = p.read(root/'INTERRUPTED_UNKNOWN.json')['request_id']
    refused = {r['request_id'] for r in refusals}
    # Refused attempts are $0 and 0 tokens; the cost helper requires every other row to be known.
    row.update(position_cost([c for c in calls if c['position'] == pos['id'] and not cpa_refused(c, refused)]))
    waits = [r for r in refusals if r.get('position') == pos['id']]
    row.update(cpa_refusals=len(waits), cpa_wait_seconds=sum(r['wait_seconds'] for r in waits))
    lock = output/'position_locks'/pos['id']/'PUBLIC_LOCK.json'
    if lock.exists():
        if p.read(lock)['skill_use_sha256'] != p.sha(root/'SKILL_USE.json'):
            raise RuntimeError('Skill use changed after its pre-score lock')
    if (root/'SKILL_USE.json').exists() and (lock.exists() or row['interrupted_unknown']):
        use = p.read(root/'SKILL_USE.json')
        row.update(skill_ran=use['ran'], skill_read=use['read'], skill_copied=use['copied'])
    if (root/'RESULT.json').exists():
        result = p.read(root/'RESULT.json')
        if result['position_pregrade_lock_sha256'] != p.sha(lock) or p.read(lock)['scores_read'] is not False:
            raise RuntimeError('Original score lacks pre-score public lock')
        row.update(reward=result['reward'], native_original_candidate=result['native_original_candidate'])
    start = p.read(root/'START.json').get('epoch')
    first = root/'FIRST_SUBMISSION.json'
    if first.exists() and start is not None:
        info = p.read(first)
        if lock.exists() and p.read(lock).get('first_submission_sha256') != p.sha(first):
            raise RuntimeError('First submission changed after its pre-score lock')
        row.update(submitted=True, first_submission_seconds=info['epoch']-start)
    elif (root/'PUBLIC_LOCK.json').exists() and not first.exists() and not row['interrupted_host']:
        row['first_submission_seconds'] = float(p.ACTOR_SECONDS)
    if (root/'PUBLIC_LOCK.json').exists():
        row['active_seconds'] = p.read(root/'PUBLIC_LOCK.json')['active_seconds']
        spent, sessions = verifier_time(start, row['active_seconds'], jsonl(root/'QUEUE.jsonl'), jsonl(root/'DELIVERY.jsonl'))
        row.update(verifier_seconds=spent, verifier_sessions=sessions, actor_seconds=row['active_seconds']-spent,
                   actor_seconds_without_cpa_waits=row['active_seconds']-spent-row['cpa_wait_seconds'])
    actor = root/'actor'
    if (actor/'result.json').exists():
        result = p.read(actor/'result.json')
        row.update(actor_status=result.get('status'), inspection_log=result.get('inspections'))
    row['inspections'] = len(list((actor/'verifier_agent').glob('inspection_*'))) if (actor/'verifier_agent').exists() else 0
    row['programs'] = len(list(actor.glob('iter_*/program.*')))
    return row


def memory_summary(output):
    """Lowest VM available memory and the highest container peak, from the pressure monitor's samples."""
    lowest, peak = None, None
    for line in jsonl(output/'PRESSURE_EVENTS.jsonl'):
        guest = (line.get('frame') or {}).get('guest') or {}
        available = (guest.get('meminfo_kB') or {}).get('MemAvailable')
        if available is not None:
            lowest = available*1024 if lowest is None else min(lowest, available*1024)
        for row in guest.get('containers') or []:
            if isinstance(row.get('memory.peak'), int):
                peak = row['memory.peak'] if peak is None else max(peak, row['memory.peak'])
    return dict(vm_available_lowest_bytes=lowest, container_peak_bytes_highest=peak)


def streams_summary(records):
    """Reply-header seconds and longest silences of Luna requests, to set a later stall cutoff from normal ones."""
    known = [r for r in records if r.get('client_outcome') == 'known']

    def top(key, source=known):
        values = sorted(r[key] for r in source if isinstance(r.get(key), (int, float)))
        return dict(n=len(values), median=median(values) if values else None, max=values[-1] if values else None)

    return dict(known_requests=len(known), header_seconds=top('header_seconds'),
                max_gap_seconds=top('max_gap_seconds'), max_progress_gap_seconds=top('max_progress_gap_seconds'),
                other=[{k: r.get(k) for k in ('request_id', 'client_outcome', 'outcome', 'header_seconds',
                                              'max_gap_seconds', 'position')}
                       for r in records if r.get('client_outcome') != 'known'])


def source_stage():
    """Stage 1: its calls, the source positions (descriptive, never read by the writer) and the writer's tokens."""
    finance = audit(p.BUILD_RUN_ID)
    calls = [dict(provider=k, **r) for k, v in finance['providers'].items() for r in v['rows']]
    refusals = jsonl(p.BUILD_OUTPUT/'transport/CPA_REFUSALS.jsonl')
    rows = [position_row(pos, calls, refusals, p.BUILD_OUTPUT) for pos in p.source_positions()]
    ids = {r['id'] for r in p.source_positions()}
    writer = sum(c['actual_tokens'] or 0 for c in calls if c['position'] == 'skill-writer')
    source = sum(c['actual_tokens'] or 0 for c in calls if c['position'] in ids)
    controls = p.read(p.BUILD_OUTPUT/'CONTROLS.json')
    return dict(finance=finance, rows=rows, writer_tokens=writer, source_tokens=source,
                technical_tokens=sum(c['actual_tokens'] or 0 for c in calls if c['position'] not in ids and c['position'] != 'skill-writer'),
                controls=controls, memory=memory_summary(p.BUILD_OUTPUT), skill=p.read(p.BUILD_OUTPUT/'SKILL_RESULT.json').get('attempts'))


def run_part(run_id, output, rows):
    """One run of the round: its ledger rows, its positions' rows and whether every call is accounted."""
    finance = audit(run_id)
    calls = [dict(provider=k, **r) for k, v in finance['providers'].items() for r in v['rows']]
    refusals = jsonl(output/'transport/CPA_REFUSALS.jsonl')
    refused = {r['request_id'] for r in refusals}
    found = [position_row(pos, calls, refusals, output) for pos in rows]
    lost = {r['unknown_request_id'] for r in found if r['interrupted_unknown']}
    ids = {r['id'] for r in rows}
    return dict(run_id=run_id, finance=finance, rows=found, complete=all(accounted(c, refused, lost) for c in calls),
                refusals=refusals, cleanup=p.read(output/'CLEANUP.json'), terminal=p.read(output/'TERMINAL.json'),
                technical_tokens=sum(c['actual_tokens'] or 0 for c in calls if c['position'] not in ids),
                memory=memory_summary(output), failure=p.read(output/'FAILURE.json') if (output/'FAILURE.json').exists() else None,
                cap_truncations=jsonl(output/'transport/CAP_TRUNCATIONS.jsonl'),
                luna_streams=streams_summary(jsonl(output/'transport/LUNA_STREAMS.jsonl')), schedule=jsonl(output/'SCHEDULE.jsonl'))


def main():
    status = p.read(p.OUTPUT/'STATUS.json')['stage']
    if status not in ('completed', 'stopped_requires_review'):
        raise RuntimeError('Only analyze after finite run terminates')
    stage1 = source_stage()
    stopped = [run_part(run_id, p.BASE/run_id, [r for r in p.positions() if r['pair'] in pairs]) for run_id, pairs in p.STOPPED_RUNS]
    last = run_part(p.RUN_ID, p.OUTPUT, p.remaining_positions())
    cleanups = stopped+[last]
    order = [r['id'] for r in p.positions()]
    rows = sorted((r for x in cleanups for r in x['rows']), key=lambda r: order.index(r['id']))
    gate = decision(rows, writer_tokens=stage1['writer_tokens'], source_tokens=stage1['source_tokens'],
                    accounting_complete=all(x['complete'] for x in cleanups),
                    cleanup_passed=all(x['cleanup']['passed'] and x['terminal']['locks_released'] for x in cleanups),
                    run_completed=status == 'completed')
    result = dict(utc=utc(), rows=rows, runs=dict(stopped=stopped, continued=last), stage1=stage1, decision=gate,
        unstarted=[r['id'] for r in rows if not r['started']],
        interrupted_host=[r['id'] for r in rows if r['interrupted_host']],
        interrupted_known=[r['id'] for r in rows if r['interrupted_known']],
        interrupted_unknown=[r['id'] for r in rows if r['interrupted_unknown']],
        native_failures_and_missing_retained=True, total_elapsed_seconds=sum(x['cleanup']['elapsed_seconds'] for x in cleanups),
        actual_billing='Model price estimates; cash settlement unknown')
    claim(p.OUTPUT/'ANALYSIS.json', result)
    print(json.dumps(gate, ensure_ascii=False))


if __name__ == '__main__':
    main()

"""The pre-registered M vs N judgment on success, from locked public records and native scores; the rest is descriptive.

Primary: on the pairs whose two positions both have a native score, only the pairs whose scores differ decide: M
succeeded and N failed (b) against N succeeded and M failed (c); the one-sided exact sign test passes at
p <= protocol.ALPHA. If N failed fewer than protocol.N_FAILURES_MIN times on those pairs the rule cannot pass, which is
reported as too little room. Fewer than protocol.PAIRS_MIN pairs is incomplete. The wording of the result follows the
fixed interpretation table (protocol.plan()['interpretation']) from the primary and the locked adoption verdict. Tokens
and time are only described. Runs only after the finite run terminated and the public adoption review was locked, so
the review is always written before any score is read.
"""
from datetime import datetime
import json
import math
from pathlib import Path
import statistics
from . import protocol as p
from rsiagent_return_v3.records import claim, utc
from opus_hybrid_calibration_20261102.financial_audit import audit

COUNTING = '/messages/count_tokens'


def reconcile_disk_receipts(finance):
    import sqlite3
    verified = []
    for provider, value in finance['providers'].items():
        with sqlite3.connect(p.LEDGERS[provider].as_uri()+'?mode=ro', uri=True) as db:
            for row in value['rows']:
                receipt = db.execute('SELECT receipt FROM calls WHERE run_id=? AND id=?', (p.RUN_ID, row['id'])).fetchone()
                path = p.OUTPUT/'transport'/provider/'requests'/row['id']/'CLIENT_RECEIPT.json'
                if receipt and receipt[0]:
                    if not path.exists() or p.read(path) != json.loads(receipt[0]):
                        raise RuntimeError('Disk/ledger receipt mismatch: '+row['id'])
                    verified.append(row['id'])
    return verified


def jsonl(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def slot_requests(queue):
    """When each Verifier session was asked for: slot time minus its wait (QUEUE.jsonl), in order."""
    return sorted(datetime.fromisoformat(x['utc']).timestamp()-(x.get('seconds') or 0)
                  for x in queue if x.get('kind') == 'verifier_slot_wait')


def verifier_time(start, active, queue, delivery):
    """Seconds inside verifier sessions and their count (codex_sched_skill_v1_20261104/analyze.py, unchanged).

    A session runs from its verifier slot request (slot time minus its wait) to the Actor's next request, or
    to the public lock; overlapping sessions are merged so no second is counted twice.
    """
    end = start+active
    requests = sorted(x['epoch'] for x in delivery if x.get('kind') == 'request_input')
    spans = []
    for s in slot_requests(queue):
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
    return total, len(spans)


def first_check(start, queue):
    """Seconds from the position's start to its first Verifier check (None if it never asked for one)."""
    slots = slot_requests(queue)
    return slots[0]-start if slots else None


def summaries(folder):
    """The Actor's client summaries, and how many Actor requests had gone out when the first one happened."""
    events = [e for e in jsonl(folder/'transport/luna/COMPACTIONS.jsonl') if e.get('kind') == 'client_summary_replaced']
    if not events:
        return 0, None
    first = min(datetime.fromisoformat(e['utc']).timestamp() for e in events)
    requests = [e for e in jsonl(folder/'DELIVERY.jsonl') if e.get('kind') == 'request_input' and e['epoch'] <= first]
    return len(events), len(requests)


def position_rows(root, calls):
    rows = []
    for pos in p.positions():
        folder = root/'positions'/pos['id']
        lock = p.read(folder/'PUBLIC_LOCK.json') if (folder/'PUBLIC_LOCK.json').exists() else {}
        result = p.read(folder/'actor/result.json') if (folder/'actor/result.json').exists() else {}
        own = [c for c in calls if c['position'] == pos['id']]
        # A CPA refusal is settled at zero (rejected, never forwarded); an unknown leaves the position's total open.
        known = all(c['state'] in ('known', 'rejected') and c['actual_tokens'] is not None for c in own)
        def part(provider):
            return sum(c['actual_tokens'] for c in own if c['provider'] == provider) if known else None
        reward = p.read(folder/'RESULT.json')['reward'] if (folder/'RESULT.json').exists() else None
        active = lock.get('active_seconds')
        verifier = sessions = first = None
        if active is not None and (folder/'START.json').exists():
            start = p.read(folder/'START.json')['epoch']
            queue = jsonl(folder/'QUEUE.jsonl')
            verifier, sessions = verifier_time(start, active, queue, jsonl(folder/'DELIVERY.jsonl'))
            first = first_check(start, queue)
        count, after = summaries(folder)
        rows.append(dict(pos, started=(folder/'START.json').exists(), outcome=lock.get('outcome'),
            interrupted_known=(folder/'INTERRUPTED_KNOWN.json').exists(),
            interrupted_unknown=(folder/'INTERRUPTED_UNKNOWN.json').exists(),
            actor_status=result.get('status'), wall_secs=result.get('wall_secs'),
            active_seconds=active, verifier_seconds=verifier, verifier_sessions=sessions,
            actor_seconds=active-verifier if verifier is not None else None, first_check_seconds=first, reward=reward,
            tokens=sum(c['actual_tokens'] for c in own) if known and own else None, actor_tokens=part('luna'),
            verifier_tokens=part('haiku'), http=len(own), luna_http=sum(c['provider'] == 'luna' for c in own),
            haiku_http=sum(c['provider'] == 'haiku' for c in own),
            haiku_replies=sum(c['provider'] == 'haiku' and c.get('operation') != COUNTING for c in own),
            summaries=count, first_summary_after_requests=after,
            inspections=len(list((folder/'actor/verifier_agent').glob('inspection_*'))) if (folder/'actor/verifier_agent').exists() else 0,
            iterations=len(list((folder/'actor').glob('iter_*'))) if (folder/'actor').exists() else 0))
    return rows


def counted(row):
    """A position takes part when it has a native score (finished, or interrupted with known results and graded)."""
    return row is not None and row['reward'] in (0, 1)


def taking_part(rows):
    by = {(r['pair'], r['arm']): r for r in rows}
    return by, [i for i in range(1, p.PAIRS+1) if counted(by.get((i, 'N'))) and counted(by.get((i, 'M')))]


def success_judgment(rows):
    """The primary: the one-sided exact sign test on the pairs whose two scores differ."""
    by, used = taking_part(rows)
    out = dict(pairs=used, pairs_left_out=[i for i in range(1, p.PAIRS+1) if i not in used])
    if len(used) < p.PAIRS_MIN:
        return dict(out, complete=False, passed=False, state='incomplete',
                    reason=f'{len(used)} pairs took part; at least {p.PAIRS_MIN} are needed')
    m = {i: by[(i, 'M')]['reward'] for i in used}
    n = {i: by[(i, 'N')]['reward'] for i in used}
    b = sum(m[i] == 1 and n[i] == 0 for i in used)
    c = sum(m[i] == 0 and n[i] == 1 for i in used)
    success = dict(M=sum(m.values()), N=sum(n.values()))
    n_failures = len(used)-success['N']
    value = p.sign_p(b, c)
    out = dict(out, complete=True, success=success, m_only=b, n_only=c,
               both=sum(m[i] == n[i] == 1 for i in used), neither=sum(m[i] == n[i] == 0 for i in used),
               n_failures=n_failures, p_value=round(value, 6), alpha=p.ALPHA, needed=p.threshold(b+c),
               m_worse_p_value=round(p.sign_p(c, b), 6), m_worse=p.sign_p(c, b) <= p.ALPHA+1e-12)
    if n_failures < p.N_FAILURES_MIN:
        return dict(out, passed=False, state='no_room',
                    reason=f'N failed {n_failures} times; below {p.N_FAILURES_MIN} the rule cannot pass')
    passed = value <= p.ALPHA+1e-12
    return dict(out, passed=passed, state='pass' if passed else 'fail')


def interpretation(primary, verdict):
    """The fixed wording (protocol.plan()['interpretation']) for the primary judgment's result."""
    if primary['state'] == 'incomplete':
        return 'incomplete'
    if primary.get('m_worse'):
        return 'worse'
    if primary['state'] == 'no_room':
        return 'no_room'
    if primary['passed']:
        return 'passed'
    return {'adopted': 'fail_adopted', 'not_adopted': 'fail_not_adopted'}.get(verdict, 'fail_unclear')


def secondary(rows, writer_tokens, technical_tokens):
    def arm(name):
        group = [r for r in rows if r['arm'] == name]
        tokens = [r['tokens'] for r in group if r['tokens'] is not None]
        def total(key):
            values = [r[key] for r in group]
            return sum(values) if values and all(v is not None for v in values) else None
        def column(key, digits=None):
            return [r[key] if r[key] is None or digits is None else round(r[key], digits) for r in group]
        def median(key):
            values = [r[key] for r in group if r[key] is not None]
            return round(statistics.median(values), 1) if values else None
        success = sum(r['reward'] == 1 for r in group)
        return dict(n=len(group), success=success, rewards=column('reward'), tokens=column('tokens'),
                    total=total('tokens'), median=statistics.median(tokens) if tokens else None,
                    geometric_mean=round(math.exp(statistics.fmean(math.log(t) for t in tokens))) if tokens else None,
                    tokens_per_success=round(total('tokens')/success) if success and total('tokens') else None,
                    actor_tokens=total('actor_tokens'), verifier_tokens=total('verifier_tokens'),
                    seconds=column('active_seconds', 1), median_seconds=median('active_seconds'),
                    actor_seconds=column('actor_seconds', 1), median_actor_seconds=median('actor_seconds'),
                    first_check_seconds=column('first_check_seconds', 1),
                    median_first_check_seconds=median('first_check_seconds'),
                    verifier_seconds=column('verifier_seconds', 1), wall_secs=column('wall_secs'),
                    inspections=column('inspections'), iterations=column('iterations'), luna_http=column('luna_http'),
                    haiku_http=column('haiku_http'), haiku_replies=column('haiku_replies'),
                    summaries=column('summaries'), first_summary_after_requests=column('first_summary_after_requests'),
                    status=column('actor_status'), interrupted_known=[r['id'] for r in group if r['interrupted_known']],
                    interrupted_unknown=[r['id'] for r in group if r['interrupted_unknown']])
    arms = {a: arm(a) for a in ('M', 'N')}
    by, used = taking_part(rows)
    known = [i for i in used if by[(i, 'M')]['tokens'] is not None and by[(i, 'N')]['tokens'] is not None]
    m = sum(by[(i, 'M')]['tokens'] for i in known) if known else None
    n = sum(by[(i, 'N')]['tokens'] for i in known) if known else None
    full = lambda source: round((m+writer_tokens+source)/n, 4) if m is not None and n else None
    return dict(arms=arms, source_tokens=p.SOURCE_TOKENS, mean_attempt_tokens=p.SOURCE_MEAN_TOKENS,
        writer_tokens=writer_tokens, technical_tokens=technical_tokens, token_pairs=known,
        token_ratio=round(m/n, 4) if m is not None and n else None,
        full_cost_ratio_with_source_once=full(p.SOURCE_TOKENS),
        full_cost_ratio_with_average_attempt=full(p.SOURCE_MEAN_TOKENS))


def streams(rows):
    """Header arrival and longest silence of the Luna streams, and the stall cutoffs (descriptive)."""
    heads = sorted(r['header_seconds'] for r in rows if r.get('header_seconds') is not None)
    gaps = sorted(r['max_gap_seconds'] for r in rows if r.get('max_gap_seconds') is not None)
    stalls = [r for r in rows if r.get('error') or r.get('outcome') == 'no_reply']
    return dict(requests=len(rows), header_seconds_median=statistics.median(heads) if heads else None,
                header_seconds_max=heads[-1] if heads else None, max_gap_seconds_max=gaps[-1] if gaps else None,
                ended_without_reply=stalls)


def main():
    root = p.OUTPUT
    if p.read(root/'STATUS.json')['stage'] not in ('completed', 'stopped_requires_review'):
        raise RuntimeError('Only analyze after the finite run terminates')
    review = root/'PUBLIC_ADOPTION_REVIEW.json'
    if not review.exists() or p.read(review).get('scores_read') is not False:
        raise RuntimeError('Lock the public adoption review before reading any score')
    finance = audit(p.RUN_ID)
    receipts = reconcile_disk_receipts(finance)
    calls = [dict(provider=k, **r) for k, v in finance['providers'].items() for r in v['rows']]
    rows = position_rows(root, calls)
    ids = {r['id'] for r in p.positions()}
    writer_calls = [c for c in calls if c['position'] == 'writer']
    writer_tokens = sum(c['actual_tokens'] or 0 for c in writer_calls)
    writer_seconds = round(sum(p.read(f)['seconds'] for f in (root/'writer').glob('*/RESULT.json')), 3)
    technical = sum(c['actual_tokens'] or 0 for c in calls if c['position'] not in ids and c['position'] != 'writer')
    unresolved = [c for c in calls if c['state'] not in ('known', 'rejected')]
    terminal, cleanup = p.read(root/'TERMINAL.json'), p.read(root/'CLEANUP.json')
    lock, adoption = p.read(root/'NOTE_LOCK.json'), p.read(review)
    primary = success_judgment(rows)
    result = dict(utc=utc(), primary=primary, interpretation=interpretation(primary, adoption['verdict']),
        adoption_verdict=adoption['verdict'], query_overlap=lock['query_overlap'],
        secondary=secondary(rows, writer_tokens, technical), rows=rows,
        note=dict(sha256=p.read(root/'NOTE.json')['sha256'], chars=len(p.read(root/'NOTE.json')['text']),
                  lock=lock, writer_requests=[c['id'] for c in writer_calls], writer_seconds=writer_seconds),
        adoption_review=dict(path=str(review), sha256=p.sha(review)),
        cap_truncations=jsonl(root/'transport/CAP_TRUNCATIONS.jsonl'),
        cpa_refusals=jsonl(root/'transport/CPA_REFUSALS.jsonl'),
        luna_streams=streams(jsonl(root/'transport/LUNA_STREAMS.jsonl')),
        luna_recoveries=jsonl(root/'transport/LUNA_RECOVERIES.jsonl'),
        actor_stops=jsonl(root/'transport/ACTOR_STOPS.jsonl'),
        observation_trims=jsonl(root/'transport/OBSERVATION_TRIMS.jsonl'),
        clean=dict(failure=terminal['failure'], cleanup_passed=cleanup['passed'], unresolved=unresolved,
                   all_positions_accounted=terminal.get('all_positions_accounted'),
                   interrupted_known=[r['id'] for r in rows if r['interrupted_known']],
                   interrupted_unknown=[r['id'] for r in rows if r['interrupted_unknown']]),
        finance={k: finance[k] for k in ('http', 'known_tokens', 'estimated_usd', 'tokens_plus_risk', 'usd_plus_risk')},
        providers={k: dict(http=v['http'], states=v['states'], operations=v['operations'], tokens=v['known_tokens'],
                           usd=v['estimated_usd']) for k, v in finance['providers'].items()},
        disk_receipts=len(receipts), elapsed_seconds=cleanup['elapsed_seconds'],
        schedule=jsonl(root/'SCHEDULE.jsonl'), cash='Model price estimates; cash settlement unknown')
    claim(root/'ANALYSIS.json', result)
    print(json.dumps(dict(interpretation=result['interpretation'],
                          primary={k: primary.get(k) for k in ('state', 'success', 'm_only', 'n_only', 'p_value')}),
                     ensure_ascii=False))


if __name__ == '__main__':
    main()

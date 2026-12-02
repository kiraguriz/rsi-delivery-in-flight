"""Each task's screening class by the fixed rule, from locked public records and native scores; the rest is descriptive."""
import json
from pathlib import Path
import statistics
from . import protocol as p
from rsiagent_return_v3.records import claim, utc
from opus_hybrid_calibration_20261102.financial_audit import audit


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
        rows.append(dict(pos, started=(folder/'START.json').exists(), outcome=lock.get('outcome'),
            interrupted_known=(folder/'INTERRUPTED_KNOWN.json').exists(),
            interrupted_unknown=(folder/'INTERRUPTED_UNKNOWN.json').exists(),
            actor_status=result.get('status'), wall_secs=result.get('wall_secs'),
            active_seconds=lock.get('active_seconds'), reward=reward,
            tokens=sum(c['actual_tokens'] for c in own) if known and own else None, actor_tokens=part('luna'),
            verifier_tokens=part('haiku'), http=len(own),
            inspections=len(list((folder/'actor/verifier_agent').glob('inspection_*'))) if (folder/'actor/verifier_agent').exists() else 0,
            iterations=len(list((folder/'actor').glob('iter_*'))) if (folder/'actor').exists() else 0))
    return rows


def streams(rows):
    """Header arrival and longest silence of the Luna streams, and the stall cutoffs (descriptive)."""
    heads = sorted(r['header_seconds'] for r in rows if r.get('header_seconds') is not None)
    gaps = sorted(r['max_gap_seconds'] for r in rows if r.get('max_gap_seconds') is not None)
    stalls = [r for r in rows if r.get('error') or r.get('outcome') == 'no_reply']
    return dict(requests=len(rows), header_seconds_median=statistics.median(heads) if heads else None,
                header_seconds_max=heads[-1] if heads else None, max_gap_seconds_max=gaps[-1] if gaps else None,
                ended_without_reply=stalls)


def summary(rows):
    out = {}
    for t in p.TASKS:
        group = [r for r in rows if r['task'] == t]
        scored = [r for r in group if r['reward'] in (0, 1)]
        successes = sum(r['reward'] == 1 for r in scored)
        interrupted = sum(r['interrupted_known'] or r['interrupted_unknown'] for r in group)
        tokens = [r['tokens'] for r in group if r['tokens'] is not None]
        walls = [r['wall_secs'] for r in group if r['wall_secs'] is not None]
        out[t] = dict(positions=len(group), scored=len(scored), successes=successes, interrupted=interrupted,
                      cls=p.classify(len(scored), successes, interrupted),
                      tokens=[r['tokens'] for r in group], median_tokens=statistics.median(tokens) if tokens else None,
                      median_wall_secs=round(statistics.median(walls), 1) if walls else None,
                      actor_status=[r['actor_status'] for r in group], inspections=[r['inspections'] for r in group])
    return out


def main():
    root = p.OUTPUT
    if p.read(root/'STATUS.json')['stage'] not in ('completed', 'stopped_requires_review'):
        raise RuntimeError('Only analyze after the finite run terminates')
    finance = audit(p.RUN_ID)
    receipts = reconcile_disk_receipts(finance)
    calls = [dict(provider=k, **r) for k, v in finance['providers'].items() for r in v['rows']]
    rows = position_rows(root, calls)
    tasks = summary(rows)
    ids = {r['id'] for r in p.positions()}
    unresolved = [c for c in calls if c['state'] not in ('known', 'rejected')]
    terminal, cleanup = p.read(root/'TERMINAL.json'), p.read(root/'CLEANUP.json')
    result = dict(utc=utc(), tasks=tasks, room=[t for t, v in tasks.items() if v['cls'] == 'room'], rows=rows,
        technical_tokens=sum(c['actual_tokens'] or 0 for c in calls if c['position'] not in ids),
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
        providers={k: dict(http=v['http'], states=v['states'], tokens=v['known_tokens'], usd=v['estimated_usd'])
                   for k, v in finance['providers'].items()},
        disk_receipts=len(receipts), elapsed_seconds=cleanup['elapsed_seconds'],
        schedule=jsonl(root/'SCHEDULE.jsonl'), cash='Model price estimates; cash settlement unknown')
    claim(root/'ANALYSIS.json', result)
    print(json.dumps({t: {k: v[k] for k in ('scored', 'successes', 'interrupted', 'cls')} for t, v in tasks.items()},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()

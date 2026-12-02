"""Mechanism gates from public delivery records; L/N outcomes are descriptive only."""
import json
from pathlib import Path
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
        start = p.read(folder/'START.json')['epoch'] if (folder/'START.json').exists() else None
        lock = p.read(folder/'PUBLIC_LOCK.json') if (folder/'PUBLIC_LOCK.json').exists() else {}
        result = p.read(folder/'actor/result.json') if (folder/'actor/result.json').exists() else {}
        own = [c for c in calls if c['position'] == pos['id']]
        known = all(c['state'] == 'known' and c['actual_tokens'] is not None for c in own)
        def part(provider):
            return sum(c['actual_tokens'] for c in own if c['provider'] == provider) if known else None
        reward = p.read(folder/'RESULT.json')['reward'] if (folder/'RESULT.json').exists() else None
        rows.append(dict(pos, started=start, ended=lock.get('ended_epoch'), outcome=lock.get('outcome'),
            actor_status=result.get('status'), wall_secs=result.get('wall_secs'), reward=reward,
            tokens=sum(c['actual_tokens'] for c in own) if known else None, actor_tokens=part('luna'),
            verifier_tokens=part('haiku'), http=len(own),
            inspections=len(list((folder/'actor/verifier_agent').glob('inspection_*'))) if (folder/'actor/verifier_agent').exists() else 0,
            iterations=len(list((folder/'actor').glob('iter_*'))) if (folder/'actor').exists() else 0))
    return rows


def delivery_timeline(root, rows, notes):
    by_id = {n['id']: n for n in notes}
    out = []
    for row in rows:
        if row['arm'] != 'L':
            continue
        events = jsonl(root/'positions'/row['id']/'DELIVERY.jsonl')
        requests = [e for e in events if e['kind'] == 'actor_request']
        programs = [e for e in events if e['kind'] == 'subsequent_program']
        for e in requests:
            for nid in e['note_ids']:
                later_requests = [r for r in requests if r['ordinal'] > e['ordinal']]
                later_programs = [g for g in programs if nid in g['note_ids_available']]
                out.append(dict(position=row['id'], note=nid, trigger=by_id[nid]['provenance'].get('checkpoint'),
                    request_ordinal=e['ordinal'], delivered_after_receiver_start=round(e['sent_at']-row['started'], 1),
                    receiver_seconds_remaining=round(row['ended']-e['sent_at'], 1) if row['ended'] else None,
                    later_actor_requests=len(later_requests), later_programs=len(later_programs),
                    source_ended_at_delivery=e['source_ended']))
    return out


def main():
    root = p.OUTPUT
    if p.read(root/'STATUS.json')['stage'] not in ('completed', 'stopped_requires_review'):
        raise RuntimeError('Only analyze after the finite run terminates')
    finance = audit(p.RUN_ID)
    receipts = reconcile_disk_receipts(finance)
    calls = [dict(provider=k, **r) for k, v in finance['providers'].items() for r in v['rows']]
    rows = position_rows(root, calls)
    source = next(r for r in rows if r['arm'] == 'source')
    auto = p.read(root/'AUTO_NOTES.json') if (root/'AUTO_NOTES.json').exists() else dict(notes=[], ended_at=None)
    notes = auto['notes']
    source_end = auto.get('ended_at')
    timeline = delivery_timeline(root, rows, notes)
    triggers = jsonl(root/'writer/TRIGGERS.jsonl')
    writer_calls = [c for c in calls if c['position'] == 'writer']
    m1 = [t for t in timeline if t['trigger'] == 'fault_fix' and not t['source_ended_at_delivery']
          and t['later_actor_requests'] >= 1 and t['later_programs'] >= 1]
    unresolved = [c for c in calls if c['state'] != 'known']
    terminal, cleanup = p.read(root/'TERMINAL.json'), p.read(root/'CLEANUP.json')
    receivers = [r for r in rows if r['arm'] != 'source']
    gates = dict(
        M1_timely_delivery=bool(m1),
        M2_clean_run=terminal['failure'] is None and cleanup['passed'] and not unresolved
                     and all((r['outcome'] or {}).get('state') == 'actor_ended' for r in rows),
        M3_consistent_verdicts=all(not (r['actor_status'] == 'done' and r['reward'] == 0) for r in receivers))
    def arm(name):
        group = [r for r in receivers if r['arm'] == name]
        return dict(n=len(group), success=sum(r['reward'] == 1 for r in group),
                    tokens=[r['tokens'] for r in group], actor_tokens=[r['actor_tokens'] for r in group],
                    wall_secs=[r['wall_secs'] for r in group], inspections=[r['inspections'] for r in group])
    result = dict(utc=utc(), rows=rows, gates=gates, m1_evidence=m1, delivery=timeline,
        notes=[dict(id=n['id'], trigger=n['provenance'].get('checkpoint'), observation=n['provenance'].get('observation'),
                    published_after_source_start=round(n['published_at']-source['started'], 1), chars=len(n['text']))
               for n in notes],
        source_end_after_source_start=round(source_end-source['started'], 1) if source_end else None,
        writer=dict(calls=len(writer_calls), triggers=triggers,
                    tokens=sum(c['actual_tokens'] or 0 for c in writer_calls)),
        descriptive=dict(L=arm('L'), N=arm('N'), warning='Two L and one N on one task: no effect claim'),
        finance={k: finance[k] for k in ('http', 'known_tokens', 'estimated_usd', 'tokens_plus_risk', 'usd_plus_risk')},
        providers={k: dict(http=v['http'], states=v['states'], tokens=v['known_tokens'], usd=v['estimated_usd'])
                   for k, v in finance['providers'].items()},
        disk_receipts=len(receipts), unresolved=unresolved, elapsed_seconds=cleanup['elapsed_seconds'],
        schedule=jsonl(root/'SCHEDULE.jsonl'), cash='Model price estimates; cash settlement unknown')
    claim(root/'ANALYSIS.json', result)
    print(json.dumps(dict(gates=gates, notes=result['notes'], writer_calls=len(writer_calls)), ensure_ascii=False))


if __name__ == '__main__':
    main()

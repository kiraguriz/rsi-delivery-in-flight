"""The pre-registered L vs O comparison from locked public records; everything else is descriptive."""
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
        start = p.read(folder/'START.json') if (folder/'START.json').exists() else {}
        lock = p.read(folder/'PUBLIC_LOCK.json') if (folder/'PUBLIC_LOCK.json').exists() else {}
        result = p.read(folder/'actor/result.json') if (folder/'actor/result.json').exists() else {}
        own = [c for c in calls if c['position'] == pos['id']]
        known = all(c['state'] == 'known' and c['actual_tokens'] is not None for c in own)
        def part(provider):
            return sum(c['actual_tokens'] for c in own if c['provider'] == provider) if known else None
        reward = p.read(folder/'RESULT.json')['reward'] if (folder/'RESULT.json').exists() else None
        rows.append(dict(pos, started=start.get('epoch'), notes_at_start=start.get('note_ids_published'),
            ended=lock.get('ended_epoch'), outcome=lock.get('outcome'),
            interrupted_known=(folder/'INTERRUPTED_KNOWN.json').exists(),
            actor_status=result.get('status'), wall_secs=result.get('wall_secs'), reward=reward,
            tokens=sum(c['actual_tokens'] for c in own) if known else None, actor_tokens=part('luna'),
            verifier_tokens=part('haiku'), http=len(own),
            inspections=len(list((folder/'actor/verifier_agent').glob('inspection_*'))) if (folder/'actor/verifier_agent').exists() else 0,
            iterations=len(list((folder/'actor').glob('iter_*'))) if (folder/'actor').exists() else 0))
    return rows


def delivery_rows(root, rows):
    out = []
    for row in rows:
        if row['arm'] not in ('L', 'O', 'N'):
            continue
        requests = [e for e in jsonl(root/'positions'/row['id']/'DELIVERY.jsonl') if e['kind'] == 'actor_request']
        carried = [e for e in requests if e['note_ids']]
        first = carried[0] if carried else None
        out.append(dict(position=row['id'], block=row['block'], arm=row['arm'], requests=len(requests),
            notes_at_start=row['notes_at_start'], notes_received=sorted({n for e in carried for n in e['note_ids']}),
            first_delivery_ordinal=first['ordinal'] if first else None,
            first_delivery_after_start=round(first['sent_at']-row['started'], 1) if first and row['started'] else None,
            receiver_seconds_after_first_delivery=round(row['ended']-first['sent_at'], 1) if first and row['ended'] else None,
            any_note_before_source_end=any(not e['source_ended'] for e in carried)))
    return out


def decision(rows, writer):
    """writer: block id -> that block's writer tokens, all charged to L."""
    receivers = [r for r in rows if r['arm'] in ('L', 'O', 'N')]
    blocks = sorted({r['block'] for r in receivers})
    by = {(r['block'], r['arm']): r for r in receivers}
    complete = (len(receivers) == 3*len(blocks) > 0
                and all(r['reward'] in (0, 1) and r['tokens'] is not None for r in receivers))

    def versus(other):
        if not complete:
            return dict(passed=False, reason='Incomplete: not every receiver was scored with known tokens')
        live = {b: by[(b, 'L')]['tokens']+writer.get(b, 0) for b in blocks}
        base = {b: by[(b, other)]['tokens'] for b in blocks}
        success = dict(L=sum(by[(b, 'L')]['reward'] == 1 for b in blocks),
                       **{other: sum(by[(b, other)]['reward'] == 1 for b in blocks)})
        ratio = sum(live.values())/sum(base.values())
        lower = sum(live[b] < base[b] for b in blocks)
        return dict(passed=success['L'] >= success[other] and ratio <= .9 and lower >= 2,
                    ratio=round(ratio, 4), blocks_lower=lower, success=success,
                    L_plus_writer=live, **{other+'_tokens': base})
    return dict(complete=complete, primary=dict(comparison='L vs O', **versus('O')),
                secondary=dict(comparison='L vs N', **versus('N')))


def main():
    root = p.OUTPUT
    if p.read(root/'STATUS.json')['stage'] not in ('completed', 'stopped_requires_review'):
        raise RuntimeError('Only analyze after the finite run terminates')
    finance = audit(p.RUN_ID)
    receipts = reconcile_disk_receipts(finance)
    calls = [dict(provider=k, **r) for k, v in finance['providers'].items() for r in v['rows']]
    rows = position_rows(root, calls)
    writer = {b['id']: sum(c['actual_tokens'] or 0 for c in calls if c['position'] == 'writer-'+b['id']) for b in p.blocks()}
    blocks = []
    for b in p.blocks():
        auto = root/'blocks'/b['id']/'AUTO_NOTES.json'
        auto = p.read(auto) if auto.exists() else dict(notes=[], ended_at=None)
        source = next(r for r in rows if r['id'] == b['id']+'-source')
        first = min((r['started'] for r in rows if r['block'] == b['id'] and r['arm'] != 'source' and r['started']), default=None)
        blocks.append(dict(block=b['id'], source_tokens=source['tokens'], writer_tokens=writer[b['id']],
            writer_calls=sum(c['position'] == 'writer-'+b['id'] for c in calls),
            source_end_after_start=round(auto['ended_at']-source['started'], 1) if auto.get('ended_at') and source['started'] else None,
            source_ended_before_first_receiver=bool(auto.get('ended_at') and first and auto['ended_at'] <= first),
            notes=[dict(id=n['id'], trigger=n['provenance'].get('checkpoint'), chars=len(n['text']),
                        published_after_source_start=round(n['published_at']-source['started'], 1) if source['started'] else None)
                   for n in auto['notes']],
            triggers=jsonl(root/'blocks'/b['id']/'writer/TRIGGERS.jsonl')))
    unresolved = [c for c in calls if c['state'] != 'known']
    terminal, cleanup = p.read(root/'TERMINAL.json'), p.read(root/'CLEANUP.json')
    def arm(name):
        group = [r for r in rows if r['arm'] == name]
        return dict(n=len(group), success=sum(r['reward'] == 1 for r in group), tokens=[r['tokens'] for r in group],
                    actor_tokens=[r['actor_tokens'] for r in group], wall_secs=[r['wall_secs'] for r in group],
                    inspections=[r['inspections'] for r in group])
    result = dict(utc=utc(), decision=decision(rows, writer), rows=rows, blocks=blocks, delivery=delivery_rows(root, rows),
        descriptive={a: arm(a) for a in ('L', 'O', 'N')},
        cap_truncations=jsonl(root/'transport/CAP_TRUNCATIONS.jsonl'),
        clean=dict(failure=terminal['failure'], cleanup_passed=cleanup['passed'], unresolved=unresolved,
                   all_positions_accounted=terminal.get('all_positions_accounted'),
                   interrupted_known=[r['id'] for r in rows if r['interrupted_known']]),
        finance={k: finance[k] for k in ('http', 'known_tokens', 'estimated_usd', 'tokens_plus_risk', 'usd_plus_risk')},
        providers={k: dict(http=v['http'], states=v['states'], tokens=v['known_tokens'], usd=v['estimated_usd'])
                   for k, v in finance['providers'].items()},
        disk_receipts=len(receipts), elapsed_seconds=cleanup['elapsed_seconds'],
        schedule=jsonl(root/'SCHEDULE.jsonl'), cash='Model price estimates; cash settlement unknown')
    claim(root/'ANALYSIS.json', result)
    print(json.dumps(dict(decision=result['decision'], blocks=[{k: b[k] for k in ('block', 'writer_calls', 'source_ended_before_first_receiver')}
                                                               for b in blocks]), ensure_ascii=False))


if __name__ == '__main__':
    main()

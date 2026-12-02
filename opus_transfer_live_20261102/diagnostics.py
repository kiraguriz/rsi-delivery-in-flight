"""Second calculation path from raw receipts, plus public timing and resource evidence."""
from collections import defaultdict
from datetime import datetime
import json
import math
import sqlite3

from . import protocol as p
from .analyze import read, save, csv_write, jsonl


def main():
    summary = read(p.HERE / 'analysis/summary.json')
    roles = defaultdict(lambda: dict(http=0, tokens=0, estimated_usd=0.0))
    operations = defaultdict(lambda: dict(http=0, tokens=0, estimated_usd=0.0))
    with sqlite3.connect('file:/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        ledger = {x['id']: dict(x) for x in db.execute('SELECT * FROM calls WHERE run_id=?', (p.RUN_ID,))}
    ids = set()
    for file in (p.OUTPUT / 'transport/requests').glob('*/CLIENT_RECEIPT.json'):
        r = read(file)
        assert r['request_id'] == file.parent.name and r['request_id'] not in ids
        ids.add(r['request_id'])
        original = ledger[r['request_id']]
        assert r == json.loads(original['receipt'])
        tokens = r['usage']['input_tokens'] + r['usage']['output_tokens']
        usd = r['cost']['amount']
        assert tokens == original['actual_tokens']
        assert math.isclose(usd, original['estimated_usd'], abs_tol=1e-12)
        for item in (roles[(r['position'], r['framework_role'])], operations[r['operation']]):
            item['http'] += 1
            item['tokens'] += tokens
            item['estimated_usd'] += usd
    assert ids == set(ledger)
    total = dict(http=sum(x['http'] for x in roles.values()), tokens=sum(x['tokens'] for x in roles.values()),
                 estimated_usd=sum(x['estimated_usd'] for x in roles.values()))
    assert total['http'] == summary['total']['http'] and total['tokens'] == summary['total']['actual_tokens']
    assert math.isclose(total['estimated_usd'], summary['total']['estimated_usd'], abs_tol=1e-12)
    rows = [dict(position=pos, role=role, **x) for (pos, role), x in sorted(roles.items())]
    groups = {x['arm']: x for x in summary['groups']}
    source = next(x for x in summary['positions'] if x['arm'] == 'source')
    scenarios = []
    for arm in ('A', 'H'):
        g, n = groups[arm], groups['N']
        all_tokens = source['actual_tokens'] + g['actual_tokens']
        all_usd = source['estimated_usd'] + g['estimated_usd']
        scenarios.append(dict(arm=arm, source_plus_three_receivers_tokens=all_tokens,
            source_plus_three_receivers_estimated_usd=all_usd,
            token_change_vs_three_empty=all_tokens / n['actual_tokens'] - 1,
            estimated_usd_change_vs_three_empty=all_usd / n['estimated_usd'] - 1,
            extrapolated_token_breakeven_receivers=source['actual_tokens'] / ((n['actual_tokens']-g['actual_tokens'])/3),
            assumptions='Hypothetical deployment comparison: one source investment versus three no-note receivers, '
                        'same 2:1 target mix and observed tiny-sample mean repeated; excludes H external review cost.'))
    events = []
    for file in (p.OUTPUT / 'positions').glob('*/CONTAINERS.jsonl'):
        for e in jsonl(file):
            if e['kind'] in ('lease', 'released'):
                events.append((e['utc'], e['kind'], e['lease'], e.get('role')))
    held = set(); peak = 0
    for utc, kind, lease, role in sorted(events):
        if kind == 'lease':
            assert lease not in held
            held.add(lease)
        else:
            assert lease in held
            held.remove(lease)
        peak = max(peak, len(held))
    assert not held
    notes = read(p.OUTPUT / 'AUTO_NOTES.json')['notes']
    fix_time = (p.OUTPUT / 'positions/source-1/actor/iter_09/trace.txt').stat().st_mtime
    timing = []
    for r in summary['positions']:
        if r['arm'] != 'L':
            continue
        lock = read(p.OUTPUT / 'positions' / r['id'] / 'PUBLIC_LOCK.json')
        end = datetime.fromisoformat(lock['utc']).timestamp()
        timing.append(dict(position=r['id'], candidate_locked_utc=lock['utc'],
                          seconds_remaining_after_source_fix=end-fix_time,
                          useful_note_published_after_candidate_lock_seconds=notes[2]['published_at']-end))
    result = dict(raw_receipts_exactly_equal_sqlite=True, raw_receipt_totals=total,
        operations=dict(operations), source_cost=source, deployment_scenarios=scenarios,
        resource_lease_events=len(events), maximum_simultaneous_held_leases=peak,
        allocator_global_container_cap=8, allocator_per_route_cap=4, configured_plan_container_cap=6,
        source_fix_timestamp_from_public_trace_mtime=fix_time,
        source_fix_to_useful_note_seconds=notes[2]['published_at']-fix_time, live_timing=timing,
        caveats=['Lease concurrency is reconstructed from retained lease/release event timestamps.',
                 'The source fix timestamp is trace file mtime, not a dedicated causal event.',
                 'Scenario break-even is arithmetic sensitivity, not validated future savings.'])
    csv_write(p.HERE / 'analysis/roles.csv', rows)
    save(p.HERE / 'analysis/diagnostics.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

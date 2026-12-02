"""All fixed slots and complete costs; no native score is replaced by a verifier.

Primary question (receiver only): with equal native success, is the receiver with the
unedited peer note cheaper? The writer's own tokens are charged to M. The historical
source run (measured with the old Luna verifier) is reported once as a secondary result.
"""
import json
from . import protocol as p
from rsiagent_return_v3.records import claim,utc
from opus_hybrid_calibration_20261102.financial_audit import audit

def position_cost(calls):
    complete=all(c['state']=='known' and c['actual_tokens'] is not None and c['estimated_usd'] is not None for c in calls)
    def part(provider):
        own=[c for c in calls if c.get('provider')==provider]
        return sum(c['actual_tokens'] for c in own) if complete else None
    return dict(tokens=sum(c['actual_tokens'] for c in calls) if complete else None,
        estimated_usd=sum(c['estimated_usd'] for c in calls) if complete else None,
        actor_tokens=part('luna'),verifier_tokens=part('haiku'),
        known_tokens=sum(c['actual_tokens'] or 0 for c in calls),
        tokens_plus_risk=sum(c['actual_tokens'] if c['actual_tokens'] is not None else c['reserved_tokens'] for c in calls),
        usd_plus_risk=sum(c['estimated_usd'] if c['estimated_usd'] is not None else c['reserved_usd'] for c in calls))

def reconcile_disk_receipts(finance):
    import sqlite3
    verified=[]
    for provider,value in finance['providers'].items():
        with sqlite3.connect(p.LEDGERS[provider].as_uri()+'?mode=ro',uri=True) as db:
            for row in value['rows']:
                receipt=db.execute('SELECT receipt FROM calls WHERE run_id=? AND id=?',(p.RUN_ID,row['id'])).fetchone()
                path=p.OUTPUT/'transport'/provider/'requests'/row['id']/'CLIENT_RECEIPT.json'
                # Pending/interrupted rows may have no final receipt. They stay
                # incomplete, never silently acquire a known zero-cost outcome.
                if receipt and receipt[0]:
                    if not path.exists() or p.read(path)!=json.loads(receipt[0]):
                        raise RuntimeError('Disk/ledger receipt mismatch: '+row['id'])
                    verified.append(dict(provider=provider,id=row['id'],sha256=p.sha(path)))
    return verified

def decision(rows,*,writer_tokens,source_tokens,technical_tokens,accounting_complete,cleanup_passed,
             prior_interrupted_tokens=0):
    groups={a:[r for r in rows if r['arm']==a] for a in ('N','M')}
    valid=len(rows)==6 and all(len(v)==3 for v in groups.values()) and all(
        r.get('reward')==1 and r.get('native_original_candidate') is True and r.get('tokens') is not None for r in rows)
    complete_arm={a:len(v)==3 and all(r.get('tokens') is not None for r in v) for a,v in groups.items()}
    n=sum(r['tokens'] for r in groups['N']) if complete_arm['N'] else None
    m=sum(r['tokens'] for r in groups['M']) if complete_arm['M'] else None
    lower=0;pairs=[]
    for pair in (1,2,3):
        matched={r['arm']:r for r in rows if r['pair']==pair}
        known=set(matched)=={'N','M'} and all(matched[a].get('tokens') is not None for a in ('N','M'))
        if known:lower+=matched['M']['tokens']<matched['N']['tokens']
        pairs.append(dict(pair=pair,N=matched.get('N',{}).get('tokens'),M=matched.get('M',{}).get('tokens'),
                          M_lower=known and matched['M']['tokens']<matched['N']['tokens']))
    usable=valid and accounting_complete and n
    receiver=1-(m+writer_tokens)/n if usable else None
    full=1-(m+source_tokens+technical_tokens)/n if usable else None
    sensitivity=1-(m+source_tokens+prior_interrupted_tokens+technical_tokens)/n if usable else None
    gap=(n-m)/3 if usable else None
    break_even=source_tokens/gap if gap and gap>0 else None
    def actor(arm):
        values=[r.get('actor_tokens') for r in groups[arm]]
        return sum(values) if values and all(v is not None for v in values) else None
    return dict(passed=bool(usable and cleanup_passed and lower==3 and receiver is not None and receiver>=.10),
        primary='receiver_only_including_writer',all_six_original_success=valid,
        pairs_lower_receiver_tokens=lower,pairs=pairs,N_tokens=n,M_tokens=m,
        writer_tokens_charged_to_M=writer_tokens,receiver_saving=receiver,
        secondary=dict(full_cost_saving_including_source_once=full,full_cost_10pct=None if full is None else full>=.10,
            prior_interruption_sensitivity_saving=sensitivity,historical_source_tokens=source_tokens,
            new_technical_tokens=technical_tokens,
            break_even_receivers_for_source=break_even,
            actor_only_tokens=dict(N=actor('N'),M=actor('M'))),
        evidence_scope='One fixed source artifact and one fixed target task; no significance/generalization/live claim')

def main():
    if p.read(p.OUTPUT/'STATUS.json')['stage'] not in ('completed','stopped_requires_review'):
        raise RuntimeError('Only analyze after finite run terminates')
    finance=audit(p.RUN_ID);receipts=reconcile_disk_receipts(finance)
    calls=[dict(provider=k,**r) for k,v in finance['providers'].items() for r in v['rows']]
    rows=[]
    for pos in p.positions():
        root=p.OUTPUT/'positions'/pos['id'];row=dict(pos,started=(root/'START.json').exists(),reward=None,
            native_original_candidate=False,tokens=None,estimated_usd=None,queue_seconds=None,active_seconds=None)
        used=[c for c in calls if c['position']==pos['id']]
        if row['started']:
            row.update(position_cost(used))
        if (root/'RESULT.json').exists():
            result=p.read(root/'RESULT.json');lock=p.OUTPUT/'position_locks'/pos['id']/'PUBLIC_LOCK.json'
            if result['position_pregrade_lock_sha256']!=p.sha(lock) or p.read(lock)['scores_read'] is not False:
                raise RuntimeError('Original score lacks pre-score public lock')
            row.update(reward=result['reward'],native_original_candidate=result['native_original_candidate'])
        if (root/'PUBLIC_LOCK.json').exists():row['active_seconds']=p.read(root/'PUBLIC_LOCK.json')['active_seconds']
        q=root/'QUEUE.jsonl'
        if q.exists():row['queue_seconds']=sum(json.loads(x)['seconds'] for x in q.read_text().splitlines())
        rows.append(row)
    ids={r['id'] for r in p.positions()}
    technical=sum(c['actual_tokens'] or 0 for c in calls if c['position'] not in ids)
    complete=all(c['state']=='known' and c['actual_tokens'] is not None and c['estimated_usd'] is not None for c in calls)
    cleanup=p.read(p.OUTPUT/'CLEANUP.json');origin=p.read(p.HERE/'PROVENANCE.json')
    gate=decision(rows,writer_tokens=p.WRITER_TOKENS,source_tokens=origin['source_tokens'],technical_tokens=technical,
        accounting_complete=complete,prior_interrupted_tokens=p.PRIOR_INTERRUPTED_TOKENS,
        cleanup_passed=cleanup['passed'] and p.read(p.OUTPUT/'TERMINAL.json')['locks_released'])
    schedule=p.OUTPUT/'SCHEDULE.jsonl'
    result=dict(utc=utc(),rows=rows,finance=finance,disk_receipts=receipts,source_provenance=origin,decision=gate,
        schedule=[json.loads(x) for x in schedule.read_text().splitlines()] if schedule.exists() else [],
        native_failures_and_missing_retained=True,total_elapsed_seconds=cleanup['elapsed_seconds'],
        wall_time_is_observed_shared_schedule_not_causal_arm_speedup=True,
        actual_billing='Model price estimates; cash settlement unknown')
    claim(p.OUTPUT/'ANALYSIS.json',result)
    print(json.dumps(gate,ensure_ascii=False))

if __name__=='__main__':main()

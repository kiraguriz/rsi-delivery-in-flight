"""Pin already-produced public experience and reconcile its original cost."""
import hashlib
import json
import sqlite3
from . import protocol as p

def save(name,data):
    with (p.HERE/name).open('x') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n')

def main():
    original=p.SOURCE/'AUTO_NOTES.json';data=p.read(original)
    assert data['source_scores_read'] is False
    assert data['text']=='\n\n'.join(n['text'] for n in data['notes'])
    inputs={str(original):p.sha(original)}
    for note in data['notes']:
        assert hashlib.sha256(note['text'].encode()).hexdigest()==note['sha256']
        f=p.SOURCE/'writer'/str(note['provenance']['checkpoint'])/'PUBLIC_INPUT.json'
        assert p.sha(f)==note['provenance']['input_sha256']
        inputs[str(f)]=p.sha(f)
        public=p.read(f)
        assert set(public)<= {'checkpoint','public_files','text','prior_notes','source_instruction'}
        for rel,h in public['public_files'].items():
            q=p.SOURCE/'positions/source-1'/rel
            assert q.name in ('program.sh','program.py','program.md','trace.txt','trace_meta.json'),q.name
            assert p.sha(q)==h
            inputs[str(q)]=h
    rows=[]
    with sqlite3.connect(p.LEDGERS['luna'].as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        for row in db.execute('SELECT * FROM calls WHERE run_id=? ORDER BY created',('opus-transfer-live1',)):
            rec=json.loads(row['receipt'])
            if rec.get('position')!='source-1':continue
            assert row['state']=='known' and row['actual_tokens'] is not None and row['estimated_usd'] is not None
            disk=p.SOURCE/'transport/requests'/row['id']/'CLIENT_RECEIPT.json'
            assert p.read(disk)==rec
            inputs[str(disk)]=p.sha(disk)
            rows.append(dict(id=row['id'],role=rec.get('framework_role'),tokens=row['actual_tokens'],
                             estimated_usd=row['estimated_usd'],receipt_sha256=p.sha(disk)))
    assert len(rows)==61 and sum(r['tokens'] for r in rows)==1030571
    for name in ('instruction.md','task.toml'):inputs[str(p.TASK_DIR/name)]=p.sha(p.TASK_DIR/name)
    save('MATERIAL.json',dict(text=data['text'],sha256=hashlib.sha256(data['text'].encode()).hexdigest(),
        frozen_at=data['ended_at'],unchanged_prior_automatic_text=True,notes=data['notes'],
        source_completed_public_requirements=False,source_native_grade_available=False,
        source_claims_are_observations_not_transfer_guarantees=True))
    save('PROVENANCE.json',dict(inputs=inputs,source_rows=rows,source_http=len(rows),
        source_tokens=sum(r['tokens'] for r in rows),source_estimated_usd=sum(r['estimated_usd'] for r in rows),
        include_source_in_full_cost_once=True,historical_spend_not_new_charge=True,
        source_actor_and_verifier_seconds=902.0767521858215,
        source_full_end_to_end_wall_not_comparable=True))
    save('PLAN.json',p.plan())
    save('APPROVAL_REQUEST.json',dict(approved_by_user=False,run_id=p.RUN_ID,plan_sha256=p.sha(p.HERE/'PLAN.json'),
        user_instruction='你一路做到准备开始新一轮实验再停下来找我复核',
        experimental_actions_authorized=False,work_clock_started=False,
        foreign_unknown_policy='Retain both outcomes/risk; any occupied unknown requires explicit acceptance at launch review',
        no_automatic_launch=True))
    print(json.dumps(dict(note_chars=len(data['text']),source_http=len(rows),source_tokens=sum(r['tokens'] for r in rows),positions=6)))

if __name__=='__main__':main()

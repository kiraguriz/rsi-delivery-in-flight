"""Independent receipt/position audit. Refuses score access before the public review lock."""
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from . import protocol as p


def read(path):return json.loads(Path(path).read_text())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def jsonl(path):return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()] if Path(path).exists() else []
def save(path,value):
    with Path(path).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
def csv_write(path,rows):
    if not rows:return
    with Path(path).open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def blind_public_inventory(output=p.OUTPUT):
    """No result, score, grader contents or private model state are opened here."""
    output=Path(output)
    if not (output/'REVIEW_LOCK.json').exists():raise RuntimeError('Lock H before receiver inspection')
    rows=[];manifest={}
    note_texts={x['id']:x['text'] for x in read(output/'AUTO_NOTES.json')['notes']}
    note_texts['H']=read(output/'REVIEWED_NOTES.json')['text']
    wire={}
    for route_file in (output/'transport/requests').glob('*/ROUTE.json'):
        route=read(route_file)
        if route.get('framework_role')!='target':continue
        receipt_file=route_file.parent/'CLIENT_RECEIPT.json'
        request_file=route_file.parent/'HTTP_REQUEST.json'
        if not receipt_file.exists() or not request_file.exists():continue
        receipt=read(receipt_file)
        if receipt.get('operation')!='generation':continue
        # Parse the envelope, but select only PUBLIC messages/tool observations.
        # Never inspect, decode, print or hash individual private reasoning items.
        envelope=read(request_file)
        strings=[]
        for item in envelope.get('input',[]):
            if item.get('type')=='function_call_output' and isinstance(item.get('output'),str):
                strings.append(item['output'])
            elif item.get('type')=='message':
                content=item.get('content',[])
                if isinstance(content,str):strings.append(content)
                elif isinstance(content,list):
                    strings.extend(x['text'] for x in content if x.get('type') in ('input_text','output_text') and isinstance(x.get('text'),str))
        found=[name for name,text in note_texts.items() if text and any(text in x for x in strings)]
        last=strings[-1] if strings else ''
        wire.setdefault(route['position'],[]).append(dict(request_id=route['request_id'],note_ids_in_public_wire=found,
            stale_json_action_tail_in_latest_public_message='Reply with ONE JSON object:' in last,
            native_action_contract_in_latest_public_message='NATIVE FUNCTION ACTION CHANNEL' in last))
    for row in p.positions():
        root=output/'positions'/row['id'];events=jsonl(root/'DELIVERY.jsonl')
        actor_events=[x for x in events if x['kind']=='actor_request']
        deliveries=[x for x in actor_events if x['note_ids']]
        pre_end=[x for x in deliveries if not x['source_ended']]
        programs=[x for x in events if x['kind']=='subsequent_program']
        public=[]
        for folder in sorted((root/'actor').glob('iter_*')):
            for name in ('program.sh','program.py','trace.txt','trace_meta.json','checks.json'):
                file=folder/name
                if file.is_file():
                    manifest[str(file)]=sha(file)
                    if name.startswith('program.'):public.append((str(file.relative_to(root)),file.read_text(errors='replace')))
        indicators={
          'nginx_config_inspect':[name for name,code in public if 'nginx -T' in code or 'nginx -t' in code],
          'http_observation':[name for name,code in public if 'curl' in code and ('localhost' in code or '127.0.0.1' in code)],
          'deployment_hook':[name for name,code in public if 'post-receive' in code],
          'file_permissions':[name for name,code in public if 'chmod' in code or 'namei' in code],
        }
        rows.append(dict(id=row['id'],arm=row['arm'],task=row['task'],actor_requests=len(actor_events),
            note_request_count=len(deliveries),note_ids=sorted({n for e in deliveries for n in e['note_ids']}),
            note_deliveries_before_source_end=len(pre_end),programs_after_any_delivery=sum(bool(x['note_ids_available']) for x in programs),
            first_delivery_at=min([x['sent_at'] for x in deliveries],default=None),
            actions_matching_source_topics=indicators,
            wire_requests=wire.get(row['id'],[]),
            interpretation='Command presence is not proof that the note caused the action; no semantic adoption inferred.'))
    return dict(utc=datetime.now().astimezone().isoformat(),scores_read=False,
        H_review_lock_sha256=sha(output/'REVIEW_LOCK.json'),positions=rows,public_file_hashes=manifest)


def analyze(output=p.OUTPUT, destination=None):
    output=Path(output);destination=Path(destination or p.HERE/'analysis')
    lock=read(output/'PUBLIC_ADOPTION_REVIEW.json')
    if lock.get('scores_read') is not False or lock['H_review_lock_sha256']!=sha(output/'REVIEW_LOCK.json'):
        raise RuntimeError('Invalid pre-score public review')
    for path,digest in lock['public_file_hashes'].items():
        if sha(path)!=digest:raise RuntimeError('Public artifact changed after blind review')
    if not (output/'CLEANUP.json').exists():raise RuntimeError('Wait for terminal cleanup')
    destination.mkdir(parents=True,exist_ok=False)
    with sqlite3.connect('file:/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        raw=[dict(x) for x in db.execute('SELECT * FROM calls WHERE run_id=?',(p.RUN_ID,))]
        historical=[dict(x) for x in db.execute("SELECT id,run_id,state,reserved_tokens,reserved_usd FROM calls WHERE state IN ('pending','unknown','known_missing_usage')")]
    calls=[];ids=set()
    for x in raw:
        if x['id'] in ids:raise RuntimeError('Duplicate receipt identity')
        ids.add(x['id']);receipt=json.loads(x['receipt'])
        usage=receipt.get('usage') or {}
        calls.append(dict(id=x['id'],position=receipt.get('position'),role=receipt.get('framework_role'),
            requested_model=receipt.get('model'),response_model=receipt.get('response_model'),response_status=receipt.get('response_status'),
            phase=receipt.get('phase'),operation=x['operation'],state=x['state'],actual_tokens=x['actual_tokens'],
            estimated_usd=x['estimated_usd'],risk_tokens=x['reserved_tokens'] if x['actual_tokens'] is None else 0,
            risk_usd=x['reserved_usd'] if x['estimated_usd'] is None else 0,
            input_tokens=usage.get('input_tokens'),output_tokens=usage.get('output_tokens'),
            cached_input=(usage.get('input_tokens_details') or {}).get('cached_tokens'),
            elapsed_seconds=receipt.get('elapsed_seconds'),created=x['created']))
    disk={f.parent.name for f in (output/'transport/requests').glob('*/CLIENT_RECEIPT.json')}
    if disk!=ids:raise RuntimeError(f'Ledger/receipt mismatch: disk={len(disk)} ledger={len(ids)}')
    for row in calls:
        if row['state']=='known' and row['actual_tokens']!=row['input_tokens']+row['output_tokens']:
            raise RuntimeError('Native usage does not reconcile with token ledger')
    positions=[]
    for row in p.positions():
        root=output/'positions'/row['id']
        own=[x for x in calls if x['position']==row['id']]
        result=read(root/'RESULT.json') if (root/'RESULT.json').exists() else {}
        public=read(root/'PUBLIC_LOCK.json') if (root/'PUBLIC_LOCK.json').exists() else {}
        start=read(root/'START.json') if (root/'START.json').exists() else {}
        positions.append(dict(id=row['id'],task=row['task'],arm=row['arm'],replicate=row['replicate'],
            started=bool(start),state=result.get('state','source_ended' if row['arm']=='source' and (output/'AUTO_NOTES.json').exists()
                    else 'interrupted' if (root/'INTERRUPTION.json').exists() else 'not_started'),
            reward=(result.get('score',{}).get('rewards') or {}).get('reward'),actor_status=public.get('actor_status'),
            http=len(own),actual_tokens=sum(x['actual_tokens'] or 0 for x in own),
            risk_tokens=sum(x['risk_tokens'] for x in own),estimated_usd=sum(x['estimated_usd'] or 0 for x in own),
            risk_usd=sum(x['risk_usd'] for x in own),active_seconds=public.get('active_wall_seconds'),
            started_at=start.get('started_at'),source_ended_at_start=start.get('source_ended')))
    groups=[]
    for arm in p.ARMS:
        own=[x for x in positions if x['arm']==arm]
        groups.append(dict(arm=arm,planned=len(own),started=sum(x['started'] for x in own),
            scored=sum(x['state']=='scored' for x in own),success=sum(x['reward']==1 for x in own),
            interrupted=sum(x['state']=='interrupted' for x in own),not_started=sum(x['state']=='not_started' for x in own),
            actual_tokens=sum(x['actual_tokens'] for x in own),risk_tokens=sum(x['risk_tokens'] for x in own),
            estimated_usd=sum(x['estimated_usd'] for x in own),active_seconds=sum(x['active_seconds'] or 0 for x in own)))
    comparisons=[]
    for arm,baseline in (('A','N'),('H','N'),('L','N'),('L','A')):
        pairs=[]
        for task in p.TARGETS:
            left=[x for x in positions if x['arm']==arm and x['task']==task]
            right=[x for x in positions if x['arm']==baseline and x['task']==task]
            complete=all(x['state']=='scored' and not x['risk_tokens'] for x in left+right)
            ml=sum(x['actual_tokens'] for x in left)/len(left);mr=sum(x['actual_tokens'] for x in right)/len(right)
            sl=sum(x['reward']==1 for x in left);sr=sum(x['reward']==1 for x in right)
            pairs.append(dict(task=task,complete=complete,treated_success=sl,control_success=sr,
                              treated_mean_tokens=ml,control_mean_tokens=mr,ratio=ml/mr if mr else None,
                              success_loss=sl<sr,both_fail=sl==sr==0))
        valid=all(x['complete'] and not x['both_fail'] and not x['success_loss'] and x['ratio'] for x in pairs)
        ratio=math.exp(sum(math.log(x['ratio']) for x in pairs)/len(pairs)) if valid else None
        comparisons.append(dict(arm=arm,baseline=baseline,task_details=pairs,interpretable=bool(valid),
            task_equal_geometric_token_ratio=ratio,saving_fraction=1-ratio if ratio else None,
            descriptive_investment_gate=bool(valid and ratio<=.8 and all(x['ratio']<1 for x in pairs)),
            inferential_claim=False))
    costs={}
    for stage in ('source_distillation','summary','generation'):
        chosen=[x for x in calls if x['operation']==stage]
        costs[stage]=dict(http=len(chosen),tokens=sum(x['actual_tokens'] or 0 for x in chosen),
                          estimated_usd=sum(x['estimated_usd'] or 0 for x in chosen))
    pre=read(output/'ENVIRONMENT_PREFLIGHT.json');cleanup=read(output/'CLEANUP.json')
    summary=dict(run_id=p.RUN_ID,positions=positions,groups=groups,comparisons=comparisons,
        total=dict(http=len(calls),known=sum(x['state']=='known' for x in calls),
            actual_tokens=sum(x['actual_tokens'] or 0 for x in calls),risk_tokens=sum(x['risk_tokens'] for x in calls),
            estimated_usd=sum(x['estimated_usd'] or 0 for x in calls),risk_usd=sum(x['risk_usd'] for x in calls),
            elapsed_seconds=cleanup['elapsed_seconds']),stage_costs=costs,
        historical_unresolved=historical,public_adoption_review_sha256=sha(output/'PUBLIC_ADOPTION_REVIEW.json'),
        image_identities=pre['tasks'],cleanup=cleanup,ledger_matches_receipts=True,
        limitations=['One shared source and two target tasks; no independent family replication.',
                    'Model seed labels are not sent to provider.',
                    'Live-first execution and resource competition confound timing comparisons.',
                    'H is agent review; its external assistant compute is absent from CPA ledger.',
                    'No hidden grader internals or private model reasoning were inspected.',
                    'Native container filesystem is ephemeral; raw requests, programs, outputs and grade records remain.'])
    csv_write(destination/'requests.csv',calls);csv_write(destination/'positions.csv',positions);csv_write(destination/'groups.csv',groups)
    save(destination/'summary.json',summary)
    manifest={str(f):dict(sha256=sha(f),bytes=f.stat().st_size) for f in output.rglob('*') if f.is_file()}
    save(destination/'RAW_FILE_MANIFEST.json',dict(root=str(output),files=manifest))
    print(json.dumps(dict(total=summary['total'],groups=groups,comparisons=comparisons),ensure_ascii=False,indent=2))
    return summary


if __name__=='__main__':analyze()

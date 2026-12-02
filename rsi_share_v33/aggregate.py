"""Explicit safe statistics only; never traverse/decode model chain state."""
import json
from datetime import datetime
import sqlite3
from pathlib import Path
from rsiagent_return_v3.records import sha
from . import protocol as p
from . import continuation


def read(path,default=None):
    path=Path(path)
    return json.loads(path.read_text()) if path.is_file() else default


def counts(root,block_id,arm,wave,n,failures=()):
    result=dict(wave=wave,planned=n,started=0,scored=0,success=0,unknown=0,interrupted=0,not_started=0)
    for k in range(1,n+1):
        position=Path(root)/'exams'/f'b{block_id:02d}-{arm}-w{wave}-e{k}'
        if not (position/'START.json').is_file():result['not_started']+=1;continue
        result['started']+=1;data=read(position/'RESULT.json')
        reward=(data.get('score',{}).get('rewards') or {}).get('reward') if data else None
        if data and data.get('state')=='scored' and type(reward) in (int,float) and reward in (0,1):
            result['scored']+=1
            result['success']+=int((data.get('score',{}).get('rewards') or {}).get('reward')==1)
        else:
            interruption=read(position/'INTERRUPTION.json') or {}
            unknown=(interruption.get('request_outcome')=='unknown' or any(
                f.get('position')==position.name and f.get('outcome')=='unknown' for f in failures))
            result['unknown' if unknown else 'interrupted']+=1
    return result


def metered_receipts(output,run_id=None,ledger_rows=None):
    """Reconcile durable SQL reservations, including crashes before file receipt."""
    output=Path(output)
    files={}
    for source in continuation.sources(output):
        for f in (source/'transport/requests').glob('*/CLIENT_RECEIPT.json'):
            if f.parent.name in files:raise RuntimeError('Physical request receipt duplicated across continuation')
            files[f.parent.name]=read(f)
    if ledger_rows is None and run_id:
        ledger=Path(p.PROFILE.raw['budget']['ledger_file'])
        if not ledger.is_file():raise RuntimeError('Admitted CPA run has no durable ledger')
        with sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro',uri=True) as db:
            ledger_rows=[dict(zip(('id','state','reserved_usd','reserved_tokens','estimated_usd','actual_tokens','receipt'),row))
                for row in db.execute('SELECT id,state,reserved_usd,reserved_tokens,estimated_usd,actual_tokens,receipt '
                                      'FROM calls WHERE run_id=?',(run_id,)).fetchall()]
    records=[];file_ids=set(files)
    if ledger_rows is None:
        return [dict(value,ledger_state='known' if value.get('normalized_usage') else 'unknown',receipt_missing=False)
                for value in files.values()]
    for row in ledger_rows:
        value=dict(json.loads(row.get('receipt') or '{}'))
        value.update(files.pop(row['id'],{}))
        value.update(request_id=row['id'],ledger_state=row['state'],receipt_missing=row['id'] not in file_ids,
            reservation_tokens=row['reserved_tokens'],reservation_usd=row['reserved_usd'])
        if row['actual_tokens'] is not None:
            # Only the total is canonical if a crash lost the file breakdown.
            value['accounted_tokens']=row['actual_tokens']
        else:value['normalized_usage']=None
        value['accounted_usd']=row['estimated_usd']
        records.append(value)
    # A receipt absent from the named SQL run is retained but fails reconciliation.
    records += [dict(v,ledger_state='unreconciled',receipt_missing=True) for v in files.values()]
    return records


def receipt_tokens(receipt):
    if receipt.get('accounted_tokens') is not None:return receipt['accounted_tokens']
    usage=receipt.get('normalized_usage')
    return usage['input']+usage['output'] if usage else None


def build(output,plan):
    output=Path(output);lock=read(output/'PUBLIC_LOCK.json')
    if not lock or lock.get('locked') is not True:raise RuntimeError('Safe aggregation requires prior public lock')
    # Join metered receipts with role/position metadata, never HTTP_REQUEST,
    # RECEIPT output, PRIVATE chain or transcript text.
    sources=continuation.sources(output);retained=continuation.bound(output)
    metadata={}
    for source in sources:
        for path in (source/'transport/lanes').glob('*/requests/*/OUTCOME.json'):
            data=read(path)
            if data['request_id'] in metadata:raise RuntimeError('Duplicate outcome receipt')
            metadata[data['request_id']]=(data,path.parts[-4])
    receipts=[]
    campaign=read(output/'CAMPAIGN_CLAIM.json') or {}
    for data in metered_receipts(output,campaign.get('original_model_budget_run_id',campaign.get('run_id'))):
        detail,lane=metadata.get(data.get('request_id'),({},None))
        routes=[read(source/'transport/requests'/data['request_id']/'ROUTE.json') for source in sources]
        route=next((r for r in routes if r is not None),{})
        detail={**detail,**{k:data[k] for k in ('phase','position','framework_role') if k in data},**route}
        lane=route.get('lane') or data.get('lane') or lane
        receipts.append((data,detail,lane))
    failures=[]
    for source in sources:
        for path in (source/'transport/lanes').glob('*/FAILURES.jsonl'):
            failures.extend(json.loads(line) for line in path.read_text().splitlines())
    for receipt,detail,lane in receipts:
        if receipt.get('ledger_state') in ('unknown','pending'):
            failures.append(dict(lane=lane,phase=detail.get('phase'),position=detail.get('position'),
                                 outcome='unknown',source='durable_ledger'))
    cohort_by_block={bid:c for c in plan['cohorts'] for bid in c['block_ids']}
    blocks=[]
    for block in plan['blocks']:
        bid=block['id'];prefix=f'b{bid:02d}';root=continuation.block_root(output,bid,retained)
        shared=0;shared_complete=True;arms={}
        for arm in p.ARMS:
            exam_root=continuation.arm_root(output,bid,arm,retained)
            ar=exam_root/'arms'/arm;result=read(ar/'RESULT.json')
            exams=[counts(exam_root,bid,arm,w,plan['exams_per_checkpoint'],failures) for w in plan['checkpoints']]
            total={k:sum(e[k] for e in exams) for k in ('planned','started','scored','success','unknown','interrupted','not_started')}
            practice=dict(planned=0,started=0,completed=0,verifier_pass=0,unknown=0,interrupted=0,not_started=0)
            for w in range(1,plan['waves']+1):
                course=read(root/'curriculum'/f'w{w}'/'shared_wave/WAVE.json')
                n=course['used_projects'] if course else plan['projects_per_wave']
                practice['planned']+=n
                wave_root=ar/'waves'/f'wave_{w:03d}'
                events=[]
                # Sharing events contain public routing/commit facts, not model
                # reasoning. Read only the narrowly defined branch-start fields.
                log=ar/'SHARING_EVENTS.jsonl'
                if log.exists():
                    events=[json.loads(line) for line in log.read_text().splitlines()]
                starts={e['branch'] for e in events if e.get('kind')=='branch_started'
                        and e.get('wave_index')==w}
                finished=read(wave_root/'PHASE1_RESULT.json')
                episode_outcomes={str(x['project_index']):x['terminal_outcome']
                    for f in (wave_root/'episodes').glob('*/outcome.json') for x in [read(f)]}
                outcomes=(finished or {}).get('outcomes',episode_outcomes)
                completed=len(outcomes)
                if not starts and finished:starts={f'ep{int(i):03d}' for i in finished['outcomes']}
                practice['started']+=len(starts);practice['completed']+=completed
                practice['verifier_pass']+=sum(v=='PASS' for v in outcomes.values())
                unknowns={f.get('position') for f in failures if f.get('lane')==f'{prefix}-{arm}-train-w{w}'
                          and f.get('outcome')=='unknown' and f.get('position') in starts
                          and f.get('position') not in {f'ep{int(i):03d}' for i in outcomes}}
                practice['unknown']+=len(unknowns)
                practice['interrupted']+=max(0,len(starts)-completed-len(unknowns))
                practice['not_started']+=max(0,n-len(starts))
            tokens=dict(training=0,sharing=0,assessment=0,other=0);complete=True
            for receipt,detail,lane in receipts:
                if not lane or not lane.startswith(prefix+'-'+arm+'-'):continue
                number=receipt_tokens(receipt)
                if number is None:complete=False;continue
                if receipt.get('receipt_missing') or receipt.get('ledger_state')!='known':complete=False
                phase=detail.get('phase','')
                category='assessment' if '-e' in lane else 'sharing' if phase.startswith('commit-') else 'training'
                tokens[category]+=number
            started=(ar/'START.json').is_file()
            status='complete' if result and total['scored']==total['planned'] else 'interrupted' if started else 'not_started'
            seconds=result['wall_seconds'] if result else 0
            partial=next((r for r in retained['partial_arms'] if r['block']==bid and r['arm']==arm),None) if retained else None
            if partial:
                meta=continuation.named_source(retained,partial['source_run_id'])/'workers'/prefix/'stages'/('arm-'+arm)
                first=read(meta/'START.json');last=read(meta/'WORKER_EXIT.json')
                seconds=max(0,(datetime.fromisoformat(last['utc'])-datetime.fromisoformat(first['utc'])).total_seconds())
            arms[arm]=dict(status=status,usage_complete=complete,integrity_ok=bool(result and result.get('status','complete')=='complete'),tokens=tokens,
                wall_seconds=seconds,positions=total,practice_positions=practice,exams=exams)
        for receipt,detail,lane in receipts:
            if not lane or not lane.startswith(prefix+'-') or any(lane.startswith(prefix+'-'+a+'-') for a in p.ARMS):continue
            number=receipt_tokens(receipt)
            if number is None:shared_complete=False
            else:shared+=number
            if receipt.get('receipt_missing') or receipt.get('ledger_state')!='known':shared_complete=False
        unknown_unmapped=[r for r,_,lane in receipts if lane is None]
        if unknown_unmapped:
            shared_complete=False
            for a in arms.values():a['usage_complete']=False
        course_lock=read(root/'CURRICULUM_LOCK.json')
        curriculum=dict(locked=bool(course_lock),locked_before_first_arm=bool(course_lock and course_lock.get('training_started') is False),
            sha256=sha(root/'CURRICULUM_LOCK.json') if course_lock else None,
            projects_per_wave=(course_lock or {}).get('projects_per_wave',[]))
        shared_wall=(read(root/'SHARED_COST.json') or {}).get('shared_wall_seconds',0)
        if retained and str(bid) in retained['shared_interruption_overheads']:
            stage=continuation.named_source(retained,retained['shared_interruption_overheads'][str(bid)])/'workers'/prefix/'stages/empty'
            first=read(stage/'START.json');last=read(stage/'WORKER_EXIT.json')
            shared_wall+=max(0,(datetime.fromisoformat(last['utc'])-datetime.fromisoformat(first['utc'])).total_seconds())
        blocks.append(dict(block_id=prefix,task=block['task'],arms=arms,curriculum=curriculum,
            cohort_id=cohort_by_block[bid]['cohort_id'],cohort_arm_order=cohort_by_block[bid]['arm_order'],
            empty_exams=[counts(root,bid,'empty',w,plan['empty_exams'],failures) for w in plan['empty_checkpoints']],
            shared_cost_tokens=shared,shared_cost_complete=shared_complete,
            shared_wall_seconds=shared_wall))
    accounting=dict(known_tokens=0,risk_tokens=0,known_model_usd=0.0,risk_model_usd=0.0,
                    unattributed_known_tokens=0,unattributed_risk_tokens=0,unknown_requests=0,
                    receipt_missing=0,pending_requests=0,unpriced_requests=0)
    for receipt,detail,lane in receipts:
        number=receipt_tokens(receipt)
        if number is not None:
            accounting['known_tokens']+=number
            cash=receipt.get('accounted_usd')
            if cash is None:cash=(receipt.get('cost') or {}).get('amount') or 0
            accounting['known_model_usd']+=cash
            if lane is None:accounting['unattributed_known_tokens']+=number
        else:
            risk=receipt.get('reservation_tokens') or 0;accounting['risk_tokens']+=risk
            accounting['risk_model_usd']+=receipt.get('reservation_usd') or 0
            if lane is None:accounting['unattributed_risk_tokens']+=risk
        if receipt.get('accounted_tokens') is not None and receipt.get('accounted_usd') is None:
            accounting['unpriced_requests']+=1
            accounting['risk_model_usd']+=receipt.get('reservation_usd') or 0
        accounting['unknown_requests']+=receipt.get('ledger_state')=='unknown'
        accounting['pending_requests']+=receipt.get('ledger_state')=='pending'
        accounting['receipt_missing']+=bool(receipt.get('receipt_missing'))
    authorization=None
    campaign=read(output/'CAMPAIGN_CLAIM.json') or {}
    if campaign.get('final_user_approval') is True:
        authorization={k:campaign[k] for k in ('final_user_approval','approval_sha256','runner_freeze_sha256','design_sha256')}
    cohort_receipts=[read(output/'cohorts'/c['cohort_id']/'COHORT_RESULT.json',
        dict(cohort_id=c['cohort_id'],block_ids=[f'b{i:02d}' for i in c['block_ids']],
             arm_order=c['arm_order'],barrier_ok=False,helpers_drained=False)) for c in plan['cohorts']]
    return dict(schema='opus-continuous-safe-v1',cohorts=cohort_receipts,authorization=authorization,accounting_totals=accounting,public_lock=dict(locked=True,scores_revealed_after_lock=True,
                sha256=sha(output/'PUBLIC_LOCK.json')),blocks=blocks,
                elapsed_wall_seconds=(read(output/'REPORT.json') or {}).get('elapsed_wall_seconds'))

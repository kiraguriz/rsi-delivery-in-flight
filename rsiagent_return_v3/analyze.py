"""Read only public outcomes and usage metadata; never private model reasoning."""
import json
from collections import defaultdict
from pathlib import Path
from .records import save,utc,sha

def costs(root):
    groups=defaultdict(lambda:dict(requests=0,exact_input=0,exact_output=0,
                                  estimated_input=0,estimated_output=0,unknown=0,other=0))
    for p in sorted((Path(root)/'requests').glob('*/REQUEST.json')):
        outcome=p.parent/'OUTCOME.json'
        row=json.loads(outcome.read_text()) if outcome.exists() else {'state':'unknown'}
        # REQUEST has full public context; take only classification fields.
        request=json.loads(p.read_text())
        phase=request['phase'];position=request['position']
        for key in ('all',phase,'position:'+position,'role:'+request.get('role','unspecified')):
            dest=groups[key];dest['requests']+=1
            usage=row.get('usage')
            if usage and all(type(usage.get(k)) is int for k in ('prompt_tokens','completion_tokens')):
                prefix='estimated_' if usage.get('estimated') else 'exact_'
                dest[prefix+'input']+=usage['prompt_tokens'];dest[prefix+'output']+=usage['completion_tokens']
            elif row['state']=='unknown':dest['unknown']+=1
            else:dest['other']+=1
    from .continuation import prior_costs
    for key,row in prior_costs(root).items():
        dest=groups[key]
        for field in dest:
            dest[field]+=row[field]
    for row in groups.values():
        row['exact_total']=row['exact_input']+row['exact_output']
        row['estimated_total']=row['estimated_input']+row['estimated_output']
    return dict(groups)

def analyze(root):
    root=Path(root);usage=costs(root)
    positions=[]
    for start in sorted((root/'positions').glob('*/START.json')):
        position=json.loads(start.read_text())['position']
        cost=usage.get('position:'+position['id'],{})
        p=start.parent/'RESULT.json'
        if not p.exists():
            positions.append(dict(id=position['id'],pair=position['pair'],arm=position['arm'],
                state='infrastructure_interruption' if (p.parent/'INTERRUPTION.json').exists() else 'unfinished',
                success=None,wall_seconds=None,score_lock_verified=False,cost=cost))
            continue
        row=json.loads(p.read_text());rewards=row['score'].get('rewards',{})
        if row['position']!=position:raise RuntimeError('Started/scored position identity differs')
        value=rewards.get('reward')
        if type(value) not in (int,float) or value not in (0,1):raise RuntimeError('Native binary reward missing')
        lock=p.parent/'PUBLIC_LOCK.json'
        public=json.loads(lock.read_text())
        grade_start=p.parent/'grading/GRADE_START.json'
        if grade_start.exists() and json.loads(grade_start.read_text())['public_lock_sha256']!=sha(lock):
            raise RuntimeError('Public lock changed after scoring started')
        verifier_pass=public['verifier_route']=='HANDOFF'
        positions.append(dict(id=row['position']['id'],pair=row['position']['pair'],
            arm=row['position']['arm'],state='scored',success=value==1,wall_seconds=row['active_wall_seconds'],
            verifier_pass=verifier_pass,verifier_agrees_with_native=verifier_pass==(value==1),
            score_lock_verified=grade_start.exists(),cost=cost))
    arm={}
    for name in ('none','memory'):
        rows=[p for p in positions if p['arm']==name]
        arm[name]=dict(started=len(rows),not_started=6-len(rows),
            scored=sum(p['success'] is not None for p in rows),
            success=sum(p['success'] is True for p in rows),
            failure=sum(p['success'] is False for p in rows),
            unknown_or_interrupted=sum(p['success'] is None for p in rows),
            exact_tokens=sum(p['cost'].get('exact_total',0) for p in rows),
            estimated_tokens=sum(p['cost'].get('estimated_total',0) for p in rows),
            summed_active_wall_seconds=sum(p['wall_seconds'] or 0 for p in rows))
    source=usage.get('source',{})
    total=usage.get('all',{})
    comparable=(len(positions)==12 and all(p['state']=='scored' for p in positions) and total.get('requests',0)>0
                and all(p['cost'].get('requests',0)>0 for p in positions)
                and all(p['score_lock_verified'] for p in positions)
                and not total.get('unknown',0) and not total.get('other',0))
    has_estimates=total.get('estimated_total',0)>0
    none=arm['none']['exact_tokens']+arm['none']['estimated_tokens']
    memory=arm['memory']['exact_tokens']+arm['memory']['estimated_tokens']
    creation=source.get('exact_total',0)+source.get('estimated_total',0)
    delta=none-(creation+memory)
    achieved=(comparable and arm['memory']['success']>0
              and arm['memory']['success']>=arm['none']['success'] and delta>0)
    per_use=(none-memory)/6 if comparable else None
    learning_path=root/'source/MEMORY_FREEZE.json'
    source_wall=json.loads(learning_path.read_text()).get('source_learning_wall_seconds') if learning_path.exists() else None
    from .continuation import prior_costs
    result=dict(utc=utc(),positions=positions,arms=arm,costs=usage,
        predecessor_costs=prior_costs(root),
        complete_comparison=comparable,contains_estimated_usage=has_estimates,
        cash_price='unknown',unknown_usage_is_zero=False,
        source_creation_tokens=creation,none_total_tokens=none,
        source_learning_wall_seconds=source_wall,
        memory_full_summed_work_seconds=(source_wall+arm['memory']['summed_active_wall_seconds']) if source_wall is not None else None,
        memory_full_cost_tokens=creation+memory,full_cost_saving_tokens=delta,
        pilot_joint_success_and_cost_criterion=achieved if comparable else None,
        descriptive_break_even_uses=(creation/per_use if per_use and per_use>0 else None),
        limits=['One learned source lineage and one receiver task; exploratory only.',
                'Break-even extrapolates this sample; it is not proven scalability.',
                'Infrastructure interruptions and missing usage are not zero-cost failures.',
                'Scheduler throughput is not experience benefit. Cash price is unknown.'])
    save(root/'ANALYSIS.json',result)
    return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('output')
    result=analyze(p.parse_args().output)
    print(json.dumps({k:result[k] for k in ('complete_comparison','contains_estimated_usage',
        'source_creation_tokens','none_total_tokens','memory_full_cost_tokens','full_cost_saving_tokens')}))

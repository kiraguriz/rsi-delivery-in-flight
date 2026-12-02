from pathlib import Path
import json, sqlite3, math, statistics as s
from collections import Counter,defaultdict
P=Path('/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
R=Path('/Volumes/Apple/ResearchRuntime/fline-v1')
A=json.loads((P/'rsi_fline_result_v1_20261128/ANALYSIS.json').read_bytes())
run_ids=list(A['public']['ledger']['by_process_provider'])
paths=json.loads((R/run_ids[-1]/'transport/COMBINED_LIMITS.json').read_bytes())['paths']
group_cost=Counter(); haiku=Counter(); token=Counter()
for provider,path in paths.items():
    db=sqlite3.connect(Path(path).as_uri()+'?mode=ro&immutable=1',uri=True)
    for run in run_ids:
        cell='-'.join(run.split('-')[2:-1])
        rows=db.execute("""SELECT json_extract(receipt,'$.lane'),state,
           CASE WHEN state IN ('known','rejected') THEN estimated_usd ELSE reserved_usd END,
           coalesce(actual_tokens,reserved_tokens), CASE WHEN state IN ('known','rejected') THEN actual_tokens ELSE json_extract(receipt,'$.input_bound') END,
           operation LIKE '%count_tokens' FROM calls WHERE run_id=?""",(run,)).fetchall()
        agg=(len(rows),sum(x[5] for x in rows),sum(x[3] for x in rows),sum(x[2] for x in rows),Counter(x[1] for x in rows));print('ledger',run,provider,agg)
        y=A['public']['ledger']['by_process_provider'][run][provider]
        assert agg[:3]==(y['requests'],y['count_requests'],y['booked_tokens']) and math.isclose(agg[3],y['usd'])
        for lane,state,cost,booked,t,count in rows:
            lane=(lane or '').removeprefix('writer-'); g=lane.split('-a')[0].split('-r')[0]
            group_cost[run,g]+=cost
            if provider=='haiku': haiku[run,g]+=cost
            token[run,lane.split('-r')[0]]+=t
    db.close()
for cell in ('f1-low-eig','f1-low-sched'):
    pub=json.loads((P/'rsi_fline_result_v1_20261128'/cell/'PUBLIC_REVIEW.json').read_bytes())
    for g in pub['groups']:
        key=(g['process'],g['group']); assert math.isclose(g['total_usd'],group_cost[key]) and math.isclose(g['haiku_usd'],haiku[key])
    run=pub['groups'][0]['process']; pp=[p for p in A['peers'] if p['cell']==cell]
    for x in pp: assert token[run,x['id']]==x['tokens']
    print(cell,'tokens',[s.mean(token[run,p['id']] for p in pp if p['arm']==arm) for arm in ('deliver','withhold')])
    root=R/run/'transport'
    for name in ('LUNA_RESENDS','CPA_REFUSALS','CAP_TRUNCATIONS','LUNA_WITHOUT_TOOL_CALL','PRESSURE_STALE_WAITS','HAIKU_ERROR_RESENDS','LUNA_UNSENT_RETRIES','LUNA_INCOMPLETE_RESENDS'):
        path=root/(name+'.jsonl')
        logs=[json.loads(l) for l in path.read_bytes().splitlines()] if path.exists() else []
        print(name,Counter(x['kind'] for x in logs))
E=json.loads((P/'rsi_eline_result_v1_20261127/ANALYSIS.json').read_bytes())
for cell in ('e1-low-eig','e1-low-sched','e1-low-chess'):
    pub=json.loads((P/'rsi_eline_result_v1_20261127'/cell/'PUBLIC_REVIEW.json').read_bytes())
    byid={(r['process'],r['id']):r for r in pub['rows']}
    end={g['group']:byid[g['process'],g['source_position']]['end_epoch'] for g in pub['groups'] if g['source_position']}
    peers=[p for p in E['peers'] if p['cell']==cell and p['clean'] and not p['ended_before_ready']]
    for p in peers:
        if (p['ready_epoch']-p['start_epoch']<25)!=(p['start_epoch']>end[p['group']]):
            print('age/source discrepancy',cell,p['id'],p['ready_epoch']-p['start_epoch'],p['start_epoch']-end[p['group']])
    for name,rows in [('age>=25',[p for p in peers if p['ready_epoch']-p['start_epoch']>=25]),
                      ('start<=source_end',[p for p in peers if p['start_epoch']<=end[p['group']]])]:
        print(cell,name,[(a,len(v),sum(p['score'] for p in v),round(s.mean(p['remaining_seconds'] for p in v),2)) for a in ('deliver','withhold') if (v:=[p for p in rows if p['arm']==a])])

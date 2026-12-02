"""Only published B, C and D analyses. No E outcome input."""
import json
from pathlib import Path
from collections import Counter, defaultdict
from statistics import mean, stdev

base=Path('/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
def read(folder):
    return json.loads((base/folder/'ANALYSIS.json').read_text())


for folder,cell in [('rsi_bline_v2_result_v1_20261121','b2-low-sched'),
                    ('rsi_cline_lste_result_v1_20261125','c1-low-eig')]:
    data=read(folder)
    lookup={(g['block'],g['mode']):g['rewards'] for g in data['scored_groups'] if g['cell']==cell}
    arms=defaultdict(Counter)
    for g in data['public']['groups']:
        if g['cell']!=cell or not g.get('delivery'):
            continue
        score=lookup[g['block'],g['mode']]
        for kind in ('running_ids','received_ids'):
            ids=g['delivery'][kind]
            arms[g['mode']][kind]+=len(ids)
            arms[g['mode']][kind+'_right']+=sum(score.get(p)==1 for p in ids)
    print(cell,{k:dict(v) for k,v in arms.items()})

d=read('rsi_dline_result_v1_20261126')
old=d['scored_groups']
first=d['first_grade']['first']
diffs, percell=[], []
for cell,blocks in first['blocks'].items():
    select={m:{g['block']:g['successes'] for g in old if g['block'] in blocks and g['cell']==cell and g['mode']==m}
            for m in ['on_finish','new_only']}
    ds=[select['on_finish'][b]-select['new_only'][b] for b in blocks]
    print('D paired',cell,len(ds),sum(select['new_only'].values()),sum(select['on_finish'].values()),mean(ds))
    percell.append(mean(ds))
    diffs.extend(ds)
print('D pooled, SD, p',mean(percell),stdev(diffs),first['test'])
ds=d['descriptive']['all']
print('D time/token/upper',*(ds[k]['effect'] for k in ('seconds','tokens','tokens_upper')))
print('D total planned/started/right/unknown',*[sum(g[k] for g in old) for k in ['planned','started','successes','unknown']])
print('D graders',d['grade_agreement']['both_scored'],Counter((x['cell'],x['first'],x['second']) for x in d['grade_agreement']['disagreements']))
print('D totals',[(arm, {k:sum(d['peers'][c][arm][k] for c in first['blocks']) for k in ('peers','received','correct','unknown_score')})
                  for arm in ('new_only','on_finish')])
lookup={(g['cell'],g['block'],g['mode']):g['rewards'] for g in old}
actual=defaultdict(Counter)
for g in d['public']['groups']:
    if g['mode']=='on_finish':
        scores=lookup[g['cell'],g['block'],g['mode']]
        for peer in g.get('peers_at_ready') or []:
            if peer['received']:
                actual[g['cell']]['n']+=1
                actual[g['cell']]['right']+=scores[peer['id']]==1
print('D received',dict(actual))
notes=defaultdict(lambda:[0,0,0,0])
for g in old:
    if g['finished']:
        row=notes[('none' if not g['note'] else ('right' if g['source_score']==1 else 'wrong'))]
        for i,n in enumerate([1,g['successes'],g['started'],g['unknown']]):
            row[i]+=n
print('D group note, count/right/started/unknown',dict(notes))
empty=[g for g in d['public']['groups'] if g.get('writer_state')=='no_note']
print('D writer no_note group states',[(g['cell'],g['group'],g.get('source')) for g in empty])
rows=d['public']['ledger']['by_process_provider']
print('D requests/cost/checker',sum(item['requests'] for run in rows.values() for item in run.values()),
      sum(item['usd'] for run in rows.values() for item in run.values()),sum(run['haiku']['usd'] for run in rows.values()))

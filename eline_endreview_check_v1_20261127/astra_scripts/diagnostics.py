from ledger_rows import *
from fractions import Fraction
G=read(Path('clusters.json'))
ver=Counter(); dels=defaultdict(list); pre=defaultdict(list)
rows=[]
for code,gs in G.items():
    cell='e1-low-'+code
    pub=read(O/cell/'PUBLIC_REVIEW.json'); groups=pub['groups']; bygroup={g['group']:g for g in groups}
    summary=(O/'SUMMARY.zh-CN.md').read_text().splitlines()
    ix={'sched':112,'eig':131,'chess':150}[code]
    for gi,g in enumerate(sorted(groups,key=lambda g:g['block'])):
        root=W/g['process']; gid=g['group']; board=lines(root/'groups'/gid/'BOARD.jsonl')
        gp=next((gg for gg in gs if gg and gg[0]['group']==gid),[])
        for p in gp:
            rej=[e for e in board if e.get('item_kind')=='verifier_rejection' and e['source']==p['id']]
            post=sum(e['epoch']>=p['ready'] for e in rej)
            z=p['z']; ver[z,'has_post']+=int(post>0); ver[z,'n_post']+=post
            ver[z,'pre']+=int(any(e['epoch']<p['ready'] for e in rej))
            msg=[e['epoch']-p['ready'] for e in lines(root/'positions'/p['id']/'DELIVERY.jsonl') if e['epoch']>=p['ready']]
            dels[code,z].append(msg)
            pre[code,z,bool(p['pre'])].append(p['s'])
        # Independently compare displayed group rows, using pre-verified native totals plus timing.
        vals=[x.strip() for x in summary[ix+gi].strip('|').split('|')]
        agg=next(s for s in read(O/'ANALYSIS.json')['scored_groups'] if s['cell']==cell and s['group']==gid)
        sides=[[p for p in gp if p['z']==z] for z in (1,0)]
        predicted=[str(gi+1),f"{agg['successes']}/{agg['started']}",f"{round(g['practice_seconds'])} 秒" if g.get('practice_seconds') else '—',
                   f"{round(g['note_ready_seconds'])} 秒" if g['has_note'] else '—',str(len(gp)) if g['has_note'] else '—',
                   *[f"{sum(p['s'] for p in side)}/{len(side)}" if side else '—' for side in sides]]
        if predicted!=vals[:7]:print('TABLE DIFF',code,gid,predicted,vals[:7])
        if g['empty_retries']:
            marker=read(root/'notes'/gid/'writer'/'1'/'NOTE_REJECTED.json');assert marker['reason']=='empty note' and marker['retry']
        if not g['finished']: assert not g['split']
    for z in [1,0]:
        data=dels[code,z]
        print('next-turn opportunities',code,z,len(data),'at least 1,2,3',*[sum(len(seq)>=k for seq in data) for k in [1,2,3]],'instant,30,60,120',*[sum(any(t>=threshold for t in seq) for seq in data) for threshold in [0,30,60,120]])
        print('pre-stop',code,z,[(sum(pre[code,z,f]),len(pre[code,z,f])) for f in [False,True]])
print('ver recorded refusals',ver)
samples=[p for gs in G.values() for g in gs for p in g]
for label,pred in [('boundary',lambda p:p['t']>2),('no eig',lambda p:p['cell']!='eig'),('wrong source omitted',lambda p:(p['cell'],p['group'])!=('eig','b01-sp'))]:
    dr=[]
    for code in G:
        ps=[p for p in samples if p['cell']==code and pred(p)]
        if ps: dr.append(mean(p['s'] for p in ps if p['z'])-mean(p['s'] for p in ps if not p['z']))
    print(label,dr,mean(dr))

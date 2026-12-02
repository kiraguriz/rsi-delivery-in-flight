from pathlib import Path
from collections import Counter, defaultdict
from fractions import Fraction as F
from itertools import combinations, product
from statistics import mean, median, stdev
import random, math, json, hashlib, sqlite3, re
from types import SimpleNamespace as Row
P=Path('/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
R=Path('/Volumes/Apple/ResearchRuntime/fline-v1')
O=P/'rsi_fline_result_v1_20261128'
K=P/'rsi_fline_v1_20261127'
def read(p): return json.loads(p.read_bytes())
def lines(p): return [json.loads(v) for v in p.read_bytes().splitlines()] if p.is_file() else []
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def score(d,g): return read(d/g/'SCORE.json')['rewards']['reward']
def tally(rows): return (len(rows),sum(x.s for x in rows),sum(x.s2 for x in rows))
def rngdraw(seed,group,ids):
    z=random.Random(f'{seed}/split/{group}')
    a=sorted(ids); z.shuffle(a); coin=z.random()<0.5
    return a,coin,sorted(a[:(len(a)+int(coin))//2])
A=read(O/'ANALYSIS.json')
summary=(O/'SUMMARY.zh-CN.md').read_text().splitlines()
peers=[]; groups=[]; roster={}; pos=[]; pubs={}; issues=[]
for c,leg,seed,limit,lineno in [('eig',2,2026112752,900,113),('sched',1,2026112751,1800,138)]:
    cell='f1-low-'+c
    path=O/cell/'PUBLIC_REVIEW.json'; pub=read(path);pubs[c]=pub
    root=R/f'rsi-fline1-{cell}-{leg}'; evt=lines(root/'SCHEDULE.jsonl')
    meta=A['public']['cells'][cell]
    assert digest(path)==meta['review_sha256']
    sh=digest(K/f'LOCK.{cell}.json')
    assert sh==meta['lock_sha256']==read(root/'WORK_START.json')['lock_sha256']
    records={x['id']:x for x in pub['rows']}
    ap={x['id']:x for x in A['peers'] if x['cell']==cell}
    agg={x['block']:x for x in A['scored_groups'] if x['cell']==cell}
    for b in range(1,21):
        g=f'b{b:02d}-sx'; gp=root/'groups'/g
        raw=read(gp/'GROUP.json'); sp=read(gp/'SPLIT.json'); bar=read(gp/'BARRIER.json')
        source=raw['source']['position']; t=raw['note']['ready_epoch']
        reg={e['position']:e['epoch'] for e in evt if e['kind']=='position_start' and e['group']==g}
        assert raw['starts']==reg and len(reg)==8
        ends={i: read(root/'positions'/i/'PUBLIC_LOCK.json')['ended_epoch'] for i in reg}
        ids=[i for i in reg if reg[i]<=t<ends[i]]
        order,coin,d=rngdraw(seed,g,ids); w=sorted(set(ids)-set(d))
        assert sorted(ids)==sp['in_flight']==bar['running_at_release'] and sp['order']==order and sp['coin']==coin and sp['deliver']==d and sp['withhold']==w
        assert bar['reason']=='note' and bar['waited_seconds']<60 and t==bar['released_epoch'] and all(reg[i]<=bar['source_epoch'] for i in ids)
        start=bar['registered_epoch']; assert not any(start<x<t for x in reg.values())
        ir=next(i for i,e in enumerate(evt) if e['kind']=='barrier_start' and e['group']==g)
        er=next(i for i,e in enumerate(evt) if e['kind']=='barrier_end' and e['group']==g)
        assert ir<er and not any(e.get('group')==g and e['kind']=='position_start' for e in evt[ir+1:er])
        pg=next(x for x in pub['groups'] if x['group']==g)
        assert pg['split']==sp and pg['clean'] and pg['barrier']==bar
        sg=agg[b]; assert sg['source']==source and sg['ready_epoch']==t and sg['clean']
        batch=[]; sgrows=[]; srctime=ends[source]
        for i in reg:
            dr=root/'positions'/i; pl=read(dr/'PUBLIC_LOCK.json'); seal=read(root/'position_locks'/i/'PUBLIC_LOCK.json')
            assert seal['public_lock_sha256']==digest(dr/'PUBLIC_LOCK.json') and seal['delivery_sha256']==digest(dr/'DELIVERY.jsonl')
            s=score(dr,'grading'); s2=score(dr,'grading2')
            assert s in (0,1) and s2 in (0,1)
            st=pl['outcome'].get('actor_status') or 'other'
            log=lines(dr/'DELIVERY.jsonl'); after=[e['epoch']-t for e in log if e['epoch']>=t]
            for e in log:
                expect=e['epoch']>=t and i not in w
                assert e['visible_note_hashes']==([raw['note']['sha256']] if expect else [])
            r=records[i]
            vec=[e for e in log if e['visible_note_hashes']]; receipt=(dr/'DELIVERED.json').is_file()
            assert bool(vec)==receipt==r['received'] and len(after)==r['requests_after_note_ready'] and r['end_epoch']==ends[i] and r['audit_passed']
            if receipt: assert read(dr/'DELIVERED.json')['epoch']==vec[0]['epoch']
            assert not r['stop_tool'] and not r['stop_refusals'] and r['ending']!='gave_up'
            later=[v for v in reg.values() if t<=v<ends[i]]
            priorD=[ends[j] for j in d if j!=i and ends[j]<ends[i]]
            row=Row(c=c,g=g,b=b,i=i,s=int(s),s2=int(s2),st=st,arm='d' if i in d else 'w' if i in w else 'outside',
                t=ends[i]-t,age=t-reg[i],after=after,rec=receipt,met=bool(later),chain=any(x<y for x in priorD for y in later),
                limit=limit,src=source,t0=t,start=reg[i],end=ends[i],submitted=[e['epoch']-t for e in lines(dr/'DECISIONS.jsonl') if e['kind']=='done'])
            sgrows.append(row); pos.append(row)
            if i in ids:
                pp=ap[i]
                assert (pp['score'],pp['second_score'],pp['remaining_seconds'],pp['received'])==(s,s2,row.t,receipt)
                assert (pp['arm']=='deliver')==(i in d) and not pp['ended_before_ready']
                if i in w: assert pp['met_later_start']==row.met
                batch.append(row); peers.append(row)
        for x in sgrows: x.source_score=next(y.s for y in sgrows if y.i==source)
        dt=raw['practice_end_epoch']-min(reg.values()); rt=t-min(reg.values())
        sd=[x for x in batch if x.arm=='d']; sw=[x for x in batch if x.arm=='w']
        nright=sum(x.s for x in sgrows)
        assert (sg['successes'],sg['seconds'],sg['ready_seconds'],sg['source_score'])==(nright,dt,rt,sgrows[0].source_score)
        vals=[str(b),f'{nright}/8',f'{round(dt)} 秒',f'{round(rt)} 秒',f"{round(bar['waited_seconds'])} 秒",str(len(ids)),f'{sum(x.s for x in sd)}/{len(d)}',f'{sum(x.s for x in sw)}/{len(w)}']
        cells=[x.strip() for x in summary[lineno+b-2].split('|')][1:-1]
        if vals!=cells[:8]: issues.append((c,b,'table',vals,cells[:8]))
        missed=[x.i.rsplit('-',1)[1] for x in sd if not x.rec]
        assert all(k in cells[8] for k in missed) and ('来源首次评分是错的' in cells[8])==(not sgrows[0].source_score)
        groups.append(Row(c=c,b=b,rows=batch,dt=dt,rt=rt,held=bar['held_starts'],unstarted=bar['unstarted'],wait=bar['waited_seconds'],correct=nright,source=sgrows[0].source_score,replies=raw['writer']['replies']))
        roster[c,b]=batch
print('group comparison',issues)
assert not issues, issues
def probs(c,field):
    gs=[g for g in groups if g.c==c]; xs=[x for g in gs for x in g.rows]
    nd=sum(x.arm=='d' for x in xs); nw=len(xs)-nd
    total=sum(getattr(x,field) for x in xs); seen=sum(getattr(x,field) for x in xs if x.arm=='d')
    hist=Counter({0:1})
    for g in gs:
        n=len(g.rows); k=sum(x.arm=='d' for x in g.rows); h=sum(getattr(x,field) for x in g.rows)
        new=Counter()
        for i in range(max(0,k-n+h),min(k,h)+1):
            for j,m in hist.items(): new[j+i]+=m*math.comb(h,i)*math.comb(n-h,k-i)
        hist=new
    def delta(s): return F(s,nd)-F(total-s,nw)
    return {delta(s):m for s,m in hist.items()},delta(seen)
for field in ['s','s2']:
    dd,aa=zip(*(probs(c,field) for c in ['eig','sched']))
    h=sum(v*z for (i,v),(j,z) in product(dd[0].items(),dd[1].items()) if i+j>=sum(aa))
    print(field,'single',[(str(F(sum(v for i,v in d.items() if i>=a),sum(d.values()))),float(a)) for d,a in zip(dd,aa)],'joint',F(h,math.prod(sum(d.values()) for d in dd)),sum(aa)/2)
# Independent fixed-count time randomization; set order by actual arm then position for seed reproducibility.
N=200000
def mc(c,rng):
    xs=[x for x in peers if x.c==c]; d=[x.t for x in xs if x.arm=='d']; w=[x.t for x in xs if x.arm=='w']; total=sum(d+w)
    ss=[0.]*N
    for b in range(1,21):
        g=sorted(roster[c,b],key=lambda x:(x.arm,x.i))
        k=sum(x.arm=='d' for x in g)
        choices=[sum(x.t for x in combo) for combo in combinations(g,k)]
        ss=list(map(float.__add__,ss,rng.choices(choices,k=N)))
    return mean(d)/mean(w), [(v/(total-v))*(len(w)/len(d)) for v in ss]
joint_rng=random.Random(2026112762); sims=[]
for c,seed in [('eig',2026112765),('sched',2026112766)]:
    obs,u=mc(c,random.Random(seed)); print('time',c,obs,sum(v<=obs+1e-12 for v in u)); sims.append(mc(c,joint_rng))
print('joint time',math.sqrt(sims[0][0]*sims[1][0]),sum(x*y<=sims[0][0]*sims[1][0]+1e-12 for x,y in zip(sims[0][1],sims[1][1])))
for field,seed in [('s',2026112763),('s2',2026112763),('t',2026112764)]:
    rng=random.Random(seed); cells=[]
    for c in ('eig','sched'):
        cells.append([(len(d),sum(getattr(x,field) for x in d),len(w),sum(getattr(x,field) for x in w)) for g in groups if g.c==c for d,w in [([x for x in g.rows if x.arm=='d'],[x for x in g.rows if x.arm=='w'])]])
    est=[[],[],[]]
    for _ in range(10000):
        pair=[]
        for j,cell in enumerate(cells):
            n,s,m,u=map(sum,zip(*rng.choices(cell,k=20)))
            pair.append((s/n)/(u/m) if field=='t' else s/n-u/m); est[j].append(pair[-1])
        est[2].append(math.prod(pair)**.5 if field=='t' else mean(pair))
    def quantile(v,q):
        v=sorted(v); i=q*(len(v)-1); j=math.floor(i)
        return v[j]+(i-j)*(v[math.ceil(i)]-v[j])
    limits=[(quantile(v,.025),quantile(v,.975)) for v in est]
    result=(A['second'] if field=='s2' else A['first_grade'])
    expected=result['time'] if field=='t' else result['correctness']['main']
    for l,e in zip(limits,[*(x['ci95'] for x in expected['per_cell'].values()),expected['ci95']]):
        assert all(math.isclose(x,y,abs_tol=1e-12) for x,y in zip(l,e))
    print('CI',field,[(round(l,4),round(u,4)) for l,u in limits])
for c in ('eig','sched'):
    gg=[g for g in groups if g.c==c]; print(c,'all',tally([x for x in pos if x.c==c]),Counter((x.st,x.s) for x in pos if x.c==c),'wait',Counter((g.held,g.unstarted) for g in gg)); print('replies',[(g.b,g.replies) for g in gg if g.replies!=1])
    ds=[x for x in peers if x.c==c and x.arm=='d']; ws=[x for x in peers if x.c==c and x.arm=='w']
    for label,arm in [('d',ds),('w',ws)]:
        times=[x.t for x in arm]; delays=[x.after[0] for x in arm if x.after]
        print(c,label,'n first second',tally(arm),'flip',Counter((x.s,x.s2) for x in arm if x.s!=x.s2),'raw',mean(times),median(times),'ages',min(x.age for x in arm),max(x.age for x in arm),'request delay',min(delays),median(delays),max(delays),sum(v<=60 for v in delays))
        print('end dist',[(st,tally(v),round(mean(x.t for x in v),2),round(sum(x.t for x in v)/len(arm),2),round(min(x.t for x in v),1)) for st in ('done','safety_ceiling','other') if (v:=[x for x in arm if x.st==st])], 'met,chain',sum(x.met for x in arm),sum(x.chain for x in arm),'no note',tally([x for x in arm if not x.after]))
        print('by horizons elapsed, done/correct, RMST',[(h,sum(x.t<=h and x.st=='done' and x.s for x in arm),round(mean(min(x.t,h) for x in arm),1),sum(x.st=='safety_ceiling' and x.t<h for x in arm)) for h in (60,90,120,180,300)])
        print('time at limit', [(round(min(tt),1),round(max(tt),1))] if (tt:=[x.end-x.start for x in arm if x.st=='safety_ceiling']) else [],'native-correct mean',mean(x.t for x in arm if x.s),'src false',tally([x for x in arm if not x.source_score]))
    print('forecast delay opportunities',[(h,sum(any(v>=h for v in x.after) for x in ws),sum(x.s==0 and any(v>=h for v in x.after) for x in ws),sum(any(v>=h for v in x.after) and x.after[0]>=h for x in ws), sum(any(v>=h for v in x.after) and x.after[0]<h for x in ws)) for h in (60,120,180,300)])
    print('between mixed group sd', stdev(g.correct for g in gg),stdev(math.log(g.dt) for g in gg))
    print('wrong source flips',[(x.b,x.s2) for x in pos if x.i==x.src and x.c==c and not x.s])
print('split good/equal/bad',Counter((sum(x.s for x in g.rows if x.arm=='d')*sum(x.arm=='w' for x in g.rows)>sum(x.s for x in g.rows if x.arm=='w')*sum(x.arm=='d' for x in g.rows))-(sum(x.s for x in g.rows if x.arm=='d')*sum(x.arm=='w' for x in g.rows)<sum(x.s for x in g.rows if x.arm=='w')*sum(x.arm=='d' for x in g.rows)) for g in groups))

def group_values(g):
    sides=[[p for p in g.rows if p.arm==a] for a in ('d','w')]
    return f'{g.correct} · {round(g.dt)} · {round(g.rt)} · {round(g.wait)} · '+ ' · '.join(f'{sum(p.s for p in v)}/{len(v)}' for v in sides)
table=[]
for n in range(20):
    table.append(f'| {n+1} | {group_values(groups[n])} | {group_values(groups[20+n])} |')
Path('tmp/group_rows.md').write_text('\n'.join(table)+'\n')

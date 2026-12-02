import json, math, random
from pathlib import Path
from collections import Counter
from fractions import Fraction as F
from itertools import combinations, product
from statistics import mean, quantiles
from math import comb
G=json.loads(Path('clusters.json').read_text())
cells=list(G); pp=[[x for g in groups for x in g] for groups in G.values()]
arms=[[sum(x['z'] for x in ps),sum(1-x['z'] for x in ps)] for ps in pp]
def conv(a,b):
    rv=Counter()
    for k,v in a.items():
        for l,w in b.items(): rv[k+l]+=v*w
    return rv
def exact(field, fixed):
    local=[]; observed=[]
    for ps,gs,(d,w) in zip(pp,G.values(),arms):
        dist=Counter({0:1})
        for g in gs:
            n=len(g); yes=sum(p[field] for p in g)
            ks=[sum(p['z'] for p in g)] if fixed else sorted({n//2,(n+1)//2})
            unit=Counter()
            for k in ks:
                for j in range(max(0,k+yes-n),min(k,yes)+1):
                    unit[j]+=comb(yes,j)*comb(n-yes,k-j)
            dist=conv(dist,unit)
        obs=sum(p[field]*p['z'] for p in ps); observed.append(obs)
        local.append(dist)
    # Given all outcomes and (for conditional) both arm sizes, both statistics
    # are affine in the number delivered and correct in each cell.
    weights=[F(1,d)+F(1,w) if fixed else F(4,d+w) for d,w in arms]
    integer=math.lcm(*(i.denominator for i in weights))
    slope=[int(i*integer) for i in weights]
    dists=[{k*a:v for k,v in dist.items()} for a,dist in zip(slope,local)]
    def tail(dist,k): return F(sum(v for j,v in dist.items() if j>=k),sum(dist.values()))
    all_dist=conv(conv(*dists[:2]),dists[2])
    vals=[tail(d,k) for d,k in zip(local,observed)]+[tail(all_dist,sum(a*k for a,k in zip(slope,observed)))]
    print('EXACT',field,'fixed',fixed, [str(v) for v in vals],[float(v) for v in vals])
for f in ['s','s2']:
    for cond in [False,True]: exact(f,cond)
def points(field):
    return [[sum(p[field] for p in ps if p['z']==z) for z in (1,0)] for ps in pp]
def ratio_or_diff(x,y,d,w,time):
    return (x/d)/(y/w) if time else x/d-y/w
for field in ['s','s2','t']:
    tm=field=='t'; ag=[]
    rng=random.Random(2026112703 if tm else 2026112701)
    for gs in G.values():
        ag.append([[sum(p['z']==z for p in g) if f=='n' else sum(p[field] for p in g if p['z']==z) for z,f in [(1,'n'),(0,'n'),(1,'v'),(0,'v')]] for g in gs])
    samples=[[] for _ in range(4)]
    for repeat in range(10000):
        xs=[]
        for gs in ag:
            take=rng.choices(gs,k=len(gs))
            d,w,x,y=map(sum,zip(*take))
            assert d and w
            xs.append(ratio_or_diff(x,y,d,w,tm))
        xs.append(math.prod(xs)**(1/3) if tm else sum(xs)/3)
        for a,x in zip(samples,xs): a.append(x)
    print('CIs',field,[(quantiles(a,n=40,method='inclusive')[i]) for a in samples for i in (0,-1)])
def sim_time_original():
    rr=random.Random(2026112702); tables=[]
    for gs in G.values():
        tables.append([[sum(g[i]['t'] for i in ix) for k in sorted({len(g)//2,(len(g)+1)//2}) for ix in combinations(range(len(g)),k)] for g in gs if g])
    pts=points('t'); weights=[1/sum(row) for row in pts]; obs=[r[0]*w for r,w in zip(pts,weights)]
    hits=[0]*4
    for _ in range(200000):
        vals=[sum(rr.choice(tab) for tab in t)*w for t,w in zip(tables,weights)]
        for i in range(3): hits[i]+=vals[i]<=obs[i]+1e-13
        hits[3]+=sum(vals)<=sum(obs)+1e-13
    return hits
def sim_fixed(field):
    # Shuffle outcome vectors within roster. Reuse score randomizations for
    # the two grading passes. For times use the frozen time seed.
    tm=field=='t'
    rng=random.Random(2026112722 if tm else 2026112721)
    fields=['t'] if tm else ['s','s2']
    base=[[(sum(p['z'] for p in g),[tuple(p[f] for f in fields) for p in g]) for g in gs if g] for gs in G.values()]
    totals=[[sum(a) for a in points(f)] for f in fields]
    def stat(j,i,x):
        r=ratio_or_diff(x,totals[j][i]-x,*arms[i],tm)
        return -math.log(r) if tm else r
    obs=[[stat(j,i,row[0]) for i,row in enumerate(points(f))] for j,f in enumerate(fields)]
    hits=[[0]*4 for f in fields]
    for _ in range(200000):
        sums=[[0]*3 for f in fields]
        for i,gs in enumerate(base):
            for k,items in gs:
                rng.shuffle(items)
                for vals in items[:k]:
                    sums[0][i]+=vals[0]
                    if not tm: sums[1][i]+=vals[1]
        for j in range(len(fields)):
            vals=[stat(j,i,x) for i,x in enumerate(sums[j])]
            for i in range(3): hits[j][i]+= vals[i]>=obs[j][i]-1e-12
            hits[j][3]+=sum(vals)>=sum(obs[j])-3e-12
    return hits
for label,result in [('locked t',[sim_time_original()]),('fixed scores',sim_fixed('s')),('fixed t',sim_fixed('t'))]:
    for h in result: print(label,h,[(k+1)/200001 for k in h])

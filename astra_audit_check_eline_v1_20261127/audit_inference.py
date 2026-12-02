"""Synthetic outcomes only. Independent enumeration and counterexamples to the wording."""
import sys
from collections import Counter
from fractions import Fraction as F
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, '/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
from rsi_eline_v1_20261127 import judgment as j, plan


def peer(z, y, t):
    return dict(arm=('withhold', 'deliver')[z], score=y, remaining_seconds=t)


def choices(n):
    return [x for x in product((0, 1), repeat=n) if abs(2*sum(x)-n) <= 1]


def oracle(groups, fields):
    def calc(bits):
        stats = []
        for field in fields:
            local = []
            for c in sorted({c for c,g in groups}):
                cell = [(v[field], z) for (key,g), side in zip(groups, bits) if c == key
                        for v,z in zip(g,side) if v[field] is not None]
                denominator = len(cell) if field == 'score' else sum(v for v,z in cell)
                local.append(F(2*sum(v*(2*z-1) for v,z in cell), denominator))
            stats.append(sum(local)/len(local))
        return stats
    obs = calc([[int(p['arm']=='deliver') for p in g] for _,g in groups])
    worlds = list(product(*[choices(len(g)) for _,g in groups]))
    sims = [calc(bits) for bits in worlds]
    return F(sum(s[0]>=obs[0] for s in sims),len(worlds)), F(sum(s[1]<=obs[1] for s in sims),len(worlds)),len(worlds)


a = [peer(0,1,9),peer(1,1,6),peer(1,None,None)]
b = [peer(0,0,12)]
c = [peer(1,1,1),peer(0,0,7),peer(0,None,8),peer(1,0,3)]
cells = {'a':[a,b], 'b':[c]}
one,two = j.first_step(cells),j.time_step(cells)
p1,p2,worlds = oracle([('a',a),('a',b),('b',c)],['score','remaining_seconds'])
assert F(one['exact_p'])==p1 and abs(two['p']-p2)<.004
print('independent worlds, exact1, exact2, Monte Carlo2',worlds,p1,p2,two['p'])
for n in range(1,5):
    universe = choices(n)
    counts = Counter()
    for i in range(12000):
        gid=f'b{i:05}-sp'
        ids=[f'{gid}-a{k}' for k in range(1,n+1)]
        delivered=plan.draw(plan.DRIVE_ORDER[0], gid, ids)['deliver']
        counts[tuple(int(r in delivered) for r in ids)] += 1
    assert counts.keys() == set(universe)
    print('allocation size, categories, min/max over 12000 synthetic labels',n,len(counts),min(counts.values()),max(counts.values()))


def synthetic(odd, outcome):
    cells = {}
    for cell, blocks in zip(plan.DRIVE_ORDER,odd,strict=True):
        groups=[]
        for b in range(1,15):
            gid=f'b{b:02}-sp'
            ids=[f'{gid}-a{k}' for k in range(2,4+(b in blocks))]
            sent=plan.draw(cell,gid,ids)['deliver']
            groups.append([peer(int(r in sent),outcome(cell,b,r in sent),60) for r in ids])
        cells[cell]=groups
    return cells


# In each cell three 3-person groups and eleven pairs. Use the actual frozen seeds.
cells=synthetic([{2,8,10},{3,4,5},{1,2,5}], lambda cell,b,d: int(not(cell==plan.DRIVE_ORDER[0] and b==1 and d)))
res=j.readings(j.first_step(cells),j.time_step(cells))
f=res['first']
print('score counterexample',f['counts'],f['deliver_mean'],f['withhold_mean'],f['effect'],f['ci95'],f['exact_p'],res['reading'])
assert res['reading']=='first_only' and f['effect']<0 and f['ci95'][1]==0
cells=synthetic([{1,3,4},{1,2,6},{3,4,6}],lambda c,b,d:int(d))
res=j.readings(j.first_step(cells),j.time_step(cells))
t=res['second']
print('time counterexample',t['effect'],t['ci95'],t['p'],res['reading'])
assert res['reading']=='both' and t['effect']==1

# Four discordant pairs in 42 paired groups, all four favor withholding.
harm={c:[[peer(1,0,60),peer(0,int(i<4 and c==plan.DRIVE_ORDER[0]),60)] for i in range(14)]
      for c in plan.DRIVE_ORDER}
f=j.first_step(harm)
print('harm, CI, exact lower tail',j.readings(f,dict(p=None))['reading'],f['ci95'],F(1,16))

pair=lambda: [peer(1,1,2),peer(0,0,8)]
for a,b in [(12,12),(12,11),(19,5),(18,6)]:
    cells={'a':[pair() for _ in range(a)], 'b':[pair() for _ in range(b)],'c':[[]]}
    f=j.first_step(cells)
    print('gate',a,b,f['enough'],f['qualifying_cells'],f['per_cell']['c']['effect'])
    assert f['enough']==(a+b>=24 and min(a,b)>=6)
cells={'a':[[peer(1,1,10),peer(0,0,20)],[peer(1,0,20),peer(0,0,10)]]}
print('two-cluster CI',j.effects(cells,'score')[0]['ci95'],j.effects(cells,'remaining_seconds')[0]['ci95'])
assert j.effects(cells,'score')[0]['ci95']==[0,1] and j.effects(cells,'remaining_seconds')[0]['ci95']==[.5,2]

# Real analysis entry point on local synthetic files, never point a score reader at runtime.
from unittest.mock import patch
from rsi_eline_v1_20261127 import analyze as module
from rsi_eline_v1_20261127.test_analysis import synthetic_cell, make_ledgers, fixture_lock_open
with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    root=Path(tmp)
    with patch.object(Path,'open',fixture_lock_open(root)):
        ledgers=make_ledgers(root)
        folder,_=synthetic_cell(root,plan.DRIVE_ORDER[0],ledgers)
        (root/plan.run_id(plan.DRIVE_ORDER[0])).mkdir()
        calls=[]
        def fake(path,r):
            assert path==root
            calls.append(r['id'])
            return 0
        for name in ['out1','out2']:
            result=module.analyze(root/name,[folder],data=root,ledgers=ledgers,locks=root,score=fake,score2=fake)
            print('synthetic gate',name,result['coverage'],len(calls))

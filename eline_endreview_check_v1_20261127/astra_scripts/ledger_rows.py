from pathlib import Path
import json, random, hashlib, re
from collections import Counter, defaultdict
from statistics import mean,median
from datetime import datetime
R=Path('/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
W=Path('/Volumes/Apple/ResearchRuntime/eline-v1')
O=R/'rsi_eline_result_v1_20261127'
def read(p):
    return json.loads(p.read_bytes())
def lines(p):
    return [json.loads(x) for x in p.read_bytes().splitlines()] if p.exists() else []
def grade(pos, sub):
    path=pos/sub/'SCORE.json'
    if not path.exists(): return None
    v=read(path)['rewards']['reward']
    assert v in (0,1)
    return int(v)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def tally(rows,k): return dict(Counter(i[k] for i in rows))
def pair(rows): return (sum(i['s']==1 for i in rows),len(rows))
def main():
    analysis=read(O/'ANALYSIS.json')
    assert sha(O/'ANALYSIS.json')==read(O/'CONDITIONAL_CHECK.json')['analysis_sha256']
    groupdata={}; participants=[]; allrows=[]; faults={}; mismatch=[]
    for code in ('sched','eig','chess'):
        cell='e1-low-'+code
        pr=O/cell/'PUBLIC_REVIEW.json'; pub=read(pr)
        lock=R/'rsi_eline_v1_20261127'/('LOCK.'+cell+'.json')
        assert analysis['public']['cells'][cell]['review_sha256']==sha(pr)
        assert not pub['scores_read']
        seed=read(lock)['cell']['seed']
        refs={r['id']:r for r in pub['rows']}
        groups={g['group']:g for g in pub['groups']}
        cellgroups=[]; groupdata[code]=cellgroups
        for leg in ([1,2] if code=='chess' else [1]):
            root=W/f'rsi-eline1-{cell}-{leg}'; tran=root/'transport'
            assert read(root/'WORK_START.json')['lock_sha256']==sha(lock)
            refus=defaultdict(list)
            for e in lines(tran/'STOP_REFUSALS.jsonl'):
                if e['kind']=='stop_refused': refus[e['position']].append(e['epoch'])
            c=Counter()
            for f in ['LUNA_RESENDS','HAIKU_ERROR_RESENDS','CAP_TRUNCATIONS','LUNA_WITHOUT_TOOL_CALL','PRESSURE_STALE_WAITS','LUNA_INCOMPLETE_RESENDS','LUNA_UNSENT_RETRIES']:
                for e in lines(tran/(f+'.jsonl')):
                    c[(f,e.get('kind'))]+=1
                    if f in ('LUNA_RESENDS','LUNA_WITHOUT_TOOL_CALL') or e.get('kind')=='cap_truncation_exhausted':
                        print('event',code,leg,e.get('position'),e.get('lane'),e.get('kind'),e.get('resent'))
            faults[root.name]=dict(c)
            for gp in sorted((root/'groups').glob('b??-sp')):
                gid=gp.name; g=groups[gid]; assert g['process']==root.name
                complete=(gp/'GROUP.json').is_file()
                assert complete==g['clean']==g['finished']
                gg=read(gp/'GROUP.json') if complete else {}
                board=lines(gp/'BOARD.jsonl')
                note=[x for x in board if x['kind']=='note_ready']
                ready=note[0]['ready_epoch'] if note else None
                assert ready==g['note_ready_epoch'] and bool(note)==g['has_note']
                sp=read(gp/'SPLIT.json') if (gp/'SPLIT.json').exists() else None
                assert sp==g['split']
                labels={}; mates=[]; allgroup=[]
                if sp:
                    roster=sorted(k for k,t in gg['starts'].items() if t<=ready and gg['actor_ends'][k]['epoch']>=ready and k!=gg['source']['position'])
                    assert roster==sp['in_flight'], (gid,roster,sp['in_flight'])
                    shuffled=list(roster); rng=random.Random(f'{seed}/split/{gid}'); rng.shuffle(shuffled); coin=rng.random()<.5
                    k=(len(roster)+int(coin))//2
                    assert shuffled==sp['order'] and sorted(shuffled[:k])==sp['deliver'] and coin==sp['coin']
                    labels={i:int(i in shuffled[:k]) for i in roster}
                for n in range(1,9):
                    rid=f'{gid}-a{n}'; pos=root/'positions'/rid
                    if not (pos/'START.json').exists():
                        assert rid not in refs; continue
                    pubpos=refs[rid]
                    start=read(pos/'START.json')['epoch']
                    public=read(pos/'PUBLIC_LOCK.json') if (pos/'PUBLIC_LOCK.json').exists() else {}
                    end=public.get('ended_epoch')
                    s,s2=(grade(pos,sub) for sub in ('grading','grading2'))
                    assert (s is not None)==pubpos['graded']
                    inj=[e for e in lines(pos/'DELIVERY.jsonl') if e['first_injection']]
                    got=(pos/'DELIVERED.json').exists()
                    assert got==bool(inj)==pubpos['received']
                    if got:
                        rec=read(pos/'DELIVERED.json')
                        assert rec['epoch']==inj[0]['epoch'] and rec['note_sha256']==note[0]['sha256']
                    st=public.get('outcome',{}).get('actor_status')
                    assert st==pubpos['actor_status']
                    extra=read(pos/'INTERRUPTED_KNOWN.json')['kind'] if (pos/'INTERRUPTED_KNOWN.json').exists() else None
                    row=dict(cell=code,group=gid,id=rid,s=s,s2=s2,z=labels.get(rid),got=got,st=st,extra=extra,
                        start=start,end=end,ready=ready,t=end-ready if (ready and end) else None, refus=len(refus[rid]),
                        pre=sum(t<ready for t in refus[rid]) if ready else None,post=sum(t>=ready for t in refus[rid]) if ready else None)
                    assert len(refus[rid])==pubpos['stop_refusals']
                    allrows.append(row); allgroup.append(row)
                    if rid in labels:
                        assert row['t']>=0 and start<=ready
                        msgs=[x for x in lines(pos/'DELIVERY.jsonl') if x['epoch']>=ready]
                        assert got==bool(msgs and labels[rid])
                        if got: assert msgs[0]['first_injection']
                        mate=next(x for x in g['peers'] if x['id']==rid)
                        assert (row['t'],got, bool(abs(start-ready)<=2 or abs(end-ready)<=2))==(mate['remaining_seconds'],mate['received'],mate['boundary_within_2s'])
                        ar=next(x for x in analysis['peers'] if x['cell']==cell and x['id']==rid)
                        assert (s,s2,row['t'],row['z'])==(ar['score'],ar['second_score'],ar['remaining_seconds'],int(ar['arm']=='deliver'))
                        mates.append(row); participants.append(row)
                if complete: cellgroups.append(mates)
                gs=next(x for x in analysis['scored_groups'] if x['cell']==cell and x['group']==gid)
                assert gs['successes']==pair(allgroup)[0] and gs['started']==len(allgroup)
                if complete:
                    assert gg['seconds']==g['seconds']
                ss=gg.get('source') or {}; src=next((i['s'] for i in allgroup if i['id']==ss.get('position')),None)
                if ss and src!=1: print('wrong source',code,gid,src)
                if sp:
                    later=[i for i in allgroup if i['start']>ready]
                    assert all(i['got'] for i in later)
                    for i in mates:
                        other=[j for j in mates if j['z']==1 and j['id']!=i['id']]
                        i['overlap']=sum(i['end']>j['start'] for j in later)
                        i['after_treated_exit']=any(j['end']<k['start']<i['end'] for j in other for k in later)
                if g['empty_retries']: print('writer retry',code,gid,g['empty_retries'])
        rows=[x for x in allrows if x['cell']==code]; peers=[i for i in participants if i['cell']==code]
        gg=list(groups.values()); closed=[g for g in gg if g['clean']]; notes=[g for g in closed if g['has_note']]
        print(code,'correct,started',pair(rows),'missing',sum(x['s'] is None for x in rows),'disagree',sum(x['s']!=x['s2'] for x in rows),'stopped correct',pair([i for i in rows if i['st']=='stopped']),'clean,note,n-rosters',len(closed),len(notes),sum(bool(g['peers']) for g in gg),'group seconds,note latency,peers',mean(g['seconds'] for g in closed),mean(g['note_ready_seconds'] for g in notes),mean(len(g['peers']) for g in notes))
        for z in [1,0]:
            arm=[i for i in peers if i['z']==z]; stopped=[i for i in arm if i['st']=='stopped']
            print('arm',z,pair(arm),'repeat',sum(i['s2'] for i in arm),'mean/median',mean(i['t'] for i in arm),median(i['t'] for i in arm),'got',pair([i for i in arm if i['got']]),'endings',{k:pair([i for i in arm if i['st']==k]) for k in tally(arm,'st')},'flips',dict(Counter((i['s'],i['s2']) for i in arm if i['s']!=i['s2'])),'overlap',sum(i['overlap']>0 for i in arm),'after-treated-refill',sum(i['after_treated_exit'] for i in arm))
            print('stops',[(i['pre'],i['post'],i['s']) for i in stopped],'refusals all',sum(i['pre'] for i in arm),sum(i['post'] for i in arm))
    print('FAULTS',faults)
    for z in (1,0):
        arm=[i for i in participants if i['z']==z]; st=[i for i in arm if i['st']=='stopped']
        print('stop-group',z,'ever/pre/post/multiple-ever/multiple-post/max5',*[sum(fn(i) for i in st) for fn in (lambda i:i['refus']>0,lambda i:i['pre']>0,lambda i:i['post']>0,lambda i:i['refus']>=2,lambda i:i['post']>=2,lambda i:i['refus']==5)])
        for pres in (True,False):
            xx=[i for i in arm if bool(i['pre'])==pres]
            print('at least one refusal before ready',z,pres,pair(xx),sum(i['st']=='stopped' for i in xx))
    print('group signs',Counter((a>b)-(a<b) for groups in groupdata.values() for g in groups if {p['z'] for p in g}=={1,0} for a,b in [(mean(p['s'] for p in g if p['z']),mean(p['s'] for p in g if not p['z']))]))
    print('boundaries',[(p['id'],p['cell'],p['s'],p['t']) for p in participants if abs(p['t'])<=2 or abs(p['start']-p['ready'])<=2])
    Path('clusters.json').write_text(json.dumps(groupdata))
if __name__=='__main__':
    main()

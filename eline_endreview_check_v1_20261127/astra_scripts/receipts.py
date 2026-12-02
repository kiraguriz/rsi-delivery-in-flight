from ledger_rows import W,R,O,read,lines
from math import isclose
from collections import Counter,defaultdict
from pathlib import Path
import mmap,re
from statistics import mean
# Skip other values as opaque bytes. Decode only whitelisted structural keys
# and the type/name labels of top-level output and tool entries.
string=re.compile(rb'"(?:[^"\\]++|\\.)*+"')
scalar=re.compile(rb'[^,}\]\s]+')
delims=re.compile(rb'["{}\[\]]')
ws=re.compile(rb'[\s,:]*')
def skip(a,i):
    ch=a[i]
    if ch==34: return string.match(a,i).end()
    if ch not in (91,123):return scalar.match(a,i).end()
    depth=1;i+=1
    while depth:
        m=delims.search(a,i);i=m.end(); ch=a[i-1]
        if ch==34: i=string.match(a,i-1).end()
        else: depth+=1 if ch in (91,123) else -1
    return i
def fields(a,i):
    assert a[i]==123
    i=ws.match(a,i+1).end()
    while a[i]!=125:
        j=string.match(a,i).end(); key=a[i+1:j-1]; i=ws.match(a,j).end(); yield key,i
        i=ws.match(a,skip(a,i)).end()
def types(a,i):
    if a[i]!=91: return []
    i=ws.match(a,i+1).end(); arr=[]
    while a[i]!=93:
        if a[i]==123:
            meta={k:a[ix+1:string.match(a,ix).end()-1] for k,ix in fields(a,i) if k in (b'type',b'name') and a[ix]==34}
            arr.append((meta.get(b'type'),meta.get(b'name')))
        i=ws.match(a,skip(a,i)).end()
    return arr
G=read(Path('clusters.json')); ledger=read(O/'ANALYSIS.json')['public']['ledger']['by_process_provider']
costs={}; per=defaultdict(int); responses=Counter(); unoffered=[]
for code in G:
    for leg in ([1,2] if code=='chess' else [1]):
        root=W/f'rsi-eline1-e1-low-{code}-{leg}'
        clean=read(root/'CLEANUP.json')
        clock=clean['elapsed_seconds']/3600
        stats={}; nf=0
        for provider in ('haiku','luna'):
            count=Counter()
            for d in (root/'transport'/provider/'requests').iterdir():
                r=read(d/'CLIENT_RECEIPT.json')
                count['requests']+=1; lane=r.get('lane','')
                if r['operation'].endswith('count_tokens'):
                    count['counts']+=1; continue
                c=r.get('cost')
                if c is None:
                    assert provider=='luna' and r['request_id'] in [e['request_id'] for e in lines(root/'transport'/'LUNA_RESENDS.jsonl') if e['resent']]
                    usd=r['reservation_usd']; tok=r['input_bound']; upper=tok+128000; booked=r['reservation_tokens']; nf+=1
                elif provider=='luna':
                    usd=c['amount']; tok=sum(c['tokens'][k] for k in ('input','output','cached_input','cache_write')); upper=booked=tok
                else:
                    usd=c['estimated_usd']; tok=c['total_tokens']; upper=booked=tok
                for key,val in [('usd',usd),('tokens',tok),('tokens_upper',upper),('booked_tokens',booked)]: count[key]+=val
                per[code,lane.split('-r')[0]]+=tok
                if provider=='luna' and (d/'RECEIPT.json').is_file():
                    with (d/'RECEIPT.json').open('rb') as file,mmap.mmap(file.fileno(),0,access=mmap.ACCESS_READ) as a:
                        fx={k:types(a,i) for k,i in fields(a,ws.match(a).end()) if k in (b'output',b'tools')}
                    out=fx[b'output']; tools=fx[b'tools']
                    responses[code,leg,'replies']+=1
                    if any(v[0]==b'image_generation' for v in tools): responses[code,leg,'tool']+=1
                    if any(v[0] not in (b'function_call',b'message',b'reasoning',b'compaction') for v in out):
                        unoffered.append((code,leg,lane,r['http_status'],r['response_status'],[v for v in out if v[0]!=b'reasoning']))
            for k in ['requests','tokens','booked_tokens','tokens_upper','usd']:
                assert isclose(count[k],ledger[root.name][provider][k]),(provider,k,count,ledger[root.name][provider])
            assert count['requests']==clean['ledgers'][provider]['own_calls']
            stats[provider]=count
        costs[root.name]=stats
        print(code,leg,clock,stats,nf,flush=True)
    for z in (1,0):
        people=[p for g in G[code] for p in g if p['z']==z]
        print('tokens',code,z,mean(per[code,p['id']] for p in people),flush=True)
tot=Counter()
for by in costs.values():
    for provider,stats in by.items():
        tot.update(stats);tot[provider]+=stats['usd']
print('total',tot)
print('types only',responses,unoffered)

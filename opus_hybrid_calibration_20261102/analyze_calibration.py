"""Analysis of fixed cells and original-clock segments; no environment/model actions."""
import json
from datetime import datetime
from pathlib import Path
import sys
from . import protocol as p
from .financial_audit import audit as financial
from rsiagent_return_v3.records import sha


def read(path):return json.loads(Path(path).read_text())


def analyze():
    segments=[p.ROOT]+sorted((p.ROOT/'segments').glob('*'))
    latest=next((s for s in reversed(segments) if (s/'MODEL_FREEZE.json').exists()),segments[-1])
    authorization=read(p.HERE/'AUTHORIZATION.json')
    clock_evidence=[]
    for segment in segments:
        for name in ('CONTROLLER_START.json','START.json','CONTINUATION.json'):
            path=segment/name
            if not path.exists():continue
            record=read(path)
            assert record['original_clock']==authorization['work_start_epoch'],str(path)
            if 'original_deadline' in record:
                assert record['original_deadline']==authorization['deadline_epoch'],str(path)
            clock_evidence.append(dict(path=str(path),sha256=sha(path),original_clock=record['original_clock'],
                original_deadline=record.get('original_deadline')))
    freeze=read(latest/'MODEL_FREEZE.json')
    assert freeze['authorization_sha256']==sha(p.HERE/'AUTHORIZATION.json')
    assert freeze['proposal']['deadline']==authorization['deadline_epoch']
    assert freeze['proposal']['limits']==authorization['limits']
    terminal=read(p.ROOT/'segments/003-scoring/TERMINAL.json')
    assert terminal['original_clock']==authorization['work_start_epoch']
    assert terminal['original_deadline']==authorization['deadline_epoch']
    cleanup_epoch=datetime.fromisoformat(terminal['utc']).timestamp()
    candidates={c['id']:c for c in p.CANDIDATES};rows=[]
    for row in p.CELLS:
        attempts=[s/'positions'/row['id'] for s in segments if (s/'positions'/row['id']/'START.json').exists()]
        if len(attempts)>1:raise ValueError('Scientific cell identity was reused')
        root=attempts[0] if attempts else None
        result=read(root/'RESULT.json') if root and (root/'RESULT.json').exists() else None
        rows.append(dict(**row,label=candidates[row['candidate']]['label'],started=bool(root),root=str(root) if root else None,
            verdict=(result or {}).get('outcome',{}).get('verdict') if (result or {}).get('outcome') else None,
            error=(result or {}).get('error'),seconds=(result or {}).get('elapsed_seconds'),
            result_sha256=sha(root/'RESULT.json') if result else None,
            workload_probes=len(list((root/'WORKLOAD_PROBES').glob('*/RESPONSE.raw'))) if root else 0,
            archives={label:(root/'candidate'/(label+'.tar.gz')).exists() for label in ('BEFORE','AFTER')} if root else {}))
    parity={}
    for candidate in candidates:
        a=latest/'positions'/(candidate+'-haiku')/'transport/haiku/PUBLIC_PROMPTS.jsonl'
        b=latest/'positions'/(candidate+'-luna')/'transport/luna/PUBLIC_PROMPTS.jsonl'
        if a.exists() and b.exists():
            x=read_line(a);y=read_line(b)
            parity[candidate]=dict(system=x['system']==y['system'],user=x['user']==y['user'],haiku_sha256=sha(a),luna_sha256=sha(b))
    return dict(authorization=authorization,latest_segment=str(latest),rows=rows,first_prompt_parity=parity,
        segments=[dict(root=str(s),start=read(s/'CONTROLLER_START.json') if (s/'CONTROLLER_START.json').exists() else
                read(s/'START.json') if (s/'START.json').exists() else None,
            failure=read(s/'FAILURE.json') if (s/'FAILURE.json').exists() else None,
            cleanup=read(s/'CLEANUP.json') if (s/'CLEANUP.json').exists() else None,
            terminal=read(s/'TERMINAL.json') if (s/'TERMINAL.json').exists() else None) for s in segments],
        gate=read(latest/'GATE.json') if (latest/'GATE.json').exists() else None,
        live_public_review=read(latest/'LIVE_PUBLIC_REVIEW.json') if (latest/'LIVE_PUBLIC_REVIEW.json').exists() else None,
        finance=financial(p.RUN_ID),original_deadline_unchanged=True,clock_evidence=clock_evidence,
        original_clock_to_cleanup_seconds=cleanup_epoch-authorization['work_start_epoch'],
        supplementary_scores={row['id']:read(p.ROOT/'segments/003-scoring/positions'/row['id']/'RESULT.json')
            for row in p.LIVE[1:] if (p.ROOT/'segments/003-scoring/positions'/row['id']/'RESULT.json').exists()},
        live=[dict(position=row,started=(latest/'positions'/row['id']/'START.json').exists(),
                   public_lock=read(latest/'positions'/row['id']/'PUBLIC_LOCK.json'),
                   result=read(latest/'positions'/row['id']/'RESULT.json') if (latest/'positions'/row['id']/'RESULT.json').exists() else None)
              for row in p.LIVE])


def read_line(path):return json.loads(Path(path).read_text().splitlines()[0])


if __name__=='__main__':
    result=analyze()
    with Path(sys.argv[1]).open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(dict(rows=result['rows'],gate=result['gate'],finance={k:v for k,v in result['finance'].items() if k!='providers'}),ensure_ascii=False))

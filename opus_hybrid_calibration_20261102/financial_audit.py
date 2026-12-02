"""Read-only independent receipt/ledger arithmetic; never emits provider bodies."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

PATHS={'luna':Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3'),
       'haiku':Path('/Volumes/Apple/ResearchRuntime/claude-platform-v1/usage.sqlite3')}


def audit(run,paired=False):
    providers={}
    for provider,path in PATHS.items():
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row
            rows=[dict(r) for r in db.execute('SELECT * FROM calls WHERE run_id=? ORDER BY created',
                  (run+'-'+provider if paired else run,))]
        public=[]
        for r in rows:
            rec=json.loads(r['receipt']) if r['receipt'] else {};cost=rec.get('cost') or {}
            amount=cost.get('amount',cost.get('estimated_usd'))
            tokens=(cost.get('total_tokens') if provider=='haiku' else (rec.get('usage') or {}).get('total_tokens'))
            if r['state']=='known' and r['operation']!='/messages/count_tokens':
                assert amount is not None and abs(amount-r['estimated_usd'])<1e-9,(provider,r['id'],'cost')
                assert tokens==r['actual_tokens'],(provider,r['id'],'tokens')
            public.append({k:r[k] for k in ('id','operation','state','created','actual_tokens','estimated_usd','reserved_tokens','reserved_usd')}
                |dict(receipt_sha256=hashlib.sha256((r['receipt'] or '').encode()).hexdigest(),usage_reconciled=r['state']=='known',
                      phase=rec.get('phase'),position=rec.get('position'),framework_role=rec.get('framework_role')))
            public[-1]['configured_model']=rec.get('model')
            public[-1]['response_model']=rec.get('response_model') or rec.get('terminal_model')
        providers[provider]=dict(http=len(rows),states=dict(Counter(r['state'] for r in rows)),
            operations=dict(Counter(r['operation'] for r in rows)),
            response_models=dict(Counter(r['response_model'] for r in public if r['response_model'])),
            known_tokens=sum(r['actual_tokens'] or 0 for r in rows),
            estimated_usd=sum(r['estimated_usd'] or 0 for r in rows),
            tokens_plus_risk=sum(r['actual_tokens'] if r['actual_tokens'] is not None else r['reserved_tokens'] for r in rows),
            usd_plus_risk=sum(r['estimated_usd'] if r['estimated_usd'] is not None else r['reserved_usd'] for r in rows),rows=public)
    return dict(run_id=run,providers=providers,all_known_receipts_reconciled=True,
        http=sum(x['http'] for x in providers.values()),known_tokens=sum(x['known_tokens'] for x in providers.values()),
        estimated_usd=sum(x['estimated_usd'] for x in providers.values()),
        tokens_plus_risk=sum(x['tokens_plus_risk'] for x in providers.values()),
        usd_plus_risk=sum(x['usd_plus_risk'] for x in providers.values()),
        cash_status='Model price estimate; CPA cash settlement unknown; zero-valued count entries are ledger values, not proof of free cash service')


if __name__=='__main__':
    result=audit(sys.argv[1],paired='--paired' in sys.argv)
    with Path(sys.argv[2]).open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k!='providers'},ensure_ascii=False))

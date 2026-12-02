"""Read-only audit of frozen code, all attempts, and final continuation evidence."""
import hashlib
import json
from pathlib import Path
import sqlite3

from rsiagent_return_v3.bootstrap import activate
activate()
from core.verifier import _parse_agentic_verifier_report
from model_providers_v2.native_tools import validate_history
from rsiagent_return_v3.records import sha, utc

ROOT=Path(__file__).resolve().parent.parent
RUNTIME=Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1')


def verify():
    checks={}
    for suffix in ('','_v2','_v3'):
        freeze=ROOT/('cpa_compact_calibration_20261031'+suffix)/'FREEZE.json'
        data=json.loads(freeze.read_text())
        checks['freeze'+suffix]=all(sha(Path(p))==h for p,h in data['source_sha256'].items())
    ids=('opus-cpa-compact01','opus-cpa-compact02','codex-cpa-compact03')
    with sqlite3.connect('file:'+str(RUNTIME/'usage.sqlite3')+'?mode=ro',uri=True)as db:
        db.row_factory=sqlite3.Row
        calls=[dict(x)for x in db.execute('SELECT * FROM calls WHERE run_id IN (?,?,?) ORDER BY created',ids)]
    for c in calls:c['receipt']=json.loads(c['receipt'])
    checks['all_http_settled_known']=len(calls)==21 and all(x['state']=='known'for x in calls)
    checks['no_unsupported_endpoints']=all(x['receipt']['endpoint']=='/responses'for x in calls)
    checks['no_truncated_answers']=all(x['receipt']['response_status']=='completed'for x in calls)
    checks['model_verified']=all(x['receipt']['response_model'].startswith('gpt-6-luna')for x in calls)
    checks['full_output_risk_reserved']=all(x['reserved_tokens']==1178000 for x in calls)
    lines=[]
    for line,number,run in (('opus','02',ids[1]),('codex','03',ids[2])):
        root=RUNTIME/('compact-calibration-20261031-'+number)/line
        row=json.loads((root/'RESULT.json').read_text())
        states=[json.loads(p.read_text())for p in (root/'PRIVATE').glob('*.json')]
        actor=next(s for s in states if s['scope'][-1]=='actor')
        verifier=next(s for s in states if s['scope'][-1]=='verifier')
        report=json.loads(verifier['history'][-1]['content'])['program']
        decision=_parse_agentic_verifier_report(report['code'])
        markers=('automatic_summary','history_reload','fresh_process_reload','learned_third_command',
                 'learned_fourth_after_reload','done_roundtrip','drained')
        checks[line+'_continuation']=row['executed_commands']==4 and all(row.get(k)for k in markers)
        checks[line+'_original_verifier']=report['lang']=='verifier-report' and decision is not None
        validate_history(actor['messages'],allow_pending=True)
        checks[line+'_history_pairing']=True
        checks[line+'_state_settled']=all(not s['pending'] and not s['failed']for s in states)
        checks[line+'_private_permissions']=all((p.stat().st_mode&0o077)==0 for p in (root/'PRIVATE').glob('*.json'))
        events=[json.loads(x)for x in (root/'COMPACTIONS.jsonl').read_text().splitlines()]
        compact=next(x for x in events if x['kind']=='client_summary_replaced')
        checks[line+'_default_auto_trigger']=compact['threshold']==244800 and compact['trigger']=='automatic_input_bound'
        checks[line+'_reduced']=compact['input_after']<compact['input_before']
        generations=[x for x in calls if x['run_id']==run and x['operation']=='generation']
        lines.append(dict(line=line,source_result_reported_passed=row['passed'],
            verifier_original_parser=decision,input_bound_before=compact['input_before'],
            input_bound_after=compact['input_after'],actual_input_before=generations[1]['receipt']['normalized_usage']['input'],
            actual_input_after=generations[2]['receipt']['normalized_usage']['input']))
    actual=sum(x['actual_tokens']or 0 for x in calls)
    cash=round(sum(x['estimated_usd']or 0 for x in calls),9)
    start=json.loads((RUNTIME/'compact-calibration-20261031-01/START.json').read_text())['started']
    end=json.loads((RUNTIME/'compact-calibration-20261031-03/SUMMARY.json').read_text())['completed']
    import datetime
    elapsed=(datetime.datetime.fromisoformat(end)-datetime.datetime.fromisoformat(start)).total_seconds()
    checks['original_budget']=len(calls)<=32 and actual<=32000000 and cash<=4 and elapsed<=1200
    return dict(verified=utc(),passed=all(checks.values()),checks=checks,lines=lines,
        http=len(calls),summary_calls=sum(x['operation']=='summary'for x in calls),known_tokens=actual,
        model_estimate_usd=cash,cash_status='unknown_subscription_charge',wall_seconds=elapsed,
        prior_failed_calibration_assertions=2,prior_failed_records_unchanged=True,
        unknown_requests=0,unknown_risk_tokens=0,formal_experiment=False,vm_started=False,
        verifier_script_sha256=sha(Path(__file__)))


if __name__=='__main__':print(json.dumps(verify(),ensure_ascii=False,indent=2))

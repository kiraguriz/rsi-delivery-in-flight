"""Exact-once accounting correction for two already-known terminal responses.

Building/validating is offline. Applying is an explicit root operation after
independent review; it never sends HTTP, executes output, grades or replays.
"""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
from model_providers_v2.usage import normalize,problems,cash
from rsiagent_return_v3.records import sha,claim,utc
from .budget import LIMITS,BudgetStop
from .model import profile
from .protocol import BASE,HERE,ROOT,BUDGET_PATH

ORIGIN=1793380057.128442
HALT='Unknown or incomplete generation accounting; reservations retained'
OLD_OUTPUT=BASE/'codex-skill35'
B_ID='5aae9dea60f349fd8b980ff0d4188b04'
C_ID='023a0c872c22446a963276081a3ce001'
B_RESPONSE='resp_0407691510dd5a58006ae4d2a74e1c87d18ce9514e44ee4004'
C_RESPONSE='resp_03d0590f79e851fc006ae4d2c9f54887d19e9c2bd345ee9d7f'
B_TICKET='e5ade0474c284896befca1a7f003615b'
C_TICKET='1255a96f615e45a58fdc9fcc60d0c59d'
CONSUMED=('g01-none-1','g01-none-2','g01-none-3')
AUDIT=HERE/'RECOVERY_AUDIT.json'
APPLIED=HERE/'RECOVERY_APPLIED.json'


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def require(ok,message):
    if not ok:raise BudgetStop(message)


def validate_records(records):
    """Only host metadata and opaque evidence hashes; never output content."""
    for prefix,rid,response_id,status in (('B',B_ID,B_RESPONSE,'failed'),('C',C_ID,C_RESPONSE,'cancelled')):
        request,receipt,outcome=(records[prefix+'_'+name] for name in ('request','receipt','outcome'))
        position='g01-none-'+('2' if prefix=='B' else '3')
        require((request.get('phase'),request.get('position'),request.get('role'),request.get('operation'))==('none',position,'target','response'),'Foreign request identity')
        response=receipt.get('response') or {}
        require(receipt.get('state')=='known' and receipt.get('response_id')==response_id,'Unknown/no-ID receipt cannot be reconciled')
        require((response.get('id'),response.get('model'),response.get('service_tier'),response.get('status'))==(response_id,'gpt-6-luna','default',status),'Foreign original terminal identity')
        require(response.get('usage') is None and outcome.get('state')=='known_no_usage' and outcome.get('response_id')==response_id,'Original billing classification differs')
    b_original=records['B_receipt']['response'];b=records['B_get']
    require(b.get('http_status')==200 and b.get('requested_response_id')==B_RESPONSE and b.get('generation_replayed') is False,'Unreviewed failed-response lookup')
    meta=b.get('metadata') or {}
    require((meta.get('id'),meta.get('model'),meta.get('service_tier'),meta.get('status'))==(B_RESPONSE,'gpt-6-luna','default','failed'),'Foreign failed lookup identity')
    for response in (b_original,meta):
        error=response.get('error') or {}
        require(error.get('type')=='server_error' and error.get('code')=='unknown','Enforcement/foreign error cannot release halt')
        require(not any(word in str(error.get('message','')).casefold() for word in ('violation','policy','safety','enforcement','content_filter')),'Enforcement warning cannot release halt')
        require(response.get('usage') is None,'This audit only holds still-unmetered terminal failure')
    c=records['C_get'];meta=c.get('response') or {}
    require(c.get('http_status')==200 and (meta.get('id'),meta.get('model'),meta.get('service_tier'),meta.get('status'))==(C_RESPONSE,'gpt-6-luna','default','completed'),'Foreign cancellation-race lookup')
    pr=profile();usage=normalize(meta.get('usage'),pr.usage,strict=True,cache_write_in_input=pr.cache_write_in_input)
    require(not problems(usage) and all(usage.get(k) is not None for k in ('input','output','cached_input','cache_write')),'Incomplete fetched usage')
    require(usage['input']+usage['output']==3639,'Unexpected C usage')
    amount=cash(usage,pr.prices)['amount'];require(abs(amount-.00037833)<1e-15,'Frozen C cash basis changed')
    return dict(C=dict(request_id=C_ID,response_id=C_RESPONSE,ticket=C_TICKET,normalized_usage=usage,actual_tokens=3639,actual_cash_usd=amount,output_executable=False),
        B=dict(request_id=B_ID,response_id=B_RESPONSE,ticket=B_TICKET,state='known_terminal_unmetered',usage_accounting_complete=False,
            reservation_tokens=1178000,reservation_cash_usd=.3585,terminal_status='failed',output_executable=False))


def validate_before(state):
    require(state.get('schema')=='skill-stream12-budget/1' and state.get('limits')==LIMITS,'Original limits changed')
    require(state.get('origin')==ORIGIN and state.get('preflight_finished') is True,'Original clock/preflight changed')
    require(state.get('halted')==HALT,'Only the exact original accounting halt may be cleared')
    require(set(state.get('positions',{}))==set(CONSUMED) and all(p.get('finished') is True for p in state['positions'].values()),'Consumed-position set differs')
    require(set(state.get('groups',{}))=={'g01-none'} and state['groups']['g01-none'].get('finished') is True,'Old flow not ended')
    tickets=state.get('tickets',{})
    pending={k for k,t in tickets.items() if t.get('state')=='pending'}
    require(pending=={B_TICKET,C_TICKET},'Unexpected pending attempt; no broad release')
    for ticket,rid in ((B_TICKET,B_ID),(C_TICKET,C_ID)):
        row=tickets[ticket]
        require(row.get('generation') is True and row.get('request')==str(OLD_OUTPUT/'requests'/rid) and row.get('method')=='POST' and row.get('path')=='/responses','Foreign ticket')
        require(row.get('tokens')==1178000 and row.get('cash')==.3585,'Conservative ticket reservation changed')
    for key,row in tickets.items():
        if key not in pending:
            allowed=('settled','not_sent','known_http_error') if row.get('generation') else ('known','not_sent','known_http_error')
            require(row.get('state') in allowed,'Unknown outcome/foreign state prevents recovery')
    require(not state.get('recovery_audits'),'Another recovery was already applied')


def make_audit(state,records,files,*,budget_file_sha256):
    validate_before(state);settlements=validate_records(records)
    core=dict(schema='skill-stream12-recovery-audit/1',original_run_id='codex-skill35',successor_run_id='codex-skill36',
        budget_path=str(BUDGET_PATH),budget_before_file_sha256=budget_file_sha256,before_state_digest=digest(state),
        original_origin=ORIGIN,limits=LIMITS,preflight_finished=True,consumed_positions=list(CONSUMED),
        original_actual_tokens=state['actual_tokens'],original_actual_cash_usd=state['actual_cash_usd'],
        http_attempts=state['http_attempts'],model_attempts=state['model_attempts'],settlements=settlements,
        files=dict(files),only_exact_original_halt=HALT,unknown_outcome_release_allowed=False,generation_replayed=False,
        original_raw_receipts_unchanged=True,manual_B_GET_already_counted_once=True)
    core['audit_id']=digest(core);return core


def corrected_state(state,audit):
    core={k:v for k,v in audit.items() if k!='audit_id'}
    require(audit.get('audit_id')==digest(core),'Changed recovery audit')
    require(audit.get('original_origin')==ORIGIN and audit.get('limits')==LIMITS and audit.get('budget_path')==str(BUDGET_PATH),'Changed original authorization envelope')
    marker=state.get('recovery_audits',{}).get(audit['audit_id'])
    if marker:
        require(marker.get('before_state_digest')==audit['before_state_digest'],'Conflicting recovery marker')
        require(state['tickets'][B_TICKET].get('state')=='known_terminal_unmetered' and state['tickets'][C_TICKET].get('state')=='settled','Recovered tickets drifted')
        require(state.get('origin')==ORIGIN and state.get('limits')==LIMITS,'Recovered envelope drifted')
        require(state.get('actual_tokens',-1)>=audit['original_actual_tokens']+3639 and state.get('actual_cash_usd',-1)>=audit['original_actual_cash_usd']+.00037833 and state.get('http_attempts',-1)>=audit['http_attempts'] and state.get('model_attempts',-1)>=audit['model_attempts'],'Recovered cumulative counters reset')
        return copy.deepcopy(state),True
    require(digest(state)==audit.get('before_state_digest'),'Budget changed since exact audit; rebuild/review required')
    validate_before(state);result=copy.deepcopy(state);c=audit['settlements']['C'];b=audit['settlements']['B']
    require(c['actual_tokens']==3639 and abs(c['actual_cash_usd']-.00037833)<1e-15 and b['reservation_tokens']==1178000 and b['reservation_cash_usd']==.3585,'Changed audited settlement')
    result['tickets'][C_TICKET].update(state='settled',actual_tokens=c['actual_tokens'],actual_cash_usd=c['actual_cash_usd'],
        reconciliation_audit=audit['audit_id'],original_outcome_unchanged=True)
    result['tickets'][B_TICKET].update(state='known_terminal_unmetered',outcome_known=True,usage_accounting_complete=False,
        terminal_status='failed',terminal_response_id=B_RESPONSE,financial_risk_retained=True,reconciliation_audit=audit['audit_id'])
    result['actual_tokens']+=c['actual_tokens'];result['actual_cash_usd']+=c['actual_cash_usd']
    require(not any(t.get('state')=='pending' for t in result['tickets'].values()),'Pending outcome remains')
    result['halted']=None
    result['recovery_audits']={audit['audit_id']:dict(before_state_digest=audit['before_state_digest'],original_origin=ORIGIN,
        known_terminal_unmetered_ticket=B_TICKET,settled_ticket=C_TICKET,original_halt=HALT)}
    return result,False


def evidence_paths():
    paths={}
    for prefix,rid in (('B',B_ID),('C',C_ID)):
        for name in ('request','receipt','outcome'):paths[prefix+'_'+name]=OLD_OUTPUT/'requests'/rid/(name.upper()+'.json')
    paths['C_get']=OLD_OUTPUT/'requests'/C_ID/'RECONCILIATION/GET-1.json'
    paths['B_get']=ROOT/'skill_stream12_20261030/incident35/failed_get1/RESULT.json'
    return paths


def build():
    paths=evidence_paths();records={k:json.loads(p.read_text()) for k,p in paths.items()}
    state=json.loads(BUDGET_PATH.read_text())
    audit=make_audit(state,records,{str(p):sha(p) for p in paths.values()},budget_file_sha256=sha(BUDGET_PATH))
    corrected_state(state,audit);return audit


def apply(audit_path=AUDIT,*,budget_path=BUDGET_PATH,receipt_path=APPLIED):
    """Explicit root-only mutation, atomic + idempotent; tests use temp files."""
    audit_path,budget_path,receipt_path=map(Path,(audit_path,budget_path,receipt_path));audit=json.loads(audit_path.read_text())
    for path,value in audit['files'].items():require(sha(path)==value,'Original receipt evidence changed')
    with budget_path.with_suffix(budget_path.suffix+'.lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try:
            state=json.loads(budget_path.read_text());updated,already=corrected_state(state,audit)
            if not already:
                require(sha(budget_path)==audit['budget_before_file_sha256'],'Original budget bytes changed')
                tmp=budget_path.with_name(budget_path.name+'.recovery.tmp')
                with tmp.open('x') as f:f.write(json.dumps(updated,sort_keys=True)+'\n');f.flush();os.fsync(f.fileno())
                os.replace(tmp,budget_path)
            record=dict(schema='skill-stream12-recovery-applied/1',audit_path=str(audit_path),audit_sha256=sha(audit_path),audit_id=audit['audit_id'],
                budget_path=str(budget_path),original_origin=ORIGIN,applied_state_digest=digest(updated),
                B_known_terminal_unmetered_tokens=1178000,B_known_terminal_unmetered_cash_usd=.3585,C_settled_tokens=3639,
                no_generation_replayed=True,raw_receipts_unchanged=True)
            if receipt_path.exists():require(json.loads(receipt_path.read_text()).get('audit_sha256')==sha(audit_path),'Conflicting applied proof')
            else:claim(receipt_path,record)
            return dict(applied=True,already_applied=already,**record)
        finally:fcntl.flock(lock,fcntl.LOCK_UN)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--build',action='store_true');p.add_argument('--apply',action='store_true');a=p.parse_args()
    if a.build and not a.apply:claim(AUDIT,build());print(json.dumps(dict(built=True,applied=False,audit=str(AUDIT))))
    elif a.apply and not a.build:print(json.dumps(apply()))
    else:p.error('Choose exactly one explicit operation')

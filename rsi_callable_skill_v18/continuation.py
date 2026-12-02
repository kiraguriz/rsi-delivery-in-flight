"""Immutable disjoint continuation of exactly nine never-started positions."""
import json
from pathlib import Path
from rsiagent_return_v3.records import sha,claim
from .protocol import HERE,ROOT,BASE,BUDGET_PATH,groups,remaining_groups
from .recovery import AUDIT,APPLIED,ORIGIN,OLD_OUTPUT,CONSUMED,B_TICKET,C_TICKET,digest,require,build,corrected_state
from .budget import LIMITS

PLAN=HERE/'CONTINUATION.json'


def make_record():
    frozen=ROOT/'rsi_callable_skill_v17/FREEZE.json';original=json.loads(frozen.read_text())['protocol']
    require(original['run_id']=='codex-skill35' and original['groups']==groups(),'Original public queue/seeds changed')
    paths={frozen,ROOT/'codex_runner_router_v28/FREEZE.json',ROOT/'shared_nrp_v1_30/FREEZE.json',AUDIT,
        OLD_OUTPUT/'CAMPAIGN.json',OLD_OUTPUT/'live_preflight/REPORT.json',
        ROOT/'skill_stream12_20261030/CORRECTION_RUN36.zh-CN.md',ROOT/'skill_stream12_20261030/AUTHORIZATION_RUN36.json',
        ROOT/'skill_stream12_20261030/incident35/LOCAL_CLOSEOUT.json',
        ROOT/'skill_stream12_20261030/incident35/failed_get1/BUDGET_AFTER.json',
        ROOT/'skill_stream12_20261030/verifier_evidence/FAILED_GET_REVIEW.json',
        ROOT/'skill_stream12_20261030/verifier_evidence/INCIDENT_PUBLIC_LOCK.json',
        ROOT/'skill_stream12_20261030/verifier_evidence/RUN35_CLOSEOUT_REVIEW.json'}
    audit=json.loads(AUDIT.read_text());paths.update(map(Path,audit['files']))
    for position in CONSUMED:paths.update((OLD_OUTPUT/'positions'/position/'START.json',OLD_OUTPUT/'positions'/position/'PUBLIC_LOCK.json'))
    files={str(p):sha(p) for p in paths}
    return dict(schema='skill-stream12-continuation/1',run_id='codex-skill36',original_run_id='codex-skill35',
        budget_path=str(BUDGET_PATH),original_origin=ORIGIN,limits=LIMITS,preflight_finished=True,preflight_reused=True,new_fixture_calls=0,
        predecessor_freeze=dict(path=str(frozen),sha256=sha(frozen)),consumed_positions=list(CONSUMED),remaining_groups=remaining_groups(),
        planned_positions=12,new_positions=9,new_groups=3,source_groups_unchanged=True,wire_seed_sent=False,
        settlement_audit=dict(path=str(AUDIT),sha256=sha(AUDIT),audit_id=audit['audit_id']),
        files=files,no_replay_or_replacement=True,unknown_billing_risk_preserved=True)


def verify(binding=None,require_state=True):
    if binding is not None:require(binding==dict(path=str(PLAN),sha256=sha(PLAN)),'Continuation binding changed')
    record=json.loads(PLAN.read_text());require(record==make_record(),'Continuation controls changed')
    original=json.loads((ROOT/'rsi_callable_skill_v17/FREEZE.json').read_text())
    require(original['protocol']['groups']==groups(),'Original queue identity changed')
    started={p.parent.name for p in (OLD_OUTPUT/'positions').glob('*/START.json')}
    require(started==set(CONSUMED),'Consumed sample differs; never replay')
    for group in remaining_groups():
        require(not any((OLD_OUTPUT/'positions'/p['id']/'START.json').exists() for p in group['positions']),'Remaining position already consumed')
    for position in CONSUMED:
        row=json.loads((OLD_OUTPUT/'positions'/position/'START.json').read_text())['position']
        expected=next(p for g in groups() for p in g['positions'] if p['id']==position)
        require(row==expected,'Consumed position/seed/arm identity changed')
    audit=json.loads(AUDIT.read_text())
    if require_state:
        require(APPLIED.is_file(),'Audited accounting correction not yet applied')
        applied=json.loads(APPLIED.read_text())
        require(applied.get('audit_sha256')==sha(AUDIT) and applied.get('audit_id')==audit['audit_id'],'Applied proof differs')
        state=json.loads(BUDGET_PATH.read_text())
        require(state.get('origin')==ORIGIN and state.get('limits')==LIMITS and state.get('preflight_finished') is True,'Original clock/limits/preflight changed')
        require(state.get('halted') is None,'Unsafe accounting/enforcement halt remains')
        before=json.loads((ROOT/'skill_stream12_20261030/incident35/failed_get1/BUDGET_AFTER.json').read_text())
        expected,_=corrected_state(before,audit)
        require(digest(state)==digest(expected) and applied.get('applied_state_digest')==digest(expected),'Pre-admission cumulative counters/tickets/audit marker changed')
        require(audit['audit_id'] in state.get('recovery_audits',{}),'Audit marker missing')
        require(state['tickets'][B_TICKET].get('state')=='known_terminal_unmetered' and state['tickets'][B_TICKET].get('tokens')==1178000 and state['tickets'][B_TICKET].get('cash')==.3585,'Known terminal billing risk changed')
        require(state['tickets'][C_TICKET].get('state')=='settled' and state['tickets'][C_TICKET].get('actual_tokens')==3639 and abs(state['tickets'][C_TICKET].get('actual_cash_usd',0)-.00037833)<1e-15,'C settlement changed')
        require(not any(t.get('state') in ('pending','unknown') for t in state['tickets'].values()),'Unresolved pending/unknown outcome remains')
        require(set(state.get('positions',{}))==set(CONSUMED) and set(state.get('groups',{}))=={'g01-none'},'Budget consumed set changed before admission')
    return record


def initialize(output):
    record=verify(require_state=True)
    claim(Path(output)/'CONTINUATION_BOUND.json',dict(path=str(PLAN),sha256=sha(PLAN),original_output=str(OLD_OUTPUT),record=record))
    return record


def data_roots(root):
    root=Path(root);binding=root/'CONTINUATION_BOUND.json'
    if not binding.exists():return [root]  # Offline synthetic nine-position run, no real records read.
    value=json.loads(binding.read_text());require(value.get('path')==str(PLAN) and value.get('sha256')==sha(PLAN),'Output continuation binding changed')
    return [OLD_OUTPUT,root]


def settled_outcome(path,row):
    path=Path(path)
    if not path.is_relative_to(OLD_OUTPUT):return row
    audit=json.loads(AUDIT.read_text());rid=path.parent.name
    if rid==audit['settlements']['C']['request_id']:
        c=audit['settlements']['C'];return dict(row,state='known',normalized_usage=c['normalized_usage'],raw_usage=None,
            cash_usd=c['actual_cash_usd'],usage_accounting_complete=True,model_outcome_usable=False,
            accounting_only_recovery=True,original_raw_outcome_unchanged=True)
    if rid==audit['settlements']['B']['request_id']:
        return dict(row,known_terminal_unmetered=True,known_terminal_reservation_tokens=1178000,known_terminal_reservation_cash_usd=.3585,unknown_model_outcome=False,usage_accounting_complete=False)
    return row


def manual_http_count(roots):return int(OLD_OUTPUT in roots)

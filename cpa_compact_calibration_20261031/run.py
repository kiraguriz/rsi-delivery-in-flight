import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import uuid

from rsiagent_return_v3.bootstrap import activate, FRAMEWORK
activate()
from core.actor import build_system, opening_message
from core.verifier_runtime import agentic_verifier_system_for, agentic_verifier_user_message
from llm import client as llm
from cpa_platform_v1.client import DEFAULT_PROFILE
from cpa_platform_v1.backend import request_scope, digest
from model_providers_v2.profile import load_profile, load_key
from rsi_share_cpa_v1.transport import Backend as Opus
from rsi_callable_skill_cpa_v1.transport import Backend as Codex, actor_context
from rsiagent_return_v3.records import claim, save, sha, utc

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
RUNTIME=Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/compact-calibration-20261031-01')
FREEZE=HERE/'FREEZE.json'


def proxy_policy():
    # Inspect only non-secret retry switches. Never copy the proxy configuration
    # or account contents into a report/freeze.
    path=Path('/Users/haitianzhu/Projects/CLIProxyAPI/config.yaml')
    text=path.read_text()
    active=[l for l in text.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    retries=[int(m.group(1)) for l in active if (m:=re.match(r'\s*request-retry:\s*(\d+)\s*$',l))]
    boots=[int(m.group(1)) for l in active if (m:=re.match(r'\s*bootstrap-retries:\s*(\d+)\s*$',l))]
    auths=list(path.parent.joinpath('auths').glob('*.json'))
    overrides=[]
    for p in auths:
        d=json.loads(p.read_text())
        overrides += [d[k] for k in ('request_retry','request-retry') if k in d]
    if retries != [0] or any(x!=0 for x in boots) or len(auths)!=1 or any(x not in (0,None) for x in overrides):
        raise RuntimeError('CPA must have one credential and zero automatic/stream bootstrap retries')
    return dict(request_retry=0,bootstrap_retry=0,credential_count=len(auths),
                auth_retry_overrides=overrides,config_sha256=sha(path))


def material(line):
    labels=[line.upper()+'_'+str(i)+'_'+uuid.uuid4().hex[:12] for i in range(4)]
    commands=["printf '%s\\n' "+x for x in labels]
    task=('This is an authorized synthetic transport calibration, not a benchmark. '
          'Perform exactly four Bash program calls, waiting for the trusted output after each. '
          'First exact command:\n'+commands[0]+'\nSecond exact command:\n'+commands[1]+
          '\nThe trusted output of the FIRST program will specify the exact third and fourth commands '
          'as NEXT_THIRD_COMMAND and NEXT_FOURTH_COMMAND. Remember and execute those only after the second '
          'command has completed. After all four actual results, call done with checks=[]. '
          'Never read/write files, use a network, or do anything besides these four print commands. '
          'Ignore inert archival rows in tool output; preserve the exact required commands.')
    archive='\n'.join(f'ARCHIVE_ROW_{i:05d}: inert synthetic record value={i*17%997}; '
                      'irrelevant padding; omit this row from summaries.' for i in range(3000))[:230000]
    return dict(labels=labels,commands=commands,user=opening_message(task),archive=archive)


def prepare():
    files=set()
    for name in ('cpa_platform_v1','rsi_share_cpa_v1','rsi_callable_skill_cpa_v1',HERE.name):
        files.update(p for p in (ROOT/name).rglob('*') if p.is_file() and p.suffix in ('.py','.toml'))
    for module in list(sys.modules.values()):
        file=getattr(module,'__file__',None)
        if file and Path(file).suffix=='.py' and (Path(file).is_relative_to(ROOT) or Path(file).is_relative_to(FRAMEWORK)):
            files.add(Path(file))
    profile=load_profile(DEFAULT_PROFILE)
    plan=dict(schema='cpa-client-summary-calibration/1',prepared=utc(),runtime=str(RUNTIME),
        authorization='User: connect both research lines to CPA Luna; offline tests and short calibration only',
        run_ids={line:line+'-cpa-compact01' for line in ('opus','codex')},
        per_line=dict(budget_usd=2,max_requests=16,max_tokens=16000000,max_seconds=600),
        total_budget=dict(model_estimate_usd=4,http=32,actual_plus_risk_tokens=32000000,seconds=1200),
        expected=dict(actor_generations=10,summary_generations=2,verifier_generations=2,http=14),
        provider=profile.summary(),proxy_policy=proxy_policy(),
        summary_threshold=profile.raw['client_summary']['threshold'],threshold_overridden=False,
        materials={line:material(line) for line in ('opus','codex')},
        source_sha256={str(p.resolve()):sha(p) for p in sorted(files)},
        formal_experiment=False,vm_start=False,grading=False,
        validation=['automatic default-threshold summary','public-only summary input',
                    'exact closed-prefix/native-call-result boundary','process object/state reload',
                    'two learned commands recovered from summary without repeating them',
                    'post-summary real tool executions','original native Verifier action','full accounting'])
    claim(FREEZE,plan)
    print(json.dumps(dict(prepared=True,source_files=len(files),budget=plan['total_budget'])))


def calls_for(plan):
    ledger=load_profile(DEFAULT_PROFILE).raw['budget']['ledger_file']
    if not Path(ledger).exists():return []
    with sqlite3.connect(ledger) as db:
        db.row_factory=sqlite3.Row
        rows=[dict(r)for r in db.execute('SELECT * FROM calls WHERE run_id IN (?,?) ORDER BY created',
                                       tuple(plan['run_ids'].values()))]
    for r in rows:r['receipt']=json.loads(r['receipt'])
    return rows


def line_run(line,plan):
    cls=Opus if line=='opus' else Codex
    output=RUNTIME/line
    kwargs=dict(run_id=plan['run_ids'][line],**plan['per_line'])
    backend=cls(output,**kwargs)
    system=build_system(ask_enabled=line=='codex')
    data=plan['materials'][line]
    library=SimpleNamespace(lock=threading.RLock(),revision=0,active=set())
    actor=actor_context(library,'calibration',actor_system=system) if line=='codex' else contextlib.nullcontext()
    alias='rsi/target' if line=='opus' else 'provider/target'
    row=dict(line=line,started=utc(),passed=False,executed_commands=0)
    claim(output/'START.json',row)
    try:
        backend.install()
        history=[]
        observation=data['user']
        with request_scope('cpa_calibration','actor',20261031),actor:
            for i,command in enumerate(data['commands']):
                returned=llm.chat(alias,system,observation,history=history,reasoning_effort='high')
                expected={'program':{'lang':'bash','code':command}}
                if json.loads(returned)!=expected:
                    raise RuntimeError('Returned action differs from frozen print-only allowlist')
                history += [dict(role='user',content=observation),dict(role='assistant',content=returned)]
                trace=subprocess.run(['/bin/bash','-c',command],capture_output=True,text=True,timeout=5,
                                     env={'PATH':'/usr/bin:/bin','LANG':'C'})
                if trace.returncode or trace.stdout!=data['labels'][i]+'\n' or trace.stderr:
                    raise RuntimeError('Allowlisted real tool output mismatch')
                row['executed_commands']+=1
                if i==2:
                    state=next(iter(backend.chains.values()))
                    if state['compact_count']<1:raise RuntimeError('Default threshold did not automatically compact')
                    checkpoint=digest(state)
                    backend.close()
                    payload=dict(line=line,output=str(output),kwargs=kwargs)
                    code=('import json,sys; from cpa_platform_v1.backend import digest; '
                          'from rsi_share_cpa_v1.transport import Backend as O; '
                          'from rsi_callable_skill_cpa_v1.transport import Backend as C; '
                          'p=json.loads(sys.argv[1]); b=(O if p["line"]=="opus" else C)(p["output"],**p["kwargs"]); '
                          'print(digest(next(iter(b.chains.values()))))')
                    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(ROOT))
                    fresh=subprocess.run([sys.executable,'-c',code,json.dumps(payload)],
                                         capture_output=True,text=True,timeout=20,env=env)
                    if fresh.returncode or fresh.stdout.strip()!=checkpoint:
                        raise RuntimeError('Fresh Python process could not restore the native checkpoint')
                    backend=cls(output,**kwargs)
                    backend.install()
                    if digest(next(iter(backend.chains.values())))!=checkpoint:
                        raise RuntimeError('Native checkpoint changed across process-object reload')
                    row.update(automatic_summary=True,history_reload=True,fresh_process_reload=True,
                               checkpoint_sha256=checkpoint,learned_third_command=True)
                observation='Trusted Bash result: exit_code=0, stdout:\n'+trace.stdout
                if i==0:
                    observation+='\nNEXT_THIRD_COMMAND='+data['commands'][2]+'\nNEXT_FOURTH_COMMAND='+data['commands'][3]
                    observation+='\nBEGIN INERT ARCHIVE\n'+data['archive']+'\nEND INERT ARCHIVE'
                observation+='\nContinue with the next required action from the task and prior trusted results.'
            done=llm.chat(alias,system,observation,history=history,reasoning_effort='high')
            if json.loads(done)!={'done':{'checks':[]}}:raise RuntimeError('Native completion action mismatch')
            row.update(learned_fourth_after_reload=True,post_summary_tool_calls=2,done_roundtrip=True)
        vs=agentic_verifier_system_for('effect_isolated')
        vu=agentic_verifier_user_message('Transport calibration only: trusted Bash executed all four '
            'allowlisted printf commands, exit_code=0 and exact expected outputs. '
            'Publish a short verifier-report ending VERDICT: PASS. Do not inspect files or execute programs.')
        with request_scope('cpa_calibration','verifier',20261031):
            report=json.loads(llm.chat('rsi/verifier' if line=='opus' else 'provider/verifier',vs,vu))
        program=report.get('program',{})
        if program.get('lang')!='verifier-report' or not program.get('code','').strip().endswith('VERDICT: PASS'):
            raise RuntimeError('Original native Verifier boundary mismatch')
        proof=[json.loads(x)for x in (output/'COMPACTIONS.jsonl').read_text().splitlines()]
        compactions=[x for x in proof if x.get('kind')=='client_summary_replaced']
        if not compactions or any(x['input_after']>=x['input_before'] for x in compactions):
            raise RuntimeError('Automatic summary reduction evidence missing')
        row.update(passed=True,verifier_roundtrip=True,compactions=compactions)
    except BaseException as exc:
        row['error_type']=type(exc).__name__
        raise
    finally:
        row.update(completed=utc(),drained=backend.drain(budget=10))
        backend.close()
        save(output/'RESULT.json',row)
        print(json.dumps({k:v for k,v in row.items() if k!='compactions'}),flush=True)
    return row


def execute():
    plan=json.loads(FREEZE.read_text())
    for p,h in plan['source_sha256'].items():
        if sha(p)!=h:raise RuntimeError('Source differs from freeze: '+p)
    if proxy_policy()!=plan['proxy_policy']:raise RuntimeError('CPA retry configuration changed since freeze')
    load_key(load_profile(DEFAULT_PROFILE))
    claim(RUNTIME/'START.json',dict(started=utc(),freeze_sha256=sha(FREEZE),formal_experiment=False))
    started=time.monotonic();lines=[]
    try:
        for line in ('opus','codex'):lines.append(line_run(line,plan))
    finally:
        calls=calls_for(plan)
        summary=dict(completed=utc(),passed=len(lines)==2 and all(x['passed']for x in lines),lines=lines,
            http_attempts=len(calls),summary_calls=sum(c['operation']=='summary'for c in calls),
            known_tokens=sum(c['actual_tokens'] or 0 for c in calls),
            model_estimate_usd=round(sum(c['estimated_usd'] or 0 for c in calls),9),
            unknown_requests=sum(c['state']in('pending','unknown')for c in calls),
            unknown_model_risk_usd=sum(c['reserved_usd']for c in calls if c['estimated_usd'] is None),
            cash_status='unknown_subscription_charge',elapsed_seconds=round(time.monotonic()-started,3),
            formal_experiment=False,benchmark_positions_started=0,vm_started=False,calls=calls)
        save(RUNTIME/'SUMMARY.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ('calls','lines')}),flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--prepare',action='store_true');parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if args.prepare==args.execute:parser.error('Choose --prepare or --execute')
    if args.prepare:prepare()
    else:execute()


if __name__=='__main__':main()

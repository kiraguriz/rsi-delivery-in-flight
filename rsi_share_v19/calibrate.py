"""Frozen print-only CPA summary/restore calibration before the overnight run."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from rsiagent_return_v3.bootstrap import activate
activate()
from core.actor import build_system
from core.verifier_runtime import agentic_verifier_system_for,agentic_verifier_user_message
from core.verifier import _parse_agentic_verifier_report
from claude_platform_v1.backend import digest
from cpa_compact_calibration_20261031.run import material,proxy_policy
from rsiagent_return_v3.records import claim,sha,utc
from . import protocol as p,transport

ROOT=p.BASE/p.CALIBRATION_ID


def validate_report(action):
    program=action.get('program',{})
    if program.get('lang')!='verifier-report' or _parse_agentic_verifier_report(program.get('code',''))!='pass':
        raise RuntimeError('Original Verifier parser did not accept PASS')


def prepare():
    files={str(f):sha(f) for directory in (p.HERE,p.ROOT/'cpa_platform_v2')
           for f in directory.rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix in ('.py','.toml')}
    plan=dict(utc=utc(),authorization=p.AUTHORIZATION,limits=p.CALIBRATION_LIMITS,profile=p.PROFILE.summary(),
              source_hashes=files,material=material('opus'),proxy_policy=proxy_policy(),model_calls_before_this=0)
    claim(ROOT/'PLAN.json',plan)
    print(json.dumps(dict(prepared=True,runtime=str(ROOT),limits=p.CALIBRATION_LIMITS)))


def execute():
    if (ROOT/'RESULT.json').exists():raise RuntimeError('Calibration ID already consumed; never replay')
    plan=json.loads((ROOT/'PLAN.json').read_text())
    for name,h in plan['source_hashes'].items():
        if sha(name)!=h:raise RuntimeError('Calibration source changed after its freeze')
    if proxy_policy()!=plan['proxy_policy']:raise RuntimeError('CPA retry policy changed')
    data=plan['material'];args=dict(run_id=p.CALIBRATION_ID,**p.CALIBRATION_LIMITS)
    output=ROOT/'transport';backend=transport.Backend(output,**args)
    hist=[];user=data['user'];system=build_system();evidence=[]
    result=dict(utc=utc(),passed=False,requests_limit=p.CALIBRATION_LIMITS['max_requests'])
    started=time.monotonic()
    try:
        with transport.position(backend,'calibration',20261101):
            for i,command in enumerate(data['commands']):
                text=backend.chat('rsi/target',system,user,history=hist,reasoning_effort='high')
                if json.loads(text)!={'program':{'lang':'bash','code':command}}:
                    raise RuntimeError('Model action differs from frozen print-only allowlist')
                hist += [dict(role='user',content=user),dict(role='assistant',content=text)]
                run=subprocess.run(['/bin/bash','-c',command],capture_output=True,text=True,timeout=5,
                                   env={'PATH':'/usr/bin:/bin','LANG':'C'})
                if run.returncode or run.stdout!=data['labels'][i]+'\n' or run.stderr:
                    raise RuntimeError('Allowlisted print result mismatch')
                evidence.append(dict(command=command,exit_code=0,stdout=run.stdout,expected_stdout=run.stdout))
                if i==2:
                    state=next(iter(backend.chains.values()))
                    if state['compact_count']<1:raise RuntimeError('Default threshold did not trigger summary')
                    checkpoint=digest(state)
                    code=('import json,sys; from rsi_share_v19.transport import Backend; '
                          'from claude_platform_v1.backend import digest; '
                          'b=Backend(sys.argv[1],**json.loads(sys.argv[2])); '
                          'print(digest(next(iter(b.chains.values()))))')
                    child=subprocess.run([sys.executable,'-B','-c',code,str(output),json.dumps(args)],
                        capture_output=True,text=True,timeout=30,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(p.ROOT)))
                    if child.returncode or child.stdout.strip()!=checkpoint:raise RuntimeError('Fresh process restore failed')
                    backend=transport.Backend(output,**args)
                    result.update(automatic_summary=True,fresh_process_restore=True)
                user='Trusted Bash result: exit_code=0, stdout:\n'+run.stdout
                if i==0:
                    user+='\nNEXT_THIRD_COMMAND='+data['commands'][2]+'\nNEXT_FOURTH_COMMAND='+data['commands'][3]
                    user+='\nBEGIN INERT ARCHIVE\n'+data['archive']+'\nEND INERT ARCHIVE'
                user+='\nContinue with the next required action from the task and trusted results.'
            text=backend.chat('rsi/target',system,user,history=hist,reasoning_effort='high')
            if json.loads(text)!={'done':{'checks':[]}}:raise RuntimeError('Completion action mismatch')
        with transport.position(backend,'verifier-calibration',20261101):
            vs=agentic_verifier_system_for('effect_isolated')
            vu=agentic_verifier_user_message('Transport calibration: actual trusted execution records:\n'+
                json.dumps(evidence)+'\nEach actual stdout equals expected_stdout and exit_code=0. '
                'Verify only these four print requirements. Do not run programs or inspect files. Publish verifier-report.')
            text=json.loads(backend.chat('rsi/verifier',vs,vu,history=[]))
            validate_report(text)
        events=[json.loads(line) for line in (output/'COMPACTIONS.jsonl').open()]
        summaries=[e for e in events if e.get('kind')=='client_summary_replaced']
        if not summaries or any(e['input_after']>=e['input_before'] for e in summaries):
            raise RuntimeError('Summary reduction missing')
        result.update(passed=True,actual_print_commands=4,post_summary_tools=True,done=True,verifier=True,summaries=summaries)
    except BaseException as exc:
        result.update(error=type(exc).__name__,detail=str(exc)[:1000]);raise
    finally:
        result.update(utc=utc(),seconds=round(time.monotonic()-started,3))
        claim(ROOT/'RESULT.json',result)
        print(json.dumps({k:v for k,v in result.items() if k!='summaries'},ensure_ascii=False))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');args=parser.parse_args()
    prepare() if args.prepare else execute()

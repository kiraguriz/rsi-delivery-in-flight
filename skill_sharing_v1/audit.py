"""Read-only crash-safe accounting, without any sender, VM or replay capability."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from .common import MODEL_ID, sha, utc

def valid_usage(value, rec):
    if not isinstance(value,dict):
        return False
    a,b = value.get('prompt_tokens'),value.get('completion_tokens')
    return (type(a) is int and type(b) is int and 0<=a<=rec['input_upper']
            and 0<=b<=rec['output_cap'] and value.get('total_tokens',a+b)==a+b)

def audit(output):
    output=Path(output)
    path=output/'transport/transport_events.jsonl'
    records, warnings = {}, []
    if path.exists():
        lines=path.read_text().splitlines()
        for i,line in enumerate(lines):
            try:
                e=json.loads(line)
            except json.JSONDecodeError:
                if i!=len(lines)-1:
                    raise RuntimeError('Malformed non-final journal line; manual audit required')
                warnings.append('Incomplete final journal line ignored; no replay permitted')
                continue
            key=e.get('request_key'); kind=e['kind']
            if kind=='reserved':
                if key in records:
                    raise RuntimeError('Duplicate durable request claim')
                records[key]={'stream':e.get('stream'),'input_upper':e['input_upper'],
                              'output_cap':e['output_cap'],'attempts':0,'phase':'reserved','usage':None}
            elif key in records:
                r=records[key]
                if kind=='dispatch_attempted':
                    r.update(attempts=max(r['attempts'],e.get('attempt',1)),phase='dispatched')
                elif kind=='response_known':
                    r.update(usage=e['usage'],phase='known')
                elif kind=='local_admission_stop':
                    r['phase']='not_sent'
                elif kind=='stopped':
                    r.update(phase=e.get('phase','unknown'),usage=e.get('actual_usage'))
        for key,r in records.items():
            # A process may die after receipt fsync and before the response_known event.
            rp=path.parent/(hashlib.sha256(key.encode()).hexdigest()+'.receipt.json')
            if r['attempts'] and r['phase']!='not_sent' and not valid_usage(r['usage'],r) and rp.exists():
                try:
                    receipt=json.loads(rp.read_text()); data=receipt['response']
                    if receipt.get('http_status')==200 and data.get('model')==MODEL_ID and valid_usage(data.get('usage'),r):
                        r['usage']=data['usage']
                except (ValueError,KeyError,TypeError):
                    warnings.append('Unusable receipt: '+key)
    total={'requests':0,'known_tokens':0,'unknown_reserved':0,'charged_tokens':0}
    for r in records.values():
        if r['phase']=='not_sent' or not r['attempts']:
            continue
        total['requests']+=r['attempts']
        if valid_usage(r['usage'],r):
            total['known_tokens']+=r['usage']['prompt_tokens']+r['usage']['completion_tokens']
        else:
            total['unknown_reserved']+=r['input_upper']+r['output_cap']
    total['charged_tokens']=total['known_tokens']+total['unknown_reserved']
    counts={'success':0,'failure':0,'unknown':0}
    for start in sorted((output/'positions').glob('*/START.json')):
        result_path=start.parent/'RESULT.json'
        if result_path.exists():
            result=json.loads(result_path.read_text())
            status=result.get('status','unknown')
            if status not in counts:status='unknown'
            lock=start.parent/'PUBLIC_LOCK.json'
            if status in ('success','failure') and (not lock.exists() or sha(lock)!=result.get('public_lock_sha256')):
                raise RuntimeError('Scored result lacks immutable public lock: '+start.parent.name)
        else:status='unknown'
        counts[status]+=1
    report_path=output/'REPORT.json'
    matches=None
    if report_path.exists():
        report=json.loads(report_path.read_text())
        matches=(report['physical_accounting']['charged_tokens']==total['charged_tokens']
                 and report['physical_accounting']['physical_requests']==total['requests']
                 and report['started_denominator']==sum(counts.values()))
        if not matches:warnings.append('Final report differs from durable ledger; use this audit and investigate')
    return {'utc':utc(),'mode':'read_only_no_replay','physical':total,'counts':counts,
            'started_denominator':sum(counts.values()),'matches_final_report':matches,
            'warnings':warnings,'whole_study_prior_tokens':11344,'prior_tokens_in_this_run':0,
            'journal_sha256':sha(path) if path.exists() else None}

def main():
    p=argparse.ArgumentParser();p.add_argument('output')
    print(json.dumps(audit(p.parse_args().output),ensure_ascii=False,indent=2))

if __name__=='__main__':main()

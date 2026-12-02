"""Deterministic complete/failing campaign checks using real tokenization, zero API/VM."""
from __future__ import annotations
import argparse
import asyncio
import json
from pathlib import Path
from continuous_memory_executor_v2_1_1.transport import SenderError
from .audit import audit
from .common import HERE, OUTPUT, save, utc
from .model_io import ModelIO,current_request
from .runner import Campaign
from .synthetic import FakeEnvironment,handler

async def checks(output):
    output=Path(output)
    if output.exists():raise FileExistsError('Do not overwrite a prior offline check')
    output.mkdir(parents=True)
    summaries=[]
    for mode in ('complete','invalid_representation','no_savings','unknown'):
        def provider(body,attempt):
            context=current_request.get()
            if mode=='unknown' and context['request_key']=='source_A:00':
                raise SenderError('Synthetic unknown outcome',sent=True)
            response=handler(body,attempt)
            msg=response['body']['choices'][0]['message']
            if mode=='invalid_representation' and context['stream']=='extract_source_A_skills':
                msg['content']=json.dumps({'text':'bad syntax','code':'def:','check':'import x\nassert True'})
            if mode=='no_savings' and context['stream'].endswith('__none'):
                usage=response['body']['usage'];usage.update(completion_tokens=1000,total_tokens=1001)
            return response
        model=ModelIO.synthetic(output/mode/'transport',provider,
                                 estimator=ModelIO.estimator(OUTPUT/'assets/model'))
        try:
            report=await Campaign(output/mode,model,FakeEnvironment,synthetic=True).run()
            a=audit(output/mode)
            assert a['matches_final_report'] is True and not a['warnings'],a
            if mode=='complete':
                assert report['stage']=='completed' and report['counts']['success']==26 and report['gate']['passed']
                assert report['physical_accounting']['physical_requests']==57
            elif mode=='invalid_representation':
                assert report['stage']=='stopped_at_representation_gate'
                assert report['started_denominator']==2 and report['stop_reason'] is None
            elif mode=='no_savings':
                assert report['stage']=='stopped_at_development_gate' and report['started_denominator']==8
                assert report['counts']['not_started']==18 and not report['gate']['passed']
            else:
                assert report['counts']['unknown']>=1 and report['counts']['not_started']>=24
                assert a['physical']['unknown_reserved']>0
                records=model.snapshot()['requests']
                assert records['source_A:00']['attempts']==1
                assert all(not k.startswith('dev_') for k in records)
            # Deliberately injected private reasoning must never reach extracted evidence/public locks.
            for path in list((output/mode/'library').glob('*EVIDENCE.json'))+list((output/mode/'positions').glob('*/PUBLIC_LOCK.json')):
                assert 'SYNTHETIC_PRIVATE_SENTINEL' not in path.read_text(),str(path)
            save(output/mode/'AUDIT.json',a)
            summaries.append({'mode':mode,'passed':True,'stage':report['stage'],
                              'counts':report['counts'],'requests':a['physical']['requests'],
                              'accounting_reconciled':True,'private_reasoning_excluded':True})
        finally:model.close()
    result={'utc':utc(),'passed':True,'synthetic':True,'real_model_calls':0,'real_environment_calls':0,
            'real_tokenizer':True,'scenarios':summaries}
    save(output/'CHECKS.json',result)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True)
    print(json.dumps(asyncio.run(checks(p.parse_args().output)),ensure_ascii=False,indent=2))

if __name__=='__main__':main()

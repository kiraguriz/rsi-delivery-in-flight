"""Full official-loop campaign through the real shared provider and local HTTP."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch
from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, utc
from . import campaign
from .tests.fakes import Factory, Sender, fake_role, native_grade, program
from .tests.http_fakes import backend as http_backend


class QuietSender(Sender):
    async def send_request(self,*args,**kwargs):
        result=await super().send_request(*args,**kwargs)
        if fake_role.get()=='target':
            message=result['body']['choices'][0]['message']
            if 'rsi-skill publish' in message['content']:message['content']=program('OFFLINE_FIXTURE_OBSERVE')
            elif 'rsi-skill list' in message['content']:
                message['content']=json.dumps({'done':{'checks':[{'desc':'candidate runtime is live',
                    'probe':'ps -eo pid,comm | head -n 5 && echo PASS'}]}})
        return result


def run(output,scenario='normal'):
    if scenario not in ('normal','no_opportunity'):raise ValueError('Unknown fake scenario')
    activate();output=Path(output);factory=Factory()
    sender=Sender() if scenario=='normal' else QuietSender()
    with http_backend(output,sender,accounted=True) as (backend,sender,server):
        backend.install()
        try:
            with patch.object(campaign,'grade',native_grade):report=campaign.run(factory,backend,output)
            expected=9
            c_calls=report['analysis']['exploratory_gate']['verified_C_call_counts']
            assert all(n>0 for n in c_calls.values()) if scenario=='normal' else all(n==0 for n in c_calls.values())
            evidence=dict(passed=len(report['positions'])==expected,verified_C_call_counts=c_calls,
                utc=utc(),scenario=scenario,actual_model_calls=0,actual_containers=0,
                localhost_http_calls=len(server.log),shared_provider_not_stubbed=True,
                simulated_requests=len(sender.seen),positions=len(report['positions']),
                official_actor_and_verifier=True,real_tokenizer=True,
                peak_simulated_containers=factory.peak,predetermined_groups=3,no_chance_gate=True,
                fake_cross_task_calls=report['analysis']['arms']['skills_live']['inflight_cross_task_calls'],
                full_http_budget_accounting=backend.budget.snapshot()['http_attempts']==len(server.log),
                input_count_requests=report['analysis']['input_count_costs']['requests'],
                predecessor_costs_included=False,scope='nine never-started successor positions only',
                counted_tokens_not_consumption=True)
            claim(output/'DRYRUN.json',evidence);return evidence
        finally:factory.close()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output');p.add_argument('--scenario',choices=('normal','no_opportunity'),default='normal')
    a=p.parse_args();print(json.dumps(run(a.output,a.scenario)))

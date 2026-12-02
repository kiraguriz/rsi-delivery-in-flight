"""One bounded frozen-content development comparison, using v2.1.1 extraction.

Only CLI --live dispatches. No VM startup, automatic retries or source replenishment.
"""
from __future__ import annotations
import argparse, asyncio, copy, fcntl, hashlib, json, os, random, time
from pathlib import Path
from .common import HERE, Journal, save, digest, utc
from . import runtime
from .run import Coordinator, build_live, build_synthetic, technical_gate, archive
from .memory import MemorySnapshot
from .report import lock_public, _result_reward

GENERIC = """Before acting, inspect the actual local state and identify the requested outputs,
constraints, and preservation requirements. Base each change on observed evidence.
When modifying recoverable data or history, preserve a working copy when practical.
Use targeted public checks to verify intermediate results and the final deliverable;
check completeness and unintended changes, not only command exit status. If a check
fails, diagnose its visible cause before repeating an operation. Prefer the smallest
useful experiment to unbounded enumeration. Stop when the public requirements are
satisfied or the fixed budget is exhausted. Never infer a hidden verifier result."""
SOURCE_TASKS = [('r01_A-new_p06','git-leak-recovery'),('r01_A-new_p01','sqlite-db-truncate')]
TARGETS = ['fix-git','sanitize-git-repo','db-wal-recovery']
MASTER=21120261021

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def make_plan(baseline, source_root):
    baseline=Path(baseline); source_root=Path(source_root)
    base=json.loads((baseline/'plans/TASK_MANIFEST_gate.json').read_text())
    tasks={t:copy.deepcopy(base['tasks'][t]) for t in TARGETS+[t for _,t in SOURCE_TASKS]}
    positions=[]; sources=[]
    for key,task in SOURCE_TASKS:
        source=source_root/'source_contexts'/f'{key}.json'
        original=json.loads(source.read_text())
        data={k:copy.deepcopy(original[k]) for k in ('source','stop','public')}
        if data['source']!=key or data['stop'] not in ('actor_returned','call_cap','actor_deadline_admission_reserve'):
            raise ValueError('source must have naturally ended; no success filter')
        # Public-only replay: exclude historical assistant analysis/reasoning and source grade.
        dest=HERE/'inputs'/f'{key}.json';save(dest,data)
        sources.append({'key':key,'task':task,'input':str(dest.relative_to(HERE)),
                        'sha256':sha(dest),'original_path':str(source),'original_sha256':sha(source),
                        'outcome':'unknown','selection':'fixed A-new trace by public subskill; not score'})
        positions.append({'position_id':key,'run_id':'content_sources','phase':'practice','arm':'A-new',
                          'task_id':task,'family':tasks[task]['family'],'seed':MASTER+len(positions),
                          'source_replay_only':True,'pair_key':'source:'+task})
    pairs=[]
    for rep in (1,2):
        for i,task in enumerate(TARGETS):
            seed=int.from_bytes(hashlib.sha256(f'{MASTER}:{rep}:{task}'.encode()).digest()[:4],'big')&0x7fffffff
            pair=[]
            for arm in ('G','GX'):
                key=f'r{rep:02d}_{arm}_t{i+1:02d}'
                pair.append({'position_id':key,'run_id':'content_sources','phase':'evaluation','arm':arm,
                              'task_id':task,'family':tasks[task]['family'],'seed':seed,'replicate':rep,
                              'snapshot':'final','memory_view':'supported_plus_trial',
                              'pair_key':f'{rep}:{task}','score_claim_id':key})
            pairs.append(pair)
    random.Random(MASTER).shuffle(pairs)
    recipients=[]; evaluation_blocks=[]
    for i in range(0,len(pairs),2):
        block=[p for pair in pairs[i:i+2] for p in pair]
        random.Random(MASTER+i+1).shuffle(block)
        recipients.extend(block);evaluation_blocks.append([p['position_id'] for p in block])
    positions+=recipients
    keys=[s['key'] for s in sources]
    old_log=source_root/'transport/transport_events.jsonl'
    old_events=[json.loads(line) for line in old_log.read_text().splitlines()]
    historical={}
    for key in keys:
        calls=[e for e in old_events if e['kind']=='response_known' and e.get('request_key','').startswith(key+':')]
        historical[key]={'known_calls':len(calls),'prompt_tokens':sum(e['usage']['prompt_tokens'] for e in calls),
                         'completion_tokens':sum(e['usage']['completion_tokens'] for e in calls)}
    return {**{k:base[k] for k in ('benchmark','task_commit','harbor_commit')},
            'schema_version':'content-diagnostic/2.1.1','plan':'content','master_seed':MASTER,
            'tasks':tasks,'positions':positions,'sources':sources,'evaluation_blocks':evaluation_blocks,'recipient_order':[p['position_id'] for p in recipients],
            'historical_sunk_source_costs':{'source_log':str(old_log),'sha256':sha(old_log),'sources':historical,'excluded_from_new_spend':True},
            'generic':GENERIC,'blocks':[], 'execution':{'workers_per_stream':4,'streams_in_parallel':1,
              'actor_calls_max':32,'actor_timeout_override_s':1800},
            'runs':[{'run_id':'content_sources','arm':'A-new','practice_position_ids':keys,'source_batches':[keys],
                     'evaluation_position_ids':{}}],
            'counts':{'historical_source_replays':2,'new_environments':12,'native_scores_max':12,
                      'targets':3,'paired_seeds_per_target':2,'total_positions_including_source_replays':14},
            'estimand':'descriptive G versus G+X fixed-content total recipient outcomes and costs; not online timing or equal-capability efficiency',
            'selection_rationale':{'fix-git':'Unreachable/reflog Git-object inspection overlaps with source git-leak-recovery; merge goal differs, transfer uncertain.',
               'sanitize-git-repo':'Removal of secrets from history while preserving unrelated repository content overlaps with source git-leak-recovery.',
               'db-wal-recovery':'Public SQLite corruption inspection/recovery and JSON checks overlap with sqlite-db-truncate; WAL corruption differs, transfer uncertain.'},
            'source_policy':'No new source environment or score; newly metered reflection+verification of fixed naturally ended old traces. No outcome bit supplied (unknown). Zero cards still execute all recipients.',
            'recipient_policy':'Same generic reminder and paired requested seeds; three four-slot blocks, each holding two complete pairs; randomized slots, full block drain; fresh environments. Frozen supported_plus_trial content; original select scope/rank/token rule. No recipient learning or extra retry.'}

def execution_manifest(tm):
    from .nrp_profile import MINIMAX_4_LANES
    roles={'actor':0,'evaluation':384,'reflection':2,'verification':2,'technical':3}
    caps=MINIMAX_4_LANES['max_tokens']
    return {'task_manifest':tm,'outcome_signal':True,'outcome_wait_seconds':300,'memory_payload_tokens_max':2048,
            'trial_capacity':2,'budget':{'role_call_caps':roles,'model_calls_max':sum(roles.values()),
              'http_attempts_max':4*sum(roles.values()), 'rate_limit_resends_max_per_logical_request':3,
              'unknown_or_generated_response_retries':0,
              'input_tokens_reserved_max':15360*sum(roles.values()),
              'output_tokens_reserved_max':sum(n*caps[r] for r,n in roles.items()),'overall_wall_seconds':7200}}

class ContentCoordinator(Coordinator):
    def __init__(self,*args,**kwargs):
        kwargs.setdefault("drain_seconds",620)
        super().__init__(*args,**kwargs)

    async def learning(self):
        rid='content_sources'; memory=self.ctx.memories[rid]
        self.state['streams'][rid]={'started_epoch':time.time(),'started_utc':utc()}
        # Same fixed two sources, deterministic order; no recipient results exist yet.
        for src in self.tm['sources']:
            key=src['key']; path=HERE/src['input']
            if sha(path)!=src['sha256']:raise RuntimeError('source input hash changed')
            data=json.loads(path.read_text()); public=copy.deepcopy(data['public'])
            # Historical logs lack generating-request ids. Preserve original bytes in inputs;
            # group each action and following observations mechanically for local checking.
            # These identifiers are explicitly historical group ids, never live exposures.
            group=None
            for e in public:
                if e['kind']=='action':group='historical-action:'+e['id']
                if group:e['metadata']={**e.get('metadata',{}),'call_id':group}
                memory.append_public_event(e)
                Journal(self.output/'public'/f'{key}.jsonl').event('public_event',event=e)
            self.ctx.public[key]=public
            self.ctx.outcomes[key]='unknown'
            future=asyncio.get_running_loop().create_future();future.set_result('unknown')
            self.ctx.outcome_futures[key]=future
            memory.record_outcome(key,'unknown')
            save(self.output/'source_contexts'/f'{key}.json',{'source':key,'public':public,
                  'historical_source_replay':True,'original_sha256':src['original_sha256'],'grade_supplied':False})
            await self.ctx.learn(key,[{'role':'user','content':'This is a fixed naturally ended historical source. Reconstruct only from the supplied public actions and observations. Original private reasoning and task grade are unavailable.'}],public)
            self.ctx.source_terminal[rid].add(key)
            self.state['positions'][key]={'status':'finished','source_replay_only':True,'outcome':'unknown'}
            self.status()
            if self.ctx.fatal:return
        snap=memory.evaluation_view(memory.snapshot(),'supported_plus_trial')
        freeze={'utc':utc(),'snapshot':snap.as_dict(),'source_inputs':self.tm['sources'],
                'recipient_results_exist':False,'zero_entries_permitted':True}
        if (self.output/'CONTENT_FREEZE.json').exists():raise RuntimeError('content freeze already exists')
        save(self.output/'CONTENT_FREEZE.json',freeze)
        self.content_snapshot=snap
        self.state['streams'][rid].update(finished=True,ended_epoch=time.time(),ended_utc=utc())
        self.ctx.events.event('content_frozen',snapshot_sha256=snap.sha256,entries=len(snap.entries))

    async def evaluation(self):
        for key in self.tm['recipient_order']:
            self.ctx.frozen_evaluation[key]=(self.content_snapshot if self.ctx.positions[key]['arm']=='GX' else self.ctx._empty_snapshot())
        for block in self.tm['evaluation_blocks']:
            if self.ctx.fatal:break
            await self.pool(block,self.container_count)
            self.ctx.events.event('content_block_drained',positions=block)

    async def execute(self):
        ticker=asyncio.create_task(self.ticker())
        try:
            await technical_gate(self.transport,self.output)
            self.status('source_reextraction');await self.learning()
            if not self.ctx.fatal:
                self.status('content_recipients');await self.evaluation()
        except asyncio.CancelledError:
            self.ctx.fail('content_controller_cancelled_or_deadline')
            raise
        except Exception as exc:
            self.ctx.fail('content_controller_exception',exc)
            save(self.output/'CONTROLLER_ERROR.json',{'error':type(exc).__name__,'detail':str(exc)})
        finally:
            # All callers have returned/cancelled. Complete shielded sends before the
            # single immutable label lock. A drain deadline preserves full unknowns.
            self.stopping=True;ticker.cancel();await asyncio.gather(ticker,return_exceptions=True)
            self.status('draining')
            drained=await self.transport.drain(timeout=self.drain_seconds)
            if not drained:
                self.ctx.fail('content_drain_deadline_unknown')
                pending=list(self.transport.background)
                for task in pending:task.cancel()
                await asyncio.gather(*pending,return_exceptions=True)
            self.ctx.events.event('content_transport_drained',complete=drained,
                                  unsettled=self.transport.snapshot().get('unsettled_commitment_upper'))
            self.status('reporting')
            if (self.output/'PUBLIC_LOCK.json').exists():
                raise RuntimeError('Content public labels already locked; no duplicate finalization')
            finalize_content(self.output,self.manifest,self.state,self.transport.snapshot())
            self.state['complete']=not self.ctx.fatal and all(s['status']=='finished' for s in self.state['positions'].values())
            self.status('complete' if self.state['complete'] else 'stopped_requires_review')

def finalize_content(output,manifest,state,transport):
    output=Path(output)
    if (output/'PUBLIC_LOCK.json').exists() or (output/'MECHANISM_LABELS.json').exists():
        raise RuntimeError('Content finalization is immutable and one-shot')
    tm=manifest['task_manifest'];events=[json.loads(x) for x in (output/'events.jsonl').read_text().splitlines()]
    # Candidate usage is not adoption. No post-hoc semantic checker is sent.
    prepared=[e for e in events if e['kind']=='request_prepared']
    deliveries={e['request_id']:e for e in events if e['kind']=='actor_delivery'}
    exposed=[e for e in events if e['kind']=='evaluation_exposure_attempt' and e.get('selected')]
    labels={'schema':'v211-content-mechanism/1','known_exposed_requests':sum(deliveries.get(e['request_id'],{}).get('known',False) for e in exposed),
            'exposures':exposed,'adoption':'not_semantically_assessed_in_this_content_only_diagnostic',
            'local_support':'not_assessed','local_refutation':'not_assessed','causal_benefit':'not_identified',
            'content_freeze_sha256':sha(output/'CONTENT_FREEZE.json') if (output/'CONTENT_FREEZE.json').exists() else None}
    save(output/'MECHANISM_LABELS.json',labels)
    lock=lock_public(output,state)
    rows=[]
    for p in tm['positions']:
        if p.get('source_replay_only'):continue
        entry=state['positions'][p['position_id']]
        reward=_result_reward(output,p['position_id'],entry) if entry['status']=='finished' else None
        status='success' if reward==1 else 'failure' if reward==0 else 'unknown'
        records={k:r for k,r in transport.get('requests',{}).items() if k.startswith(p['position_id']+':')}
        cost={'logical_calls':len(records),'http_attempts':sum(r.get('attempts',0) for r in records.values()),
              'known_input_tokens':sum((r.get('actual_usage') or {}).get('prompt_tokens',0) for r in records.values()),
              'known_output_tokens':sum((r.get('actual_usage') or {}).get('completion_tokens',0) for r in records.values()),
              'unsettled_call_count':sum(r['phase'] not in ('known','known_length') for r in records.values()),
              'unsettled_token_upper':sum(r['input_upper']+r['output_cap'] for r in records.values() if r['phase'] not in ('known','known_length'))}
        phases={e['phase']:e for e in events if e['kind']=='trial_phase' and e['position']==p['position_id']}
        start,end=phases.get('agent-start'),phases.get('agent-end')
        from datetime import datetime
        elapsed=(datetime.fromisoformat(entry['ended_utc'])-datetime.fromisoformat(entry['started_utc'])).total_seconds() if entry.get('ended_utc') and entry.get('started_utc') else None
        rows.append({**p,'result':status,'state':entry,'cost':cost,
             'started_utc':entry.get('started_utc'),'ended_utc':entry.get('ended_utc'),
             'position_wall_seconds_including_queue':elapsed,
             'actor_started_utc':start['utc'] if start else None,'actor_ended_utc':end['utc'] if end else None,
             'actor_wall_seconds':end['monotonic']-start['monotonic'] if start and end else None,
             'requests':records})
    groups={arm:{s:sum(r['arm']==arm and r['result']==s for r in rows) for s in ['success','failure','unknown']} for arm in ['G','GX']}
    costs={}
    for category in ['G','GX','source_reextraction','technical']:
        selected=[]
        for key,record in transport.get('requests',{}).items():
            pos=next((p for p in tm['positions'] if key.startswith(p['position_id']+':')),None)
            cat=('technical' if record['role']=='technical' else 'source_reextraction' if record['role'] in ('reflection','verification') else pos['arm'] if pos else 'unassigned')
            if cat==category:selected.append(record)
        costs[category]={'logical_calls':len(selected),'http_attempts':sum(r.get('attempts',0) for r in selected),
          'known_input_tokens':sum((r.get('actual_usage') or {}).get('prompt_tokens',0) for r in selected),
          'known_output_tokens':sum((r.get('actual_usage') or {}).get('completion_tokens',0) for r in selected),
          'unsettled_call_count':sum(r['phase'] not in ('known','known_length') for r in selected),
          'unsettled_token_upper':sum(r['input_upper']+r['output_cap'] for r in selected if r['phase'] not in ('known','known_length'))}
    source_cost=costs['source_reextraction']; gx_cost=costs['GX']
    costs['GX_plus_new_extraction_known_tokens']=sum(c[k] for c in (source_cost,gx_cost) for k in ('known_input_tokens','known_output_tokens'))
    costs['historical_sunk_source_costs']=tm.get('historical_sunk_source_costs')
    pairs=[]
    for key in sorted({r['pair_key'] for r in rows}):
        by_arm={r['arm']:r for r in rows if r['pair_key']==key};g,x=by_arm['G'],by_arm['GX']
        def bounds(r):return (1,1) if r['result']=='success' else (0,0) if r['result']=='failure' else (0,1)
        gl,gh=bounds(g);xl,xh=bounds(x)
        gt=sum(g['cost'][k] for k in ['known_input_tokens','known_output_tokens']);xt=sum(x['cost'][k] for k in ['known_input_tokens','known_output_tokens'])
        pairs.append({'pair_key':key,'G':g['position_id'],'GX':x['position_id'],
          'success_delta_bounds_GX_minus_G':[xl-gh,xh-gl],
          'recipient_known_token_delta_GX_minus_G':xt-gt,
          'recipient_token_delta_conservative_bounds':[xt-gt-g['cost']['unsettled_token_upper'],xt+x['cost']['unsettled_token_upper']-gt],
          'actor_wall_delta_seconds_GX_minus_G':x['actor_wall_seconds']-g['actor_wall_seconds'] if x['actor_wall_seconds'] is not None and g['actor_wall_seconds'] is not None else None})
    quality_delta=[sum(p['success_delta_bounds_GX_minus_G'][i] for p in pairs) for i in (0,1)]
    report={'utc':utc(),'schema':'v211-content-report/1','groups':groups,'positions':rows,'source_reextraction':state['streams'],
            'paired_comparisons':pairs,'success_delta_bounds_GX_minus_G':quality_delta,
            'budget':manifest['budget'],'costs':costs,'transport':transport,'public_lock':lock,'mechanism':labels,
            'limitations':['12 positions are 3 tasks × 2 paired seeds, not 12 independent learning streams.',
             'Historical developed tasks, fixed old sources, source grade withheld; not complete online v211 or held-out generalization.',
             'Source extraction and failed/unknown recipient costs retained. Historical acquisition costs are sunk and separately identified.',
             'Requested seeds do not guarantee paired deterministic counterfactuals; concurrent wall times include resource interference.',
             'No claim of equal-capability efficiency, timing advantage, or causal adoption.']}
    save(output/'REPORT.json',report)
    (output/'REPORT.zh-CN.md').write_text('# v2.1.1 冻结内容开发诊断\n\n'+json.dumps(groups,ensure_ascii=False,indent=2)+'\n\n完整12接收位置；来源重提炼成本计入。采用未作语义评定，不能把曝光当采用。小样本固定内容诊断，不是完整在线211或等能力效率结果。详见 REPORT.json。\n')

def main():
    p=argparse.ArgumentParser();p.add_argument('--prepare',action='store_true');p.add_argument('--output');p.add_argument('--live',action='store_true');p.add_argument('--synthetic',action='store_true');p.add_argument('--approval');args=p.parse_args()
    plan=HERE/'plans/TASK_MANIFEST_content.json'
    if args.prepare:
        if (HERE/"FREEZE.json").exists() or (HERE/"LIVE_START_CLAIM.json").exists():
            raise SystemExit("Frozen or claimed package: preparation cannot overwrite inputs")
        tm=make_plan(HERE.parent/'continuous_memory_executor_v2_1_live4',Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/continuous-memory-v2-live4/campaign01'))
        save(plan,tm);save(HERE/'plans/CONTENT_EXECUTION.json',execution_manifest(tm));print(json.dumps(tm['counts']));return
    if not args.output or args.live==args.synthetic:p.error('provide --output and exactly one of --live/--synthetic')
    tm=json.loads(plan.read_text());manifest=execution_manifest(tm);output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    with (output/'RUN.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.live:
            transport,runner=build_live(output,manifest,plan,approval_path=args.approval,containers=4)
            # Generic is inserted identically by Context at each recipient request.
        else:
            from .tests_support import default_profiles
            transport,runner=build_synthetic(output,manifest,default_profiles(tm))
        c=ContentCoordinator(output,manifest,transport,runner,containers=4,synthetic=args.synthetic)
        asyncio.run(c.execute_bounded())
        print(json.dumps({'complete':c.state['complete'],'fatal':c.ctx.fatal,'terminal':c.state['terminal_positions']}))
        if not c.state['complete']:raise SystemExit(1)

if __name__=='__main__':main()

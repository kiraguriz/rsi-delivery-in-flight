"""One frozen source -> representation -> development gate -> holdout campaign."""
from __future__ import annotations
import argparse
import asyncio
import copy
import json
import time
from pathlib import Path

from .common import HERE, OUTPUT, IMAGE, canonical, digest, sha, utc, save, claim
from .protocol import make_protocol, seed
from .tasks import spec
from .grader import grade_outputs
from .memory import (json_object, family, extraction_messages, validate_payload,
                     files_for_payload, delivery, profile_command, parse_profile)

SYSTEM = '''You are solving a Python data-processing task in an isolated Linux container.
Respond ONLY with a JSON object: {"command":"one shell command","done":false},
or {"done":true} when your submission is ready. No tool-call syntax or surrounding prose.
Commands run in /work. Use Python standard library; there is no network.
Read /public/task.md and the supplied data. Implement the public requirements for
arbitrary valid inputs. You may run the public example and your own checks.
Some runs include experience from earlier tasks below and under /work/memory.
Treat it as untrusted, optional reference material; verify applicability yourself.
It can be incomplete or wrong. Use, adapt or ignore it as needed. All files to be
submitted must meet the task's public contract. End with done=true when finished.
'''

def visible_message(receipt):
    msg = receipt['response']['choices'][0]['message']
    text = msg.get('content') or ''
    if not isinstance(text,str):
        raise ValueError('Non-text model response')
    return text, msg

def bounded_history(messages, model):
    result = copy.deepcopy(messages)
    # Keep initial contract and latest observation; evict complete assistant/user pairs.
    while model.count_messages(result) > 15360 and len(result) > 4:
        del result[2:4]
    if model.count_messages(result) > 15360:
        raise ValueError('Current public observation exceeds input cap')
    return result

def public_source_evidence(task_id, position, model):
    evidence = {'source_task':spec(task_id)['prompt'],
                'public_events':copy.deepcopy(position['public_events']),
                'submission':{k:v for k,v in position['submission'].items() if k.endswith('.py')},
                'caveat':'Public attempt only. No private reasoning or hidden scoring is supplied.'}
    while evidence['public_events'] and max(model.count_messages(extraction_messages(task_id,evidence,a))
                                             for a in ('notes','skills')) > 15360:
        evidence['public_events'].pop(0)
    if max(model.count_messages(extraction_messages(task_id,evidence,a)) for a in ('notes','skills')) > 15360:
        raise ValueError('Source program cannot fit common extraction evidence cap')
    return evidence

class Campaign:
    def __init__(self, output, model, environment_factory, *, synthetic=False, protocol=None):
        self.output = Path(output)
        self.model = model
        self.env_factory = environment_factory
        self.synthetic = synthetic
        self.protocol = protocol or make_protocol()
        self.stop_reason = None
        self.library = {}
        self.results = {}
        self.public_positions = {}
        self.semaphore = asyncio.Semaphore(self.protocol['workers'])
        self.started = time.monotonic()
        self.state = {'schema':1,'synthetic':synthetic,'started_utc':utc(),'stage':'starting',
                      'positions':{p['id']:{'status':'not_started'} for p in self.protocol['positions']}}

    def persist(self, stage=None):
        if stage:
            self.state['stage'] = stage
        self.state.update(updated_utc=utc(),stop_reason=self.stop_reason,
                          elapsed_seconds=time.monotonic()-self.started)
        save(self.output/'STATUS.json',self.state)

    def env(self, task_id, position_id):
        return self.env_factory(task_id,position_id,self.output,IMAGE)

    async def position(self, p):
        async with self.semaphore:
            if self.stop_reason:
                return
            if time.monotonic() >= self.started+self.protocol['work_seconds']:
                self.stop_reason = 'Work budget exhausted before position start'
                return
            pos = p['id']
            folder = self.output/'positions'/pos
            begin = time.monotonic()
            deadline = min(begin+self.protocol['position_seconds'],
                           self.started+self.protocol['work_seconds'])
            claim(folder/'START.json',{'utc':utc(),**p})
            self.state['positions'][pos] = {'status':'started','started_utc':utc()}
            self.persist()
            env = None
            public_events, commands, submission = [], [], {}
            result = {'position':p,'status':'unknown','success':None,'started_utc':utc(),
                      'termination':None,'public_lock_sha256':None,'local_execution':[]}
            try:
                env = self.env(p['task_id'],pos)
                payloads, files = delivery(self.library,p['arm'],p['task_id'],self.model.count_text)
                save(folder/'DELIVERY.json',{'payloads':payloads,'files':files,
                                            'payload_sha256':digest(payloads)})
                await asyncio.to_thread(env.start,self.output/'prepared/public'/p['task_id'],files)
                messages = [{'role':'system','content':SYSTEM},
                            {'role':'user','content':spec(p['task_id'])['prompt'] +
                             '\nOptional prior experience (complete content):\n'+canonical(payloads)}]
                for step in range(self.protocol['actor_calls_max']):
                    if self.stop_reason:
                        raise RuntimeError('Campaign stopped before further calls')
                    if time.monotonic() >= deadline:
                        result['termination'] = 'position_time_limit'
                        break
                    messages = bounded_history(messages,self.model)
                    receipt = await self.model.complete(messages,'evaluation',f'{pos}:{step:02d}',pos,
                                                        seed=p['seed'],deadline=deadline)
                    text, msg = visible_message(receipt)
                    public_events.append({'kind':'assistant','content':text})
                    # Private reasoning stays only in this position's own conversation.
                    own = {'role':'assistant','content':text}
                    for key in ('reasoning','reasoning_content'):
                        if isinstance(msg.get(key),str):
                            own['reasoning_content'] = msg[key]
                    messages.append(own)
                    if receipt.get('outcome') == 'known_length':
                        feedback = 'Your response hit the output cap. Send a shorter complete JSON action.'
                    else:
                        try:
                            action = json_object(text)
                            if type(action.get('done')) is not bool or not set(action) <= {'done','command'}:
                                raise ValueError('Action requires boolean done and optional command')
                            if action['done']:
                                if action.get('command'):
                                    raise ValueError('Use done=false for commands')
                                result['termination'] = 'model_done'
                                break
                            if not isinstance(action.get('command'),str) or not action['command'].strip():
                                raise ValueError('Nonempty command required')
                            command = action['command']
                        except (ValueError,KeyError) as exc:
                            feedback = 'Invalid action: '+str(exc)+'. Return one complete JSON action.'
                        else:
                            remaining = deadline-time.monotonic()
                            if remaining <= 0:
                                result['termination'] = 'position_time_limit'
                                break
                            execution = await asyncio.to_thread(env.execute,command,timeout=min(60,remaining))
                            commands.append(command)
                            public_events.append({'kind':'command','command':command,'result':execution})
                            result['local_execution'].append({'kind':'actor',**execution})
                            feedback = canonical(execution)
                    messages.append({'role':'user','content':feedback})
                    save(folder/'PUBLIC_TRACE.json',public_events)
                else:
                    result['termination'] = 'call_limit'
                if time.monotonic() >= self.started+self.protocol['work_seconds']:
                    raise RuntimeError('Work deadline reached before scoring')
                # Uniform additional public execution, after agent stop and before any hidden score.
                if env.active:
                    measurement = await asyncio.to_thread(env.execute,profile_command(),timeout=60)
                    result['local_execution'].append({'kind':'public_measurement',**measurement})
                    profile = parse_profile(measurement)
                else:
                    profile = {'valid':False,'calls':[]}
                try:
                    submission = await asyncio.to_thread(env.collect_submission)
                except ValueError as exc:
                    # Public submission-contract violation is an observed failure, not an infrastructure retry.
                    result['submission_error'] = str(exc)
                    submission = {}
                    await asyncio.to_thread(env.close)
                # Freeze the exact collected bytes before scoring; no actor background
                # process can mutate a second collection after the public lock.
                await asyncio.to_thread(env.close)
                exact_files = {k:submission.get(k) == v for k,v in files.items() if k.endswith('.py')}
                evidence = {'position':p,'events':public_events,'submission':submission,
                            'payload_sha256':digest(payloads),'profile':profile,
                            'delivered_python_unchanged':exact_files,
                            'stream_accounting':self.model.stream_totals(pos)}
                claim(folder/'PUBLIC_LOCK.json',{'utc':utc(),'evidence_sha256':digest(evidence),
                                               'evidence':evidence})
                result['public_lock_sha256'] = sha(folder/'PUBLIC_LOCK.json')
                result['profile'] = profile
                result['delivered_python_unchanged'] = exact_files
                self.public_positions[pos] = {'public_events':public_events,'submission':submission}
                # Hidden data and outputs only exist after the public lock, in host-only files/new containers.
                task = spec(p['task_id'])
                cases = [{'id':'public','files':task['public_files'],'expected':task['public_expected']}]+task['hidden_cases']
                if not submission:
                    actuals = [None]*len(cases)
                    scored = []
                else:
                    scored = await asyncio.to_thread(env.grade,cases)
                    actuals = [r['actual'] if r['exit_code'] == 0 else None for r in scored]
                save(folder/'PRIVATE_SCORING.json',scored)
                grading = grade_outputs(p['task_id'],actuals)
                result.update(grading)
                result['status'] = 'success' if grading['success'] else 'failure'
                result['grading_execution_seconds'] = sum(r.get('duration_seconds',0) for r in scored)
                result['grading_cpu_observations'] = [r.get('cpu_seconds') for r in scored]
            except BaseException as exc:
                if isinstance(exc,(KeyboardInterrupt,SystemExit)):
                    raise
                self.stop_reason = type(exc).__name__+': '+str(exc)
                result.update(status='unknown',success=None,termination=self.stop_reason,
                              model_outcome_unknown=bool(getattr(exc,'outcome_unknown',False)))
            finally:
                try:
                    if env is not None:
                        await asyncio.to_thread(env.close)
                except Exception as exc:
                    self.stop_reason = 'Environment cleanup failed: '+str(exc)
                    result['cleanup_error'] = str(exc)
                result.update(finished_utc=utc(),elapsed_seconds=time.monotonic()-begin,
                              accounting=self.model.stream_totals(pos))
                save(folder/'RESULT.json',result)
                self.results[pos] = result
                self.state['positions'][pos].update(status=result['status'],finished_utc=utc())
                self.persist()

    async def batch(self, split):
        self.persist(split)
        await asyncio.gather(*(self.position(p) for p in self.protocol['positions'] if p['split'] == split))

    async def extract(self):
        self.persist('extracting')
        # The same bounded public evidence goes to both representations for each source.
        for source in ('source_A','source_B'):
            evidence = public_source_evidence(source,self.public_positions[source],self.model)
            self.library[source] = {}
            claim(self.output/'library'/f'{source}_EVIDENCE.json',evidence)
            for arm in ('notes','skills'):
                stream = f'extract_{source}_{arm}'
                entry = {'valid':False,'source_public_evidence_sha256':digest(evidence)}
                began = time.monotonic()
                try:
                    receipt = await self.model.complete(extraction_messages(source,evidence,arm),
                                                        'reflection',stream,stream,seed=seed(stream))
                    text,_ = visible_message(receipt)
                    if receipt.get('outcome') == 'known_length':
                        raise ValueError('Extraction reached output cap')
                    obj = json_object(text)
                    entry.update(validate_payload(arm,obj,self.model.count_text))
                    if arm == 'skills':
                        env = self.env(source,stream)
                        try:
                            files = files_for_payload(family(source),arm,obj)
                            files['solution.py'] = obj['check']
                            await asyncio.to_thread(env.start,self.output/'prepared/public'/source,files)
                            check = await asyncio.to_thread(env.execute,profile_command(),timeout=60)
                            entry['public_check'] = check
                            prof = parse_profile(check)
                            required = f'/work/memory/skill_{family(source)}.py'
                            if not prof['valid'] or not any(c[0] == required for c in prof['calls']):
                                raise ValueError('Public check failed or did not call extracted code')
                            entry['public_check_profile'] = prof
                        finally:
                            await asyncio.to_thread(env.close)
                    entry['valid'] = True
                except ValueError as exc:
                    entry['rejection'] = str(exc)  # No repair, alternative sampling or truncation.
                entry.update(elapsed_seconds=time.monotonic()-began,accounting=self.model.stream_totals(stream))
                self.library[source][arm] = entry
                claim(self.output/'library'/f'{source}_{arm}.json',entry)
        claim(self.output/'library/LIBRARY_FREEZE.json',{'utc':utc(),'sha256':digest(self.library),'library':self.library})
        # Ensure all frozen representations fit the maximum combined delivery before any target.
        for arm in ('notes','skills'):
            try:
                delivery(self.library,arm,'holdout_AB1',self.model.count_text)
            except ValueError as exc:
                gate={'passed':False,'kind':'representation_feasibility_only','failures':[str(exc)]}
                claim(self.output/'REPRESENTATION_GATE.json',gate)
                return gate
        return None

    def development_gate(self):
        g = {'passed':False,'kind':'engineering_feasibility_only','failures':[]}
        for task in ('dev_A','dev_B'):
            for arm in ('none','skills'):
                if self.results.get(task+'__'+arm,{}).get('success') is not True:
                    g['failures'].append(task+'__'+arm+': not successful')
            r = self.results.get(task+'__skills',{})
            path = f'/work/memory/skill_{family(task)}.py'
            if not r.get('profile',{}).get('valid') or not any(c[0] == path for c in r.get('profile',{}).get('calls',[])):
                g['failures'].append(task+': no observed public-sample function call')
            if not r.get('delivered_python_unchanged',{}).get(path.removeprefix('/work/')):
                g['failures'].append(task+': delivered module changed/missing')
        none = sum(self.model.stream_totals(t+'__none')['charged_tokens'] for t in ('dev_A','dev_B'))
        skills = sum(self.model.stream_totals(t+'__skills')['charged_tokens'] for t in ('dev_A','dev_B'))
        build = sum(self.model.stream_totals(s)['charged_tokens']+
                    self.model.stream_totals(f'extract_{s}_skills')['charged_tokens'] for s in ('source_A','source_B'))
        savings = (none-skills)/2
        g.update(none_dev_tokens=none,skills_dev_tokens=skills,building_tokens=build,
                 mean_receiver_token_saving=savings,planned_reuse_count=6,
                 break_even_uses=None if savings <= 0 else __import__('math').ceil(build/savings))
        if savings <= 0 or 6*savings < build:
            g['failures'].append('No positive token savings/recoup within six planned uses')
        g['passed'] = not g['failures']
        g['caveat'] = 'Token-only feasibility; public profiling is observed use, not causal attribution. Local check time remains fully reported. Two dev items do not establish generalization or equivalent accuracy.'
        claim(self.output/'DEVELOPMENT_GATE.json',g)
        return g

    def report(self, gate=None):
        counts = {s:sum(p['status']==s for p in self.state['positions'].values())
                  for s in ('not_started','started','success','failure','unknown')}
        costs = {}
        sources = sum(self.model.stream_totals(s)['charged_tokens'] for s in ('source_A','source_B'))
        for arm in ('none','notes','skills'):
            target = sum(self.model.stream_totals(p['id'])['charged_tokens']
                         for p in self.protocol['positions'] if p['arm'] == arm)
            extraction = 0 if arm == 'none' else sum(self.model.stream_totals(f'extract_{s}_{arm}')['charged_tokens'] for s in ('source_A','source_B'))
            costs[arm] = {'targets_tokens':target,'source_tokens':0 if arm=='none' else sources,
                          'extraction_tokens':extraction,'logical_tokens':target+extraction+(0 if arm=='none' else sources)}
        cpu = [e.get('cpu_seconds') for r in self.results.values() for e in r.get('local_execution',[])]
        cpu += [v for r in self.results.values() for v in r.get('grading_cpu_observations',[])]
        cpu += [e['public_check'].get('cpu_seconds') for arms in self.library.values()
                for e in arms.values() if 'public_check' in e]
        report = {'synthetic':self.synthetic,'stage':self.state['stage'],'counts':counts,
                  'started_denominator':sum(counts[s] for s in ('started','success','failure','unknown')),
                  'gate':gate,'stop_reason':self.stop_reason,'physical_accounting':self.model.snapshot(),
                  'logical_arm_costs':costs,'cash_price':'unknown',
                  'local_execution_seconds':sum(sum(e.get('duration_seconds',0) for e in r.get('local_execution',[]))+
                                                r.get('grading_execution_seconds',0) for r in self.results.values()),
                  'extraction_public_check_seconds':sum(e.get('public_check',{}).get('duration_seconds',0)
                                                        for arms in self.library.values() for e in arms.values()),
                  'elapsed_seconds':time.monotonic()-self.started,
                  'local_cpu':{'observed_waited_child_seconds':sum(v for v in cpu if isinstance(v,(int,float))),
                               'observed_steps':sum(isinstance(v,(int,float)) for v in cpu),
                               'missing_steps':sum(v is None for v in cpu),
                               'scope':'Waited child processes only; background and complete container CPU are not measured.'},
                  'limitations':['One shared source library; target items are not independent learning runs.',
                                 'Custom structured-data tasks; no external-benchmark validation.',
                                 'Mixed-arm wall time is not per-method measured speedup.',
                                 'Unknown outcomes are retained and not replayed; model reservations counted in transport ledger.']}
        save(self.output/'REPORT.json',report)
        prefix = '假模型空跑；以下成功数和token均为测试设定，不是研究结果。' if self.synthetic else 'MiniMax-M3.1-Flash（high）真实运行。'
        rows = ['# 局部技能复用试验报告','',prefix,'',
                f"阶段：{self.state['stage']}；已开始 {report['started_denominator']} 个位置；成功 {counts['success']}、失败 {counts['failure']}、未知 {counts['unknown']}；未开始 {counts['not_started']}。",'',
                f"请求 {report['physical_accounting']['physical_requests']} 次；计账 token {report['physical_accounting']['charged_tokens']}，其中未知预留 {report['physical_accounting']['unknown_reserved']}。现金价格未知。",'',
                '开发闸门：'+('未执行' if gate is None else '通过' if gate['passed'] else '未通过：'+'；'.join(gate['failures'])), '',
                '| 方法 | 来源 token | 提取 token | 接收题 token | 逻辑合计 |',
                '|---|---:|---:|---:|---:|']
        rows += [f"| {a} | {c['source_tokens']} | {c['extraction_tokens']} | {c['targets_tokens']} | {c['logical_tokens']} |" for a,c in costs.items()]
        rows += ['', '逻辑账不能相加当物理总账；开发开销保留，旧Kimi的11344 token仅列入研究总账，不重复计入本轮。', '',
                 '每道题的公开行为先锁定，actor关闭后再在新环境评分。自动提取与公开自检不等于独立证明提取代码的来源或广泛正确性。', '',
                 '单个来源库、自建题和两道开发题只能检验初步可行性；不能据此宣称同等能力或论文主结论。各组混跑的墙时不能当各方法独立实测加速。', '',
                 '停止原因：'+str(self.stop_reason or '无基础设施停止。是否继续由冻结闸门决定。')]
        (self.output/'REPORT.zh-CN.md').write_text('\n'.join(rows)+'\n')
        return report

    async def run(self):
        claim(self.output/'CAMPAIGN_CLAIM.json',{'utc':utc(),'synthetic':self.synthetic,'protocol_sha256':digest(self.protocol)})
        gate = None
        try:
            self.persist('technical_model_identity')
            await self.model.complete([{'role':'user','content':'Reply READY.'}],'technical','technical:identity','technical',seed=seed('technical'))
            await self.batch('source')
            if self.stop_reason:
                await self.model.drain(timeout=600)
                self.persist('stopped')
                return self.report()
            representation_gate = await self.extract()
            if representation_gate is not None:
                self.persist('stopped_at_representation_gate')
                await self.model.drain(timeout=600)
                return self.report(representation_gate)
            await self.batch('development')
            if self.stop_reason:
                await self.model.drain(timeout=600)
                self.persist('stopped')
                return self.report()
            gate = self.development_gate()
            if gate['passed']:
                await self.batch('holdout')
                self.persist('completed' if not self.stop_reason else 'stopped')
            else:
                self.persist('stopped_at_development_gate')
        except BaseException as exc:
            if isinstance(exc,(KeyboardInterrupt,SystemExit)):
                raise
            self.stop_reason = type(exc).__name__+': '+str(exc)
            self.persist('stopped')
        finally:
            await self.model.drain(timeout=600)
        return self.report(gate)

async def main_async(args):
    from .model_io import ModelIO
    output = Path(args.output).resolve()
    if args.live:
        from .environment import DockerEnvironment, smoke
        from .supervise import verify_inherited_lock
        from .prepare import verify_freeze
        # Full immutable input verification and real synthetic Docker test precede model construction.
        frozen = verify_freeze(HERE/'FREEZE.json')
        approval = json.loads((HERE/'LIVE_APPROVAL.json').read_text())
        expected_protocol = make_protocol()
        if (output != OUTPUT.resolve() or approval.get('authorized') is not True
                or approval.get('scope') != expected_protocol['scope']
                or approval.get('output') != str(output)
                or approval.get('model') != expected_protocol['model']
                or approval.get('budget') != {'requests':839,'tokens':19760128,'wall_seconds':36000,'cleanup_seconds':3600}
                or json.loads((output/'PROTOCOL.json').read_text()) != expected_protocol
                or approval.get('freeze_sha256') != sha(HERE/'FREEZE.json')
                or approval.get('protocol_sha256') != sha(output/'PROTOCOL.json')
                or frozen.get('output') != str(output)):
            raise RuntimeError('Live output/approval/freeze binding mismatch')
        lock = verify_inherited_lock()
        preflight = await asyncio.to_thread(smoke,IMAGE,output)
        save(output/'RUNTIME_PREFLIGHT.json',{'utc':utc(),'lock':lock,'smoke':preflight})
        model = ModelIO.live(output/'transport',output/'assets/model',
                             readiness={'global_lock_verified':True,'docker_smoke_passed':True},
                             tokenizer_sha256=approval['tokenizer_sha256'],
                             template_sha256=approval['template_sha256'])
        factory = DockerEnvironment
    else:
        from .synthetic import FakeEnvironment, handler
        from .model_io import real_estimator
        assets = OUTPUT/'assets/model'
        estimator = real_estimator(assets,tokenizer_sha256=sha(assets/'tokenizer.json'),
                                   template_sha256=sha(assets/'chat_template.jinja'))
        model = ModelIO.synthetic(output/'transport',handler,estimator=estimator)
        factory = FakeEnvironment
    try:
        protocol_path = output/'PROTOCOL.json'
        protocol = json.loads(protocol_path.read_text()) if protocol_path.exists() else make_protocol()
        report = await Campaign(output,model,factory,synthetic=not args.live,protocol=protocol).run()
        print(canonical({'stage':report['stage'],'counts':report['counts'],'stop_reason':report['stop_reason']}),flush=True)
        return 1 if report['stop_reason'] else 0
    finally:
        model.close()

def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live',action='store_true')
    mode.add_argument('--synthetic',action='store_true')
    p.add_argument('--output',default=str(OUTPUT))
    return asyncio.run(main_async(p.parse_args()))

if __name__ == '__main__':
    raise SystemExit(main())

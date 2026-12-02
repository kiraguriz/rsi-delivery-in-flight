"""Sole VM lifecycle owner; activates only after all legacy owners release both gates."""
from __future__ import annotations
import argparse
import asyncio
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
from .common import ROOT,HERE,RUNTIME,GLOBAL_LOCK,PYTHON,save,claim,sha,utc,verify_files
from .resources import Resources
from .ledger import Ledger
from .broker import BrokerServer

DOCKER='/opt/homebrew/bin/docker';COLIMA='/opt/homebrew/bin/colima'
ENV={'LIMA_HOME':'/Volumes/Apple/ResearchRuntime/tb2-lima',
     'DOCKER_CONFIG':'/Volumes/Apple/ResearchRuntime/terminal-bench-v1/docker-config',
     'DOCKER_CONTEXT':'colima-tb2','DOCKER_DEFAULT_PLATFORM':'linux/amd64','PYTHONDONTWRITEBYTECODE':'1',
     'PATH':'/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}

def command(argv,timeout=60):
    p=subprocess.run(argv,capture_output=True,text=True,timeout=timeout,env={**os.environ,**ENV})
    return {'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}

def stopped_status(result):
    if result['returncode']!=1:return False
    expected=r'colima(?: \[profile=tb2\])? is not running'
    for line in (result['stdout']+'\n'+result['stderr']).splitlines():
        line=line.strip()
        if re.fullmatch(expected,line):return True
        msg=re.search(r'(?:^|\s)msg="([^"]*)"(?:\s|$)',line)
        if msg and re.fullmatch(expected,msg.group(1)):return True
    return False

def handoff_delay(acquired_at,now):
    return max(0.,60.-(now-acquired_at))

def inventory():
    p=command([DOCKER,'--context','colima-tb2','ps','-a','--format','{{json .}}'])
    if p['returncode']:raise RuntimeError('Cannot inspect VM container ownership')
    return [json.loads(x) for x in p['stdout'].splitlines() if x]

def validate_config(path):
    cfg=json.loads(Path(path).read_text())
    if cfg.get('authorized') is not True or cfg.get('scope')!='shared_nrp_activation_once':raise RuntimeError('Exact activation authorization required')
    freeze=Path(cfg['freeze_path'])
    if sha(freeze)!=cfg['freeze_sha256']:raise RuntimeError('Coordinator freeze binding changed')
    verify_files(json.loads(freeze.read_text())['files'])
    if not cfg.get('confirmation',{}).get('user_message'):raise RuntimeError('Missing activation instruction')
    return cfg

def validate_run(path,cfg):
    path=Path(path).resolve()
    if cfg.get('allowed_approvals',{}).get(str(path))!=sha(path):raise RuntimeError('Approval not in trusted enrollment registry')
    a=json.loads(Path(path).read_text());route=a.get('route')
    if a.get('authorized') is not True or route not in ('codex','opus') or a.get('scope')!='shared_'+route+'_run_once':
        raise RuntimeError('Run needs route-specific new approval')
    if a.get('session_id')!=cfg['session_id'] or a.get('socket')!=cfg['socket'] or a.get('resources_db')!=cfg['resources_db']:
        raise RuntimeError('Run not bound to this shared coordinator')
    if not a.get('confirmation',{}).get('user_message') or not re.fullmatch('[a-z0-9_-]{1,80}',a.get('run_id','')):
        raise RuntimeError('Missing concrete run authorization/identity')
    verify_files(a['files'])
    b=a['budget']
    if not all(type(b.get(k)) is int and b[k]>0 for k in ('requests','input_tokens','output_tokens','wall_seconds')):
        raise RuntimeError('Request/token/time budgets must be explicit')
    if b['wall_seconds']>86400:raise RuntimeError('Run wall budget exceeds one day')
    if not isinstance(a.get('connection_nonce'),str) or len(a['connection_nonce'])<32:raise RuntimeError('Missing private run credential')
    output=Path(a['output']).resolve()
    if (not output.is_relative_to(RUNTIME.parent) or output==RUNTIME.parent
            or output.is_relative_to(RUNTIME) or RUNTIME.is_relative_to(output)):
        raise RuntimeError('Unexpected experiment output')
    if (output/'COORDINATED_START.json').exists() or (output/'CAMPAIGN_CLAIM.json').exists():raise RuntimeError('Run already started; no replay')
    return a

def terminate(process):
    if process.poll() is not None:return
    try:os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:return
    try:process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        try:os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:return
        process.wait(timeout=10)

class Manager:
    def __init__(self,config_path):
        self.path=Path(config_path);self.cfg=validate_config(self.path)
        self.runtime=Path(self.cfg['runtime']);self.runtime.mkdir(parents=True,exist_ok=True);self.runtime.chmod(0o700)
        self.resources=Resources(self.cfg['resources_db'],self.cfg['session_id'])
        self.ledger=Ledger(self.runtime/'requests.sqlite')
        self.children={};self.pending_finish=set();self.stopping=False;self.started_vm=False;self.broker=None;self.sender=None
        self.status={'started_utc':utc(),'stage':'waiting_for_legacy_owner','runs':{},'model_requests_sent_by_preflight':0}
    def persist(self,stage=None):
        if stage:self.status['stage']=stage
        self.status.update(updated_utc=utc(),request_resources=self.ledger.snapshot()['resources'],
                           historical_unknown=self.ledger.snapshot()['historical_unknown'],containers=self.resources.snapshot())
        save(self.runtime/'STATUS.json',self.status)
    async def handoff_cooldown(self,acquired_at):
        # A legacy owner's recent KNOWN output is absent from the new ledger.
        # One full window under the exclusive request gate prevents double allocation.
        while not self.stopping:
            delay=handoff_delay(acquired_at,time.monotonic())
            if delay<=0:return
            self.persist('handoff_output_window_cooldown')
            await asyncio.sleep(min(2,delay))
    def register(self,path,lock_fd):
        a=validate_run(path,self.cfg);run=a['run_id'];b=a['budget']
        self.ledger.register_run(run,a['route'],max_requests=b['requests'],max_input_tokens=b['input_tokens'],
            max_output_tokens=b['output_tokens'],input_cap=a['input_cap'],output_cap=a['output_cap'],
            nonce_sha256=hashlib.sha256(a['connection_nonce'].encode()).hexdigest())
        resource_registered=False
        try:
            self.ledger.activate_run(run);self.resources.register(run,a['route']);resource_registered=True
            claim(Path(a['output'])/'COORDINATED_START.json',{'utc':utc(),'run_id':run,'approval_sha256':sha(path),
                'session_id':self.cfg['session_id'],'request_cap':4})
            env={**os.environ,**ENV,'SHARED_NRP_RUN_ID':run,'SHARED_NRP_SESSION':self.cfg['session_id'],
                 'SKILL_SHARING_LOCK_FD':str(lock_fd)}
            argv=[str(PYTHON),'-B','-m','shared_nrp_v1.'+a['route']+'_adapter','--approval',str(Path(path).resolve())]
            with (Path(a['output'])/'controller.log').open('a') as log:
                p=subprocess.Popen(argv,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                   start_new_session=True,pass_fds=(lock_fd,))
        except BaseException:
            if resource_registered:self.resources.finish(run)
            self.ledger.finish_run(run)
            self.status['runs'][run]={'state':'registration_failed_no_replay'}
            raise
        self.children[run]={'process':p,'approval':a,'start':time.monotonic(),'path':str(path)}
        self.status['runs'][run]={'pid':p.pid,'route':a['route'],'output':a['output'],'state':'running'}
        self.persist('running')
    def cleanup_run(self,run):
        for row in inventory():
            lease=self.resources.recognize(row)
            if lease and lease['run_id']==run:
                p=command([DOCKER,'--context','colima-tb2','rm','-f',row['ID']])
                if p['returncode']:raise RuntimeError('Failed to clean a registered container')
        rows=inventory()
        for lease in list(self.resources.snapshot()['leases']):
            if lease['run_id']==run:
                if any((self.resources.recognize(r) or {}).get('id')==lease['id'] for r in rows):
                    raise RuntimeError('Live container still owns lease')
                self.resources.release(lease['id'])
        self.resources.finish(run)
        try:self.ledger.finish_run(run)
        except Exception:
            # Broker continues to settle dispatched calls after a client exits.
            self.status['runs'].setdefault(run,{})['awaiting_broker_settlement']=True
            self.pending_finish.add(run)
    async def run(self):
        os.environ.update(ENV)
        loop=asyncio.get_running_loop()
        for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,setattr,self,'stopping',True)
        with GLOBAL_LOCK.open('a') as lock:
            held=False
            try:
                while not self.stopping:
                    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);held=True;break
                    except BlockingIOError:self.persist();await asyncio.sleep(2)
                if not held:return 1
                self.cfg=validate_config(self.path)
                legacy=Path(self.cfg['legacy_exit_receipt'])
                if not legacy.is_file() or not json.loads(legacy.read_text()).get('finished_utc'):
                    raise RuntimeError('Current Opus round has not produced an exit receipt')
                # First acquire the legacy NRP gate; constructor makes no remote request.
                from continuous_memory_executor_v2_1_1.transport import NRPSender,TransportStopped
                while not self.stopping:
                    try:self.sender=NRPSender();request_gate_acquired_at=time.monotonic();break
                    except TransportStopped:self.persist('waiting_for_legacy_request_gate');await asyncio.sleep(2)
                if self.stopping:return 1
                status=await asyncio.to_thread(command,[COLIMA,'status','--profile','tb2'])
                if not stopped_status(status):raise RuntimeError('VM is running or status is uncertain; preserve it')
                from skill_sharing_v1.supervise import validate_profile
                validate_profile()
                self.started_vm=True
                start=await asyncio.to_thread(command,[COLIMA,'start','--profile','tb2'],900)
                if start['returncode']:raise RuntimeError('VM startup failed')
                if await asyncio.to_thread(inventory):raise RuntimeError('Unregistered preexisting containers preserved')
                self.persist('runtime_preflight')
                from .environment import smoke
                from skill_sharing_v1.common import IMAGE
                preflight=await asyncio.to_thread(smoke,self.resources,self.runtime,IMAGE)
                save(self.runtime/'RUNTIME_PREFLIGHT.json',{'utc':utc(),**preflight})
                await self.handoff_cooldown(request_gate_acquired_at)
                if self.stopping:return 1
                external=json.loads(Path(self.cfg['external_unknown_manifest']).read_text())
                if sha(external['source_path'])!=external['source_sha256']:raise RuntimeError('Legacy unknown evidence changed; reconcile before enabling')
                for row in external['requests']:
                    self.ledger.import_external_unknown(row['request_id'],'opus',row['input_tokens'],row['output_cap'],external['source_sha256'])
                from skill_sharing_v1.model_io import ModelIO
                estimator=ModelIO.estimator(Path(self.cfg['model_assets']))
                self.broker=BrokerServer(self.cfg['socket'],sender=self.sender,estimator=estimator,ledger=self.ledger)
                await self.broker.start()
                save(self.runtime/'ENABLED.json',{'utc':utc(),'session_id':self.cfg['session_id'],'global_request_cap':8,
                    'route_caps':{'codex':4,'opus':4},'legacy_unknown':self.ledger.snapshot()['historical_unknown'],
                    'vm_preflight_passed':True,'freeze_sha256':self.cfg['freeze_sha256']})
                self.persist('enabled')
                for approval in self.cfg['initial_approvals']:self.register(approval,lock.fileno())
                seen=set()
                idle_since=None
                while not self.stopping:
                    for run in list(self.pending_finish):
                        try:self.ledger.finish_run(run)
                        except Exception:continue
                        self.pending_finish.remove(run)
                        self.status['runs'][run]['awaiting_broker_settlement']=False
                    for path in sorted((self.runtime/'inbox').glob('*.json')):
                        if str(path) in seen:continue
                        try:
                            from .registration import verify_packet
                            enrolled=verify_packet(path,self.cfg)
                            candidate=json.loads(Path(enrolled['approval_path']).read_text())
                            if any(r['route']==candidate.get('route') and r['state']=='active' for r in self.ledger.snapshot()['runs']):
                                continue  # Queue a future run without consuming its immutable ID.
                            seen.add(str(path))
                            self.cfg['allowed_approvals'][enrolled['approval_path']]=enrolled['approval_sha256']
                            self.register(enrolled['approval_path'],lock.fileno())
                            save(path.with_suffix('.result'),{'accepted':True,'utc':utc()})
                        except Exception as exc:
                            seen.add(str(path));save(path.with_suffix('.result'),{'accepted':False,'error':str(exc),'utc':utc()})
                    for run,child in list(self.children.items()):
                        p=child['process']
                        if p.poll() is None and time.monotonic()-child['start']>child['approval']['budget']['wall_seconds']+600:
                            await asyncio.to_thread(terminate,p)
                        if p.poll() is not None:
                            self.status['runs'][run].update(state='finished' if p.returncode==0 else 'stopped_requires_review',exit_code=p.returncode)
                            await asyncio.to_thread(self.cleanup_run,run)
                            del self.children[run]
                    rows=await asyncio.to_thread(inventory)
                    if any(self.resources.recognize(r) is None for r in rows):raise RuntimeError('Foreign container detected; preserve it and stop only our clients')
                    self.persist('running' if self.children else 'enabled_idle')
                    if not self.children:
                        idle_since=idle_since or time.monotonic()
                        if time.monotonic()-idle_since>10:break
                    else:idle_since=None
                    await asyncio.sleep(2)
                return 0
            except BaseException as exc:
                self.status['error']=type(exc).__name__+': '+str(exc)
                self.persist('stopped_requires_review')
                return 1
            finally:
                for child in self.children.values():await asyncio.to_thread(terminate,child['process'])
                # Accepted remote work is drained before releasing the sole request gate.
                try:
                    if self.broker is not None:await self.broker.close(drain=True)
                    elif self.sender is not None:self.sender.close()
                except Exception as exc:
                    self.status['cleanup_error']='Broker close failed: '+str(exc)
                    pending=getattr(self.broker,'_background',set())
                    while pending:
                        _,pending=await asyncio.wait(tuple(pending),timeout=30)
                        if pending:
                            self.status['gate_retained_for_pending_http']=True
                            self.persist('draining_before_gate_release')
                    for row in self.ledger.snapshot()['requests']:
                        if row['phase']=='dispatched':self.ledger.mark_unknown(row['request_id'],'broker_shutdown_unsettled')
                    if self.sender is not None:
                        try:self.sender.close()
                        except Exception as close_exc:self.status['sender_close_error']=str(close_exc)
                if self.started_vm:
                    try:
                        for run in [r['id'] for r in self.resources.snapshot()['runs']]:await asyncio.to_thread(self.cleanup_run,run)
                        for run in [r['run_id'] for r in self.ledger.snapshot()['runs'] if not r['historical']]:
                            self.ledger.finish_run(run)
                        rows=await asyncio.to_thread(inventory)
                        if not rows:
                            stop=await asyncio.to_thread(command,[COLIMA,'stop','--profile','tb2'],300)
                            if stop['returncode']:raise RuntimeError('VM shutdown failed')
                        else:self.status['vm_stop_skipped']='Unregistered containers preserved'
                    except Exception as exc:self.status['cleanup_error']=str(exc)
                self.status['finished_utc']=utc();self.persist('closed' if not self.status.get('error') and not self.status.get('cleanup_error') else 'stopped_requires_review')
                if held:fcntl.flock(lock,fcntl.LOCK_UN)

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True)
    manager=Manager(p.parse_args().config)
    helper=subprocess.Popen(['/usr/bin/caffeinate','-s','-w',str(os.getpid())],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:code=asyncio.run(manager.run())
    finally:
        if helper.poll() is None:helper.terminate();helper.wait(timeout=5)
    raise SystemExit(1 if manager.status.get('cleanup_error') else code)
if __name__=='__main__':main()

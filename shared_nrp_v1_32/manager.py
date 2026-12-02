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
from .common import ROOT,HERE,BASE,RUNTIME,SOCKET,GLOBAL_LOCK,PYTHON,save,claim,sha,utc,verify_files,closed_cleanly
from .resources import Resources,container_memory
from .ledger import Ledger,BUDGET_MODES,NRP_LIMITS,decision_hash,quiescent_sidecars
from . import codex_adapter,model_route
from .broker import BrokerServer
from .inventory import InventoryProbe
from .lifecycle import stop_children,fallback_stop_children,GRACE_SECONDS

DOCKER='/opt/homebrew/bin/docker';COLIMA='/opt/homebrew/bin/colima'
_BOUNDARY=None
ENV={'LIMA_HOME':'/Volumes/Apple/ResearchRuntime/tb2-lima',
     'DOCKER_CONFIG':'/Volumes/Apple/ResearchRuntime/terminal-bench-v1/docker-config',
     'DOCKER_CONTEXT':'colima-tb2','DOCKER_DEFAULT_PLATFORM':'linux/amd64','PYTHONDONTWRITEBYTECODE':'1',
     'PATH':'/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}

# v1.6 (Claude, 2026-10-25): at 19:13:23Z v1.5 stopped both routes because it listed a one-second Codex
# grading container in the instant when no held lease named it. A container is foreign only after it
# stays unrecognized for FOREIGN_GRACE_SECONDS; every unrecognized sighting is recorded.
FOREIGN_GRACE_SECONDS=10

def foreign_after_grace(first_seen,rows,recognize,now,record,grace=FOREIGN_GRACE_SECONDS):
    """Update first_seen in place; return the containers unrecognized for at least `grace` seconds."""
    current={}
    for row in rows:
        if recognize(row) is not None:continue
        key=row.get('ID') or row.get('Names')
        current[key]=first_seen.get(key,now)
        record({'utc':utc(),'id':row.get('ID'),'names':row.get('Names'),'state':row.get('State'),
                'labels':row.get('Labels'),'unrecognized_for_seconds':round(now-current[key],3)})
    first_seen.clear();first_seen.update(current)
    return sorted(str(k) for k,t in current.items() if now-t>=grace)

def command(argv,timeout=60):
    if _BOUNDARY is not None:
        _BOUNDARY.guard();timeout=_BOUNDARY.timeout(timeout)
        # Reserve the final five seconds for status and the owned caffeinate helper.
        if _BOUNDARY.current_stage()=='closeout':
            left=_BOUNDARY.remaining('closeout')-5
            if left<=0:raise RuntimeError('Closeout finalization allowance reached')
            timeout=min(timeout,left)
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

# v1.4: stay enabled while idle so either route can enroll its next run through the same entry;
# the VM is stopped and the locks released once nothing has run for this long.
IDLE_CLOSE_SECONDS=7200

def handoff_delay(acquired_at,now):
    return max(0.,60.-(now-acquired_at))

def verify_migration_source():
    """Recheck after both gates are held; never open the old ledger for writing."""
    receipt=json.loads((HERE/'MIGRATION.json').read_text())
    source=BASE/'shared-nrp-v1_30/requests.sqlite'
    status_path=source.parent/'STATUS.json'
    if (Path(receipt['source']).resolve()!=source.resolve()
            or sha(source)!=receipt['source_sha256_unchanged']
            or sha(status_path)!=receipt['prior_status_sha256']):
        raise RuntimeError('Previous coordinator changed after migration; reconcile before activation')
    sidecars=quiescent_sidecars(source)
    if ('source_sidecar_hashes_unchanged' in receipt
            and sidecars!=receipt['source_sidecar_hashes_unchanged']):
        raise RuntimeError('Previous coordinator side files changed after migration')
    prior_resources=source.parent/'resources.sqlite'
    if (receipt.get('prior_resources_sha256_unchanged') is not None
            and sha(prior_resources)!=receipt['prior_resources_sha256_unchanged']):
        raise RuntimeError('Previous coordinator resource database changed after migration')
    if 'prior_resources_sidecar_hashes_unchanged' in receipt:
        recorded=receipt['prior_resources_sidecar_hashes_unchanged']
        if recorded is None:
            if prior_resources.exists() or prior_resources.is_symlink():
                raise RuntimeError('Previous coordinator resource database appeared after migration')
        elif quiescent_sidecars(prior_resources)!=recorded:
            raise RuntimeError('Previous coordinator resource side files changed after migration')
    status=json.loads(status_path.read_text())
    if (not closed_cleanly(status,source.parent)
            or status['containers']['leases'] or status['containers']['runs']):
        raise RuntimeError('Previous coordinator has not closed cleanly')

def validate_config(path):
    cfg=json.loads(Path(path).read_text())
    from .bounded import validate_binding
    validate_binding(cfg)
    if cfg.get('authorized') is not True or cfg.get('scope')!='shared_nrp_activation_once':raise RuntimeError('Exact activation authorization required')
    if (Path(cfg['runtime']).resolve()!=RUNTIME.resolve()
            or Path(cfg['resources_db']).resolve()!=(RUNTIME/'resources.sqlite').resolve()
            or Path(cfg['socket']).resolve()!=SOCKET.resolve()):
        raise RuntimeError('Revision must use its dedicated runtime, resource DB and socket')
    for owned in (RUNTIME,RUNTIME/'requests.sqlite',RUNTIME/'resources.sqlite'):
        if owned.is_symlink():raise RuntimeError('Revision runtime cannot redirect to prior data')
    freeze=Path(cfg['freeze_path'])
    if sha(freeze)!=cfg['freeze_sha256']:raise RuntimeError('Coordinator freeze binding changed')
    files=json.loads(freeze.read_text())['files']
    verify_files(files)
    retirement=Path(cfg['resource_retirement_path']).resolve()
    if files.get(str(retirement))!=sha(retirement):raise RuntimeError('Resource decision must be frozen')
    if decision_hash(json.loads(retirement.read_text()))!=cfg['resource_retirement_sha256']:
        raise RuntimeError('Resource decision binding changed')
    if not cfg.get('confirmation',{}).get('user_message'):raise RuntimeError('Missing activation instruction')
    # v1.20: an activation admits direct-provider runs only by declaring it (prepare.py writes true).
    if cfg.get('direct_model_provider_allowed',False) not in (True,False):raise RuntimeError('direct_model_provider_allowed must be true or false')
    return cfg

# v1.10 (user, 2026-10-26: "能取消的就都取消了"): Opus v8 has no reply cap, so a run's wall budget is its
# groups times one 4-hour wall per copy plus margins (round 3: 207,000 s). v1-v1.9 refused anything over
# one day; the cap is now only a guard against a malformed approval.
MAX_RUN_WALL_SECONDS=7*86400
BUDGET_KEYS=('requests','input_tokens','output_tokens','wall_seconds')

# v1.13 (the user, via Codex, 2026-10-26: no cumulative reply/request/token or per-task/run time stops in
# normal solving): an approval with budget_mode "unbounded" gives all four budget fields as null. The ledger
# then records no cumulative budget and the manager sets no run wall limit. Approvals without budget_mode
# are bounded and checked exactly as before.
def run_budget(a):
    """(mode, budget) of an approval; refuses anything but four positive integers or four nulls."""
    mode=a.get('budget_mode','bounded');b=a['budget']
    if mode not in BUDGET_MODES:raise RuntimeError('budget_mode must be bounded or unbounded')
    if mode=='unbounded':
        if not all(k in b and b[k] is None for k in BUDGET_KEYS):
            raise RuntimeError('An unbounded run gives requests, input_tokens, output_tokens and wall_seconds as null')
        return mode,b
    if not all(type(b.get(k)) is int and b[k]>0 for k in BUDGET_KEYS):
        raise RuntimeError('Request/token/time budgets must be explicit')
    if b['wall_seconds']>MAX_RUN_WALL_SECONDS:raise RuntimeError('Run wall budget exceeds seven days')
    return mode,b

def wall_elapsed(child,now):
    """A bounded run past its wall budget; an unbounded run never is."""
    wall=child['approval']['budget']['wall_seconds']
    return wall is not None and now-child['start']>wall

def validate_run(path,cfg):
    path=Path(path).resolve()
    if cfg.get('allowed_approvals',{}).get(str(path))!=sha(path):raise RuntimeError('Approval not in trusted enrollment registry')
    a=json.loads(Path(path).read_text());route=a.get('route')
    if cfg.get('multitask_budget_path'):
        from .bounded import Boundary
        boundary=Boundary(cfg);boundary.guard('preflight')
        from rsi_callable_skill_v18.protocol import manifest
        expected=manifest()
        exact_budget=dict(requests=800,input_tokens=30000000,output_tokens=30000000,wall_seconds=16200)
        exact_limits=dict(generation_compact_attempts=800,physical_http_attempts=2000,
            tokens_actual_plus_unknown_reservations=30000000,model_usd_including_inflight_reservations=None,
            work_seconds=16200,preflight_seconds=1200,closeout_seconds=1800,
            group_seconds=3000,group_model_seconds=900)
        if expected['budget']!=exact_budget or expected['campaign_limits']!=exact_limits:
            raise RuntimeError('Stream12 manifest differs from authorized core policy')
        if (route!='codex' or a.get('model_route')!='direct_provider'
                or a.get('codex_runner')!='rsi_callable_skill_v18'
                or a.get('run_id')!=cfg['multitask_run_id']
                or a.get('budget_path')!=cfg['multitask_budget_path']
                or a.get('budget_mode')!='bounded'
                or a.get('budget')!=expected['budget']
                or a.get('campaign_limits')!=expected['campaign_limits']
                or a.get('output')!=expected['output'] or a.get('container_memory_mb')!=2048
                ):
            raise RuntimeError('Only the bound stream12 direct-provider run is allowed')
        from codex_runner_router_v29.enroll import read_authorization
        read_authorization(a.get('files',{}))
        from rsi_callable_skill_v18.continuation import verify as verify_continuation
        binding=a.get('continuation')
        if (not isinstance(binding,dict) or set(binding)!={'path','sha256'}
                or a.get('files',{}).get(binding.get('path'))!=binding.get('sha256')):
            raise RuntimeError('Frozen exact continuation evidence binding required')
        # Read-only verification binds the original clock, exact consumed three,
        # audited cancellation usage and terminal unmetered financial risk.
        verify_continuation(binding)

    if a.get('authorized') is not True or route not in ('codex','opus') or a.get('scope')!='shared_'+route+'_run_once':
        raise RuntimeError('Run needs route-specific new approval')
    if a.get('session_id')!=cfg['session_id'] or a.get('socket')!=cfg['socket'] or a.get('resources_db')!=cfg['resources_db']:
        raise RuntimeError('Run not bound to this shared coordinator')
    if not a.get('confirmation',{}).get('user_message') or not re.fullmatch('[a-z0-9_-]{1,80}',a.get('run_id','')):
        raise RuntimeError('Missing concrete run authorization/identity')
    verify_files(a['files'])
    run_budget(a)
    # v1.20 (user: "我们现在既然不用nrp就不要这个限制，但是你也保留一下"): the model route. A direct-provider run needs
    # this activation's direct_model_provider_allowed, its own flag and a bound, valid profile its caps fit.
    model_route.check(a,cfg)
    if not isinstance(a.get('connection_nonce'),str) or len(a['connection_nonce'])<32:raise RuntimeError('Missing private run credential')
    output=Path(a['output']).resolve()
    if (not output.is_relative_to(RUNTIME.parent) or output==RUNTIME.parent
            or output.is_relative_to(RUNTIME) or RUNTIME.is_relative_to(output)):
        raise RuntimeError('Unexpected experiment output')
    if (output/'COORDINATED_START.json').exists() or (output/'CAMPAIGN_CLAIM.json').exists():raise RuntimeError('Run already started; no replay')
    return a

def preflight_run(approval_path,approval,cfg=None):
    """Each route's offline contract check before consuming any run ID (v1.4: Codex via its own entry).

    v1.20: first the model route (model_route.check; with cfg also the activation's capability); the result names a
    direct-provider route (an nrp run's result is v1.19's).
    """
    timeout=180
    if cfg and cfg.get('multitask_budget_path'):
        from .bounded import Boundary
        boundary=Boundary(cfg);boundary.guard('preflight');timeout=boundary.timeout(timeout,'preflight')
    route,_=model_route.check(approval,cfg)
    named={} if route=='nrp' else {'model_route':route}
    if approval['route']=='codex':
        # v1.20: a codex_runner other than the activation-bound v4 is checked here, in this process, before the run
        # ID is consumed (its freeze, its router's freeze, every file unchanged; codex_adapter.runner_entry).
        entry=codex_adapter.runner_entry(approval,cfg)
        if entry:named['codex_entry']=entry
        argv=[str(PYTHON),'-B','-m','shared_nrp_v1_32.codex_adapter','--approval',str(Path(approval_path).resolve()),'--preflight']
        p=subprocess.run(argv,cwd=ROOT,env={**os.environ,**ENV},stdin=subprocess.DEVNULL,
                         capture_output=True,text=True,timeout=timeout)
        if p.returncode:
            raise RuntimeError('Codex offline preflight failed before registration: '+(p.stderr or p.stdout)[-2000:])
        return {'passed':True,'route':'codex','model_calls':0,'environment_calls':0,**named}
    argv=[str(PYTHON),'-B','-m','shared_nrp_v1_32.opus_adapter','--preflight','--approval',str(Path(approval_path).resolve())]
    p=subprocess.run(argv,cwd=ROOT,env={**os.environ,**ENV},stdin=subprocess.DEVNULL,
                     capture_output=True,text=True,timeout=timeout)
    if p.returncode:
        raise RuntimeError('Opus offline installation preflight failed before registration: '+(p.stderr or p.stdout)[-2000:])
    return {'passed':True,'route':'opus','model_calls':0,'environment_calls':0,**named}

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
        from .bounded import Boundary
        self.boundary=Boundary(self.cfg)
        self.boundary.guard('preflight')
        global _BOUNDARY
        _BOUNDARY=self.boundary
        self.runtime=Path(self.cfg['runtime']);self.runtime.mkdir(parents=True,exist_ok=True);self.runtime.chmod(0o700)
        self.resources=Resources(self.cfg['resources_db'],self.cfg['session_id'])
        self.ledger=Ledger(self.runtime/'requests.sqlite')
        # v1.4/v1.5: a longer retry window (about 47 s of fast failures) before an inventory outage stops runs.
        self.probe=InventoryProbe(command,self.runtime/'INVENTORY_EVENTS.jsonl',attempts=4,retry_delay=(2,15,30),sleep=self.boundary.sleep)
        self.ledger.retire_unknowns(json.loads(Path(self.cfg['resource_retirement_path']).read_text()),
                                   expected_sha256=self.cfg['resource_retirement_sha256'])
        if self.cfg.get('multitask_budget_path'):
            from .legacy_metadata import reconcile
            reconcile(self.ledger,self.cfg,self.runtime)
        self.children={};self.pending_finish=set();self.initial_enrollments=[];self.stopping=False;self.started_vm=False;self.broker=None;self.sender=None
        self.unrecognized={}
        self.status={'session_id':self.cfg['session_id'],'started_utc':utc(),'stage':'waiting_for_legacy_owner','runs':{},'model_requests_sent_by_preflight':0}
        # v1.20: whether direct-provider runs are admitted, and the NRP limits that bind nrp runs and the broker.
        self.status.update(direct_model_provider_allowed=self.cfg.get('direct_model_provider_allowed') is True,
                           nrp_limits=dict(NRP_LIMITS))
    def persist(self,stage=None):
        if stage:self.status['stage']=stage
        self.status.update(updated_utc=utc(),request_resources=self.ledger.snapshot()['resources'],
                           historical_unknown=self.ledger.snapshot()['historical_unknown'],
                           retired_unknown=self.ledger.snapshot()['retired_unknown'],containers=self.resources.snapshot())
        save(self.runtime/'STATUS.json',self.status)
    async def handoff_cooldown(self,acquired_at):
        # A legacy owner's recent KNOWN output is absent from the new ledger.
        # One full window under the exclusive request gate prevents double allocation.
        while not self.stopping:
            delay=handoff_delay(acquired_at,time.monotonic())
            if delay<=0:return
            self.persist('handoff_output_window_cooldown')
            await asyncio.sleep(min(2,delay))
    async def wait_for_authorized_run(self):
        if self.cfg['initial_approvals']:
            for path in self.cfg['initial_approvals']:
                a=validate_run(path,self.cfg)
                await asyncio.to_thread(preflight_run,path,a,cfg=self.cfg)
            return True
        rejected=set()
        while not self.stopping:
            if hasattr(self,'boundary'):self.boundary.guard('preflight')
            for packet in sorted((self.runtime/'inbox').glob('*.json')):
                if str(packet) in rejected:continue
                try:
                    from .registration import verify_packet
                    enrolled=verify_packet(packet,self.cfg)
                    candidate={**self.cfg,'allowed_approvals':{**self.cfg['allowed_approvals'],
                               enrolled['approval_path']:enrolled['approval_sha256']}}
                    a=validate_run(enrolled['approval_path'],candidate)
                    await asyncio.to_thread(preflight_run,enrolled['approval_path'],a,cfg=candidate)
                    self.cfg=candidate
                    self.cfg['initial_approvals']=[enrolled['approval_path']]
                    self.initial_enrollments=[str(packet)]
                    return True
                except Exception as exc:
                    rejected.add(str(packet))
                    save(packet.with_suffix('.result'),{'accepted':False,'before_registration':True,'error':str(exc),'utc':utc()})
            self.persist('ready_waiting_for_authorized_run')
            await asyncio.sleep(min(2,self.boundary.timeout(2,'preflight')) if hasattr(self,'boundary') else 2)
        return False
    def register(self,path,lock_fd):
        a=validate_run(path,self.cfg);run=a['run_id'];mode,b=run_budget(a)
        # v1.8: an unsupported container size is refused here, before the run ID is consumed.
        memory=container_memory(a['route'],a.get('container_memory_mb'))
        preflight_run(path,a,cfg=self.cfg)
        # v1.20: the profile is checked once more right before the run ID is consumed; a direct-provider run is
        # registered against its profile's limits and holds no NRP slot or token (the broker refuses it).
        route,profile=model_route.check(a,self.cfg)
        self.ledger.register_run(run,a['route'],max_requests=b['requests'],max_input_tokens=b['input_tokens'],
            max_output_tokens=b['output_tokens'],input_cap=a['input_cap'],output_cap=a['output_cap'],
            nonce_sha256=hashlib.sha256(a['connection_nonce'].encode()).hexdigest(),budget_mode=mode,
            **model_route.ledger_fields(route,profile))
        resource_registered=False
        try:
            self.ledger.activate_run(run);self.resources.register(run,a['route'],memory);resource_registered=True
            claim(Path(a['output'])/'COORDINATED_START.json',{'utc':utc(),'run_id':run,'approval_sha256':sha(path),
                'session_id':self.cfg['session_id'],'request_cap':4 if route=='nrp' else 0,'budget_mode':mode,
                **model_route.status_fields(route,profile)})
            env={**os.environ,**ENV,'SHARED_NRP_RUN_ID':run,'SHARED_NRP_SESSION':self.cfg['session_id'],
                 'SKILL_SHARING_LOCK_FD':str(lock_fd)}
            argv=[str(PYTHON),'-B','-m','shared_nrp_v1_32.'+a['route']+'_adapter','--approval',str(Path(path).resolve())]
            with (Path(a['output'])/'controller.log').open('a') as log:
                p=subprocess.Popen(argv,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                   start_new_session=True,pass_fds=(lock_fd,))
        except BaseException:
            if resource_registered:self.resources.finish(run)
            self.ledger.finish_run(run)
            self.status['runs'][run]={'state':'registration_failed_no_replay'}
            raise
        self.children[run]={'process':p,'approval':a,'start':time.monotonic(),'path':str(path)}
        self.status['runs'][run]={'pid':p.pid,'route':a['route'],'output':a['output'],'state':'running','budget_mode':mode,
                                  **model_route.status_fields(route,profile)}
        self.persist('running')
    def record_sighting(self,row):
        with (self.runtime/'FOREIGN_SIGHTINGS.jsonl').open('a') as stream:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
    def inventory(self,phase='monitor'):
        return self.probe.query(phase)
    def terminate_bounded(self,process):
        boundary=self.boundary
        if process.poll() is not None:return
        try:os.killpg(process.pid,signal.SIGTERM)
        except ProcessLookupError:return
        allowance=max(.001,min(20,boundary.remaining('closeout')-300))
        try:process.wait(timeout=allowance)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:return
            process.wait(timeout=max(.001,min(10,boundary.remaining('closeout')-300)))
    async def stop_children(self,run_ids,reason):
        if hasattr(self,'boundary'):
            return await stop_children(self,run_ids,reason,terminate=self.terminate_bounded,grace_seconds=self.boundary.child_grace())
        return await stop_children(self,run_ids,reason,terminate=terminate)
    def cleanup_run(self,run):
        for row in self.inventory('cleanup_before_remove'):
            lease=self.resources.recognize(row)
            if lease and lease['run_id']==run:
                p=command([DOCKER,'--context','colima-tb2','rm','-f',row['ID']])
                if p['returncode']:raise RuntimeError('Failed to clean a registered container')
        rows=self.inventory('cleanup_after_remove')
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
        if hasattr(self,'boundary'):
            os.environ.update(ENV)
            from .bounded_runner import run
            return await run(self)
        os.environ.update(ENV)
        loop=asyncio.get_running_loop()
        for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,setattr,self,'stopping',True)
        if not await self.wait_for_authorized_run():
            self.persist('closed_before_activation');return 0
        with GLOBAL_LOCK.open('a') as lock:
            held=False
            try:
                while not self.stopping:
                    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);held=True;break
                    except BlockingIOError:self.persist();await asyncio.sleep(2)
                if not held:return 1
                refreshed=validate_config(self.path)
                if self.initial_enrollments:
                    from .registration import verify_packet
                    for packet in self.initial_enrollments:
                        enrolled=verify_packet(packet,refreshed)
                        refreshed['allowed_approvals'][enrolled['approval_path']]=enrolled['approval_sha256']
                        refreshed['initial_approvals'].append(enrolled['approval_path'])
                self.cfg=refreshed
                legacy=Path(self.cfg['legacy_exit_receipt'])
                if not legacy.is_file() or not json.loads(legacy.read_text()).get('finished_utc'):
                    raise RuntimeError('Current Opus round has not produced an exit receipt')
                # First acquire the legacy NRP gate; constructor makes no remote request.
                from continuous_memory_executor_v2_1_1.transport import TransportStopped
                from .stream_sender import StreamingNRPSender as NRPSender  # v1.11: long requests streamed upstream
                while not self.stopping:
                    try:self.sender=NRPSender();request_gate_acquired_at=time.monotonic();break
                    except TransportStopped:self.persist('waiting_for_legacy_request_gate');await asyncio.sleep(2)
                if self.stopping:return 1
                verify_migration_source()
                status=await asyncio.to_thread(command,[COLIMA,'status','--profile','tb2'])
                if not stopped_status(status):raise RuntimeError('VM is running or status is uncertain; preserve it')
                from skill_sharing_v1.supervise import validate_profile
                validate_profile()
                self.started_vm=True
                start=await asyncio.to_thread(command,[COLIMA,'start','--profile','tb2'],900)
                if start['returncode']:raise RuntimeError('VM startup failed')
                if await asyncio.to_thread(self.inventory,'before_preflight'):raise RuntimeError('Unregistered preexisting containers preserved')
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
                # v1.12: a cut stream's usage is estimated with the broker's own estimator; every stream is logged.
                self.sender.estimator=estimator;self.sender.events_path=self.runtime/'STREAM_EVENTS.jsonl'
                # v1.18: the broker sends through gateway_guard (NRP gateway 503s retried with a shared pause).
                from .gateway_guard import GatewayGuard
                guarded=GatewayGuard(self.sender,estimator=estimator,events_path=self.runtime/'GATEWAY_EVENTS.jsonl')
                self.broker=BrokerServer(self.cfg['socket'],sender=guarded,estimator=estimator,ledger=self.ledger)
                await self.broker.start()
                save(self.runtime/'ENABLED.json',{'utc':utc(),'session_id':self.cfg['session_id'],'global_request_cap':8,
                    'route_caps':{'codex':4,'opus':4},'legacy_unknown':self.ledger.snapshot()['historical_unknown'],
                    'direct_model_provider_allowed':self.cfg.get('direct_model_provider_allowed') is True,
                    'vm_preflight_passed':True,'freeze_sha256':self.cfg['freeze_sha256']})
                self.persist('enabled')
                for approval in self.cfg['initial_approvals']:self.register(approval,lock.fileno())
                seen=set(self.initial_enrollments)
                for packet in self.initial_enrollments:save(Path(packet).with_suffix('.result'),{'accepted':True,'utc':utc()})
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
                        if p.poll() is None and wall_elapsed(child,time.monotonic()):
                            await self.stop_children([run],'work_budget_elapsed')
                        if p.poll() is not None:
                            if self.status['runs'][run].get('state') not in ('stopped_cooperatively','stopped_requires_review'):
                                self.status['runs'][run].update(state='finished' if p.returncode==0 else 'stopped_requires_review',exit_code=p.returncode)
                            await asyncio.to_thread(self.cleanup_run,run)
                            del self.children[run]
                    rows=await asyncio.to_thread(self.inventory)
                    foreign=foreign_after_grace(self.unrecognized,rows,self.resources.recognize,time.monotonic(),self.record_sighting)
                    if foreign:raise RuntimeError('Foreign container detected; preserve it and stop only our clients: '+', '.join(foreign))
                    self.persist('running' if self.children else 'enabled_idle')
                    if not self.children:
                        idle_since=idle_since or time.monotonic()
                        if time.monotonic()-idle_since>IDLE_CLOSE_SECONDS:break
                    else:idle_since=None
                    await asyncio.sleep(2)
                return 0
            except BaseException as exc:
                self.status['error']=type(exc).__name__+': '+str(exc)
                self.persist('stopped_requires_review')
                return 1
            finally:
                shutdown_began=time.monotonic()
                try:
                    await self.stop_children(list(self.children),self.status.get('error','coordinator_stopping'))
                except Exception as exc:
                    # Even a damaged control file must never bypass HTTP settlement.
                    self.status['cooperative_stop_error']=type(exc).__name__+': '+str(exc)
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
                try:
                    await fallback_stop_children(self,self.status.get('cooperative_stop_error','shutdown_deadline'),
                                                 terminate=terminate,deadline=shutdown_began+GRACE_SECONDS)
                except Exception as exc:self.status['cleanup_error']='Child termination failed: '+str(exc)
                if self.started_vm and not any(c['process'].poll() is None for c in self.children.values()):
                    try:
                        for run in [r['id'] for r in self.resources.snapshot()['runs']]:await asyncio.to_thread(self.cleanup_run,run)
                        for run in [r['run_id'] for r in self.ledger.snapshot()['runs'] if not r['historical']]:
                            self.ledger.finish_run(run)
                        rows=await asyncio.to_thread(self.inventory,'before_vm_stop')
                        if not rows:
                            stop=await asyncio.to_thread(command,[COLIMA,'stop','--profile','tb2'],300)
                            if stop['returncode']:raise RuntimeError('VM shutdown failed')
                        else:self.status['vm_stop_skipped']='Unregistered containers preserved'
                    except Exception as exc:self.status['cleanup_error']=str(exc)
                elif self.started_vm:self.status['vm_stop_skipped']='A child is still alive; preserve its environment'
                self.status['finished_utc']=utc();self.persist('closed' if not any(self.status.get(k) for k in ('error','cleanup_error','cooperative_stop_error')) else 'stopped_requires_review')
                if held:fcntl.flock(lock,fcntl.LOCK_UN)

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True)
    manager=Manager(p.parse_args().config)
    helper=subprocess.Popen(['/usr/bin/caffeinate','-s','-w',str(os.getpid())],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:code=asyncio.run(manager.run())
    finally:
        if helper.poll() is None:
            helper.terminate()
            left=manager.boundary.remaining('closeout')
            try:helper.wait(timeout=max(.001,min(5,left)))
            except subprocess.TimeoutExpired:
                helper.kill();helper.wait(timeout=max(.001,min(1,manager.boundary.remaining('closeout'))))
    raise SystemExit(1 if manager.status.get('cleanup_error') else code)
if __name__=='__main__':main()

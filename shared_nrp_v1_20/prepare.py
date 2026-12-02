"""Offline revision preparation: readonly old-ledger backup, no run authorization."""
import fcntl
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
from contextlib import closing

from .common import HERE,ROOT,BASE,RUNTIME,SOCKET,GLOBAL_LOCK,claim,sha,utc,verify_files,closed_cleanly
from .ledger import Ledger,RUN_COLUMNS,BUDGET_MODES,MODEL_ROUTES,NRP_LIMITS,backup_database,decision_hash
# v1.20: the provider-profile loader this core imports for direct-provider runs is frozen with it; each run's profile
# file is bound by its own approval (model_route.py).
PROVIDER_LOADER=(ROOT/'model_providers_v1/__init__.py',ROOT/'model_providers_v1/profile.py')

OLD=BASE/'shared-nrp-v1_19'
DECISION=ROOT/'shared_nrp_v1_1/RESOURCE_RETIREMENT.json'
# v1.5: a second, listed resource decision for the Opus unknowns of opus-gate3 and opus-r2.
DECISION_2=HERE/'RESOURCE_RETIREMENT_2.json'
# v1.6: the third listed decision (codex-ablation7's unknown), already applied on the running v1.5 ledger
# through the same method; migration re-applies it idempotently and checks it.
DECISION_3=ROOT/'shared_nrp_v1_5_ops/RESOURCE_RETIREMENT_3.json'
# v1.11: opus-r5's two long non-streaming requests that NRP never answered (opus-r5 is stopped).
DECISION_4=HERE/'RESOURCE_RETIREMENT_4.json'
# v1.12: opus-r6's two streamed requests ended by NRP at ~20 minutes (opus-r6 is stopped).
DECISION_5=HERE/'RESOURCE_RETIREMENT_5.json'
# v1.13: opus-r7's stream that went silent past v1.12's 300-second idle limit (opus-r7 is stopped).
DECISION_6=HERE/'RESOURCE_RETIREMENT_6.json'
# v1.14: opus-r8's two streams closed by NRP at 721 s and 610 s (opus-r8 is stopped).
DECISION_7=HERE/'RESOURCE_RETIREMENT_7.json'
# v1.15: opus-r9's three HTTP 503 unknowns, released live on v1.14 by shared_nrp_v1_14_ops (like decision 3).
DECISION_8=ROOT/'shared_nrp_v1_14_ops/RESOURCE_RETIREMENT_8.json'
# v1.18: codex-skill20's two HTTP 503 unknowns, released live on v1.17 by shared_nrp_v1_17_ops (like decision 8).
DECISION_9=ROOT/'shared_nrp_v1_17_ops/RESOURCE_RETIREMENT_9.json'
# v1.20: opus-rsi2's unknown (7f9cdd29..., silent since 2026-10-28 16:43Z), the only slot closed v1.19 still holds;
# user 2026-10-29: "释放" (it stays unknown, its cost stays booked, it is never resent, v1.19 is not modified).
DECISION_10=HERE/'RESOURCE_RETIREMENT_10.json'

def rows(path):
    # v1.13: the runs table gains budget_mode, so runs are compared on their v1 columns.
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        return {'runs':db.execute('SELECT '+RUN_COLUMNS+' FROM runs ORDER BY 1').fetchall(),
                'requests':db.execute('SELECT * FROM requests ORDER BY 1').fetchall()}

def migrate():
    """Only under both free legacy gates, with a closed previous coordinator."""
    if RUNTIME.exists():raise FileExistsError('New runtime must not already exist')
    with GLOBAL_LOCK.open('a') as global_gate, (Path.home()/'.config/research-nrp/request.lock').open('r+') as request_gate:
        fcntl.flock(global_gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
        fcntl.flock(request_gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
        status=json.loads((OLD/'STATUS.json').read_text())
        if not closed_cleanly(status,OLD):
            raise RuntimeError('Prior coordinator must have closed')
        if status['containers']['leases'] or status['containers']['runs']:
            raise RuntimeError('Prior container ownership is not clear')
        old_freeze=ROOT/'shared_nrp_v1_19/FREEZE.json'
        verify_files(json.loads(old_freeze.read_text())['files'])
        from .manager import command,COLIMA,stopped_status
        if not stopped_status(command([COLIMA,'status','--profile','tb2'])):
            raise RuntimeError('Previous VM must be confirmed stopped; preserve current scene')
        before=rows(OLD/'requests.sqlite')
        with closing(sqlite3.connect((OLD/'requests.sqlite').as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            if db.execute("SELECT COUNT(*) FROM requests WHERE phase IN ('queued','reserved','dispatched')").fetchone()[0]:
                raise RuntimeError('Previous accepted work has not settled')
        RUNTIME.mkdir(mode=0o700);(RUNTIME/'inbox').mkdir(mode=0o700)
        receipt=backup_database(OLD/'requests.sqlite',RUNTIME/'requests.sqlite')
        ledger=Ledger(RUNTIME/'requests.sqlite')
        decision=json.loads(DECISION.read_text())
        applied=ledger.retire_unknowns(decision,expected_sha256=decision_hash(decision))
        decision_2=json.loads(DECISION_2.read_text())
        applied_2=ledger.retire_listed_unknowns(decision_2,expected_sha256=decision_hash(decision_2))
        decision_3=json.loads(DECISION_3.read_text())
        applied_3=ledger.retire_listed_unknowns(decision_3,expected_sha256=decision_hash(decision_3))
        decision_4=json.loads(DECISION_4.read_text())
        applied_4=ledger.retire_listed_unknowns(decision_4,expected_sha256=decision_hash(decision_4))
        decision_5=json.loads(DECISION_5.read_text())
        applied_5=ledger.retire_listed_unknowns(decision_5,expected_sha256=decision_hash(decision_5))
        decision_6=json.loads(DECISION_6.read_text())
        applied_6=ledger.retire_listed_unknowns(decision_6,expected_sha256=decision_hash(decision_6))
        decision_7=json.loads(DECISION_7.read_text())
        applied_7=ledger.retire_listed_unknowns(decision_7,expected_sha256=decision_hash(decision_7))
        decision_8=json.loads(DECISION_8.read_text())
        applied_8=ledger.retire_listed_unknowns(decision_8,expected_sha256=decision_hash(decision_8))
        decision_9=json.loads(DECISION_9.read_text())
        applied_9=ledger.retire_listed_unknowns(decision_9,expected_sha256=decision_hash(decision_9))
        decision_10=json.loads(DECISION_10.read_text())
        applied_10=ledger.retire_listed_unknowns(decision_10,expected_sha256=decision_hash(decision_10))
        if before!=rows(RUNTIME/'requests.sqlite') or before!=rows(OLD/'requests.sqlite'):
            raise RuntimeError('Original request/run rows must stay byte-equivalent')
        if sha(OLD/'requests.sqlite')!=receipt['source_sha256_unchanged']:
            raise RuntimeError('Source changed during migration')
        state=ledger.snapshot()
        # v1.4: unknowns after the gate01 pair keep their slot (no automatic release), so the
        # migrated ledger holds exactly one slot per unretired unknown. v1.7: an unknown left by a
        # run that ended on v1.6 is carried over with its slot instead of blocking the migration.
        unknown_live=sum(1 for r in state['requests'] if r['phase']=='unknown')-state['retired_count']
        if (state['retired_count']!=2+len(decision_2['request_ids'])+len(decision_3['request_ids'])+len(decision_4['request_ids'])+len(decision_5['request_ids'])+len(decision_6['request_ids'])+len(decision_7['request_ids'])+len(decision_8['request_ids'])+len(decision_9['request_ids'])+len(decision_10['request_ids'])
                or state['historical_unknown']['charged_tokens']!=41881
                or state['resources']['slots']!=unknown_live
                # v1.15: since v1.14 a run may be registered 'unbounded' (codex-rsi17); both schema modes are valid.
                or any(r['budget_mode'] not in BUDGET_MODES for r in state['runs'])):
            raise RuntimeError('Retirement accounting or resource invariant failed')
        receipt.update(utc=utc(),decision=applied,decision_2=applied_2,decision_3=applied_3,decision_4=applied_4,decision_5=applied_5,decision_6=applied_6,decision_7=applied_7,decision_8=applied_8,decision_9=applied_9,decision_10=applied_10,prior_status_sha256=sha(OLD/'STATUS.json'),
            old_freeze_sha256=sha(old_freeze),original_request_and_run_rows_unchanged=True,runs_table_allows_unbounded=True,
            historical_unknown=state['historical_unknown'],retired_unknown=state['retired_unknown'],
            request_resources=state['resources'],vm_starts=0,model_calls=0)
        claim(HERE/'MIGRATION.json',receipt)
        return receipt

def freeze_and_prepare(*,receipts,user_message):
    """Authorize coordinator waiting only; enrollment still needs a new route approval."""
    if not receipts or not user_message:raise ValueError('Validation and user instruction required')
    if (HERE/'FREEZE.json').exists() or not (HERE/'MIGRATION.json').exists():
        raise RuntimeError('Need a migrated, not-yet-frozen revision')
    old_freeze=ROOT/'shared_nrp_v1_19/FREEZE.json'
    files=dict(json.loads(old_freeze.read_text())['files']);verify_files(files)
    runtime_files=json.loads((HERE/'validation/HARBOR_COMPATIBILITY.json').read_text())['bound_runtime_files']
    verify_files(runtime_files);files.update(runtime_files)
    # v1.9: the Codex entry package (shared_nrp_v1_20/codex_adapter, by Codex) routes through
    # codex_runner_router_v8, frozen separately by Codex; the package itself is frozen with the core (rglob).
    router_freeze=ROOT/'codex_runner_router_v8/FREEZE.json'
    router_files=json.loads(router_freeze.read_text())['files'];verify_files(router_files)
    files.update(router_files);files[str(router_freeze.resolve())]=sha(router_freeze)
    # v1.18: Codex's continuation entry (codex_adapter.py -> rsi_callable_skill_v2) and its two new freezes, as Codex
    # asked in COORDINATION_LOG at 21:20Z (v1.17's router_v12/rsi_callable_skill_v1 stay bound through old_freeze).
    # v1.20: the entry is rsi_callable_skill_v4 through router_v15 (COORDINATION_LOG 2026-10-28T04:00:17Z); v1.18's
    # router_v13/rsi_callable_skill_v2 stay bound through old_freeze.
    # v1.20 (2026-10-29): v4/router_v15, Codex's last frozen and handed-over packages, are the activation-bound default
    # entry. Any other codex_runner (v5/router_v16, direct-provider Luna, once frozen) is bound by its own approval
    # and checked by codex_adapter.runner_entry; no new prepare (CHANGES.zh-CN.md).
    for codex_freeze in (ROOT/'codex_runner_router_v15/FREEZE.json',ROOT/'rsi_callable_skill_v4/FREEZE.json'):
        codex_files=json.loads(codex_freeze.read_text())['files'];verify_files(codex_files)
        files.update(codex_files);files[str(codex_freeze.resolve())]=sha(codex_freeze)
    for path in [*HERE.rglob('*.py'),*PROVIDER_LOADER,old_freeze,DECISION,DECISION_2,DECISION_3,DECISION_4,DECISION_5,DECISION_6,DECISION_7,DECISION_8,DECISION_9,DECISION_10,HERE/'MIGRATION.json',*map(Path,receipts)]:
        files[str(path.resolve())]=sha(path)
    claim(HERE/'FREEZE.json',{'utc':utc(),'scope':'shared_nrp_v1_20','files':files,
        'validation_receipts':list(map(str,receipts)),'new_experiment_authorized':False,
        'execution_policy':{'inventory_attempts':4,'inventory_timeout_seconds':10,'retry_delay_seconds':[2,15,30],
                            'cooperative_shutdown_seconds':2700,'max_request_seconds':2400,'stream_idle_seconds':1500,'unbounded_budget_mode':True,'foreign_container_grace_seconds':10,'termination_grace_seconds':20,
                            'stop_new_requests_before_shutdown':True,'unknown_outcomes_never_replayed':True,
                            # v1.20: per-run model routes; NRP_LIMITS bind nrp runs and every broker request only.
                            'model_routes':list(MODEL_ROUTES),'nrp_limits':dict(NRP_LIMITS),
                            'direct_provider_runs_use_broker':False}})
    session='shared-nrp-v1_20-'+sha(HERE/'FREEZE.json')[:12]
    admin=secrets.token_hex(32);keypath=RUNTIME/'registration.key'
    with keypath.open('x') as stream:stream.write(admin+'\n')
    keypath.chmod(0o600)
    prior=json.loads((ROOT/'shared_nrp_v1_19/ACTIVATION.json').read_text())
    cfg={key:prior[key] for key in ('model_assets','legacy_exit_receipt','external_unknown_manifest')}
    cfg.update(authorized=True,scope='shared_nrp_activation_once',session_id=session,
        confirmation={'user_message':user_message},freeze_path=str(HERE/'FREEZE.json'),freeze_sha256=sha(HERE/'FREEZE.json'),
        runtime=str(RUNTIME),resources_db=str(RUNTIME/'resources.sqlite'),socket=str(SOCKET),
        initial_approvals=[],allowed_approvals={},admin_key_path=str(keypath),
        admin_key_sha256=hashlib.sha256(admin.encode()).hexdigest(),
        resource_retirement_path=str(DECISION),resource_retirement_sha256=decision_hash(json.loads(DECISION.read_text())),
        # v1.20 (user: "我们现在既然不用nrp就不要这个限制，但是你也保留一下"): this activation admits model_route
        # 'direct_provider' runs (router_v16/enroll.py and readiness.py require it); nrp runs keep NRP_LIMITS.
        direct_model_provider_allowed=True)
    claim(HERE/'ACTIVATION.json',cfg)
    return {'frozen_files':len(files),'session_id':session,'activation':str(HERE/'ACTIVATION.json'),
        'new_codex_run_authorized':False,'new_opus_run_authorized':False,'initial_approvals':[],
        'direct_model_provider_allowed':True}

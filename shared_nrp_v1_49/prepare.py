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

OLD=BASE/'shared-nrp-v1_48'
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
    """Complete table schemas and values, read-only, including every later column.

    No BaseLedger/snapshot is opened on a source: snapshot advances its metadata
    clock. All tables (including retirement decisions, original metadata and stop
    evidence) are compared, not only the original v1 runs columns.
    """
    source=Path(path)
    if source.is_symlink() or not source.is_file():
        raise RuntimeError('Source ledger must be a regular existing database')
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        tables=[row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        result={}
        for table in tables:
            quoted='"'+table.replace('"','""')+'"'
            result[table]={'columns':db.execute('PRAGMA table_info('+quoted+')').fetchall(),
                           'create_sql':db.execute('SELECT sql FROM sqlite_master WHERE name=?',(table,)).fetchone()[0],
                           'rows':sorted(db.execute('SELECT * FROM '+quoted).fetchall(),key=repr)}
        return result


def _prior_inactive(old,status):
    """Reject ongoing prior work without changing any prior ownership/ledger row."""
    if not closed_cleanly(status,old):
        raise RuntimeError('Prior coordinator must have closed')
    if status['containers']['leases'] or status['containers']['runs']:
        raise RuntimeError('Prior container ownership is not clear')
    source=old/'requests.sqlite'
    if source.is_symlink() or not source.is_file():
        raise RuntimeError('Prior ledger must be a regular existing database')
    from .ledger import quiescent_sidecars
    quiescent_sidecars(source)
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        if db.execute("SELECT COUNT(*) FROM runs WHERE state IN ('registered','active')").fetchone()[0]:
            raise RuntimeError('Prior run is still registered or active')
        if db.execute("SELECT COUNT(*) FROM requests WHERE phase IN ('queued','reserved','dispatched')").fetchone()[0]:
            raise RuntimeError('Previous accepted work has not settled')
    resources=old/'resources.sqlite'
    if resources.exists() or resources.is_symlink():
        if resources.is_symlink() or not resources.is_file():
            raise RuntimeError('Prior resource database must be a regular file')
        quiescent_sidecars(resources)
        with closing(sqlite3.connect(resources.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            if (db.execute('SELECT COUNT(*) FROM runs WHERE active=1').fetchone()[0]
                    or db.execute("SELECT COUNT(*) FROM leases WHERE state='held'").fetchone()[0]):
                raise RuntimeError('Prior resource database still owns work')


def migrate():
    """A one-shot v1.37 backup into a new runtime; no old inbox/resources copy.

    No new retirement decision is applied. Historical unknowns and every prior
    retirement byte are carried as stored, so an old unknown is never resent or
    silently released by this lifecycle migration.
    """
    if RUNTIME.exists() or RUNTIME.is_symlink():raise FileExistsError('New runtime must not already exist')
    with GLOBAL_LOCK.open('a') as global_gate, (Path.home()/'.config/research-nrp/request.lock').open('r+') as request_gate:
        fcntl.flock(global_gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
        fcntl.flock(request_gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
        status_path=OLD/'STATUS.json'
        status_hash=sha(status_path)
        status=json.loads(status_path.read_text())
        _prior_inactive(OLD,status)
        old_freeze=ROOT/'shared_nrp_v1_48/FREEZE.json'
        verify_files(json.loads(old_freeze.read_text())['files'])
        from .manager import command,COLIMA,stopped_status
        if not stopped_status(command([COLIMA,'status','--profile','tb2'])):
            raise RuntimeError('Previous VM must be confirmed stopped; preserve current scene')
        source=OLD/'requests.sqlite'
        before=rows(source)
        resources=OLD/'resources.sqlite'
        resource_hash=sha(resources) if resources.exists() else None
        from .ledger import quiescent_sidecars
        resource_sidecars=quiescent_sidecars(resources) if resources.exists() else None
        # mkdir without exist_ok prevents two operators from claiming the same new
        # revision. A failed partial migration is retained and cannot be overwritten.
        RUNTIME.mkdir(mode=0o700);(RUNTIME/'inbox').mkdir(mode=0o700)
        receipt=backup_database(source,RUNTIME/'requests.sqlite')
        if before!=rows(RUNTIME/'requests.sqlite') or before!=rows(source):
            raise RuntimeError('Every original table schema and row must remain unchanged')
        if (sha(source)!=receipt['source_sha256_unchanged'] or sha(status_path)!=status_hash
                or (resource_hash is not None and (sha(resources)!=resource_hash
                    or quiescent_sidecars(resources)!=resource_sidecars))
                or (resource_hash is None and (resources.exists() or resources.is_symlink()))):
            raise RuntimeError('Prior coordinator changed during migration')
        _prior_inactive(OLD,json.loads(status_path.read_text()))
        if list((RUNTIME/'inbox').iterdir()) or (RUNTIME/'resources.sqlite').exists():
            raise RuntimeError('New inbox must be empty and resource session must start fresh')
        receipt.update(utc=utc(),prior_revision='shared_nrp_v1_48',revision='shared_nrp_v1_49',
            prior_status_sha256=status_hash,prior_resources_sha256_unchanged=resource_hash,
            prior_resources_sidecar_hashes_unchanged=resource_sidecars,
            old_freeze_sha256=sha(old_freeze),all_table_columns_and_rows_unchanged=True,
            original_request_and_run_rows_unchanged=True,retirement_evidence_unchanged=True,
            table_record_counts={name:len(value['rows']) for name,value in before.items()},
            new_inbox_empty=True,old_packets_or_results_copied=False,new_resources_session=True,
            retirement_decisions_applied=0,vm_starts=0,model_calls=0)
        claim(HERE/'MIGRATION.json',receipt)
        return receipt

def freeze_and_prepare(*,receipts,user_message):
    """Authorize coordinator waiting only; enrollment still needs a new route approval."""
    if not receipts or not user_message:raise ValueError('Validation and user instruction required')
    if (HERE/'FREEZE.json').exists() or not (HERE/'MIGRATION.json').exists():
        raise RuntimeError('Need a migrated, not-yet-frozen revision')
    # Exercise the exact startup source gate before consuming an activation.
    from .manager import migration_source,verify_migration_source
    verify_migration_source()
    source_receipt=HERE/'STARTUP_SOURCE_CHECK.json'
    claim(source_receipt,dict(utc=utc(),passed=True,source=str(migration_source()),
          source_matches_preparation=migration_source()==OLD/'requests.sqlite',
          source_sha256=sha(migration_source()),model_calls=0,vm_starts=0))
    receipts=[*receipts,source_receipt]
    old_freeze=ROOT/'shared_nrp_v1_48/FREEZE.json'
    files=dict(json.loads(old_freeze.read_text())['files']);verify_files(files)
    # v1.31 inherits this original v1.20 compatibility receipt through its frozen predecessor.
    compatibility=ROOT/'shared_nrp_v1_20/validation/HARBOR_COMPATIBILITY.json'
    if files.get(str(compatibility.resolve()))!=sha(compatibility):
        raise RuntimeError('Prior freeze must bind the inherited compatibility receipt')
    runtime_files=json.loads(compatibility.read_text())['bound_runtime_files']
    verify_files(runtime_files);files.update(runtime_files)
    # v1.9: the Codex entry package (shared_nrp_v1_49/codex_adapter, by Codex) routes through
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
    old_activation=ROOT/'shared_nrp_v1_48/ACTIVATION.json'
    for path in [*HERE.rglob('*.py'),ROOT/'capacity_validation_v1/telemetry.py',*PROVIDER_LOADER,old_freeze,old_activation,compatibility,DECISION,DECISION_2,DECISION_3,DECISION_4,DECISION_5,DECISION_6,DECISION_7,DECISION_8,DECISION_9,DECISION_10,HERE/'MIGRATION.json',*map(Path,receipts)]:
        files[str(path.resolve())]=sha(path)
    claim(HERE/'FREEZE.json',{'utc':utc(),'scope':'shared_nrp_v1_49','files':files,
        'validation_receipts':list(map(str,receipts)),'new_experiment_authorized':False,
        'execution_policy':{'inventory_attempts':4,'inventory_timeout_seconds':10,'retry_delay_seconds':[2,15,30],
                            'cooperative_shutdown_seconds':2700,'max_request_seconds':2400,'stream_idle_seconds':1500,'unbounded_budget_mode':True,'foreign_container_grace_seconds':10,'termination_grace_seconds':20,
                            'stop_new_requests_before_shutdown':True,'unknown_outcomes_never_replayed':True,
                            # v1.20: per-run model routes; NRP_LIMITS bind nrp runs and every broker request only.
                            'model_routes':list(MODEL_ROUTES),'nrp_limits':dict(NRP_LIMITS),
                            'direct_provider_runs_use_broker':False}})
    session='shared-nrp-v1_49-'+sha(HERE/'FREEZE.json')[:12]
    admin=secrets.token_hex(32);keypath=RUNTIME/'registration.key'
    with keypath.open('x') as stream:stream.write(admin+'\n')
    keypath.chmod(0o600)
    prior=json.loads(old_activation.read_text())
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

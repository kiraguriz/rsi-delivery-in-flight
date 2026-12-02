"""Offline coordinator/codex execution preparation; never activates a sender or VM."""
import hashlib
import json
from pathlib import Path
import secrets
import shutil
from .common import HERE,ROOT,BASE,RUNTIME,CODEX_OUTPUT,SOCKET,claim,sha,utc,verify_files

def prepare():
    from skill_sharing_v1.prepare import verify_freeze
    original=verify_freeze(ROOT/'skill_sharing_v1/FREEZE.json')
    old=Path(original['output'])
    if (old/'CAMPAIGN_CLAIM.json').exists() or (old/'transport/transport_events.jsonl').exists():
        raise RuntimeError('Original campaign already consumed requests; do not clone its budget')
    if CODEX_OUTPUT.exists() or RUNTIME.exists():raise FileExistsError('Preserve existing coordinated preparation')
    RUNTIME.mkdir(mode=0o700);(RUNTIME/'inbox').mkdir(mode=0o700)
    CODEX_OUTPUT.mkdir(mode=0o700)
    for d in ('prepared','assets'):shutil.copytree(old/d,CODEX_OUTPUT/d)
    for f in ('ASSET_STAGING.json','PREPARED_MANIFEST.json'):shutil.copyfile(old/f,CODEX_OUTPUT/f)
    protocol=json.loads((old/'PROTOCOL.json').read_text())
    protocol['execution_amendment']={'shared_request_cap':8,'per_route_request_cap':4,
        'codex_container_memory_mb':256,'opus_container_memory_mb':2048,'container_memory_pool_mb':9216,
        'actor_admission_reserve_seconds':620,'prior_execution_version_not_started':True,
        'do_not_pool_wall_times_with_exclusive_execution':True}
    claim(CODEX_OUTPUT/'PROTOCOL.json',protocol)
    journal=BASE/'share-as-you-go-gate1/gate01/transport/transport_events.jsonl'
    records={}
    for line in journal.read_text().splitlines():
        e=json.loads(line);k=e.get('request_key');kind=e.get('kind')
        if kind=='reserved':records[k]={'input_tokens':e['input_upper'],'output_cap':e['output_cap'],'phase':'reserved'}
        elif k in records:
            if kind=='dispatch_attempted':records[k]['phase']='dispatched'
            elif kind=='response_known':records[k]['phase']='known'
            elif kind in ('stopped','local_admission_stop'):records[k]['phase']=e.get('phase','unknown')
            elif kind=='caller_cancelled_inflight':records[k]['phase']='unknown'
    unknown=[]
    for key,row in records.items():
        if row['phase'] in ('unknown','dispatched','caller_cancelled_inflight'):
            # Opaque request identity namespaced to its immutable source journal.
            unknown.append({'request_id':'legacy-opus-gate1:'+key,'input_tokens':row['input_tokens'],'output_cap':row['output_cap']})
    external={'utc':utc(),'source_path':str(journal),'source_sha256':sha(journal),'requests':unknown,
              'old_kimi_tokens':11344,'old_kimi_concurrency_slots':0,'unknowns_never_replayed':True}
    claim(HERE/'EXTERNAL_UNKNOWNS.json',external)
    copied={str(p):sha(p) for d in ('prepared','assets') for p in (CODEX_OUTPUT/d).rglob('*') if p.is_file()}
    claim(HERE/'PREPARATION.json',{'utc':utc(),'base_freeze_sha256':sha(ROOT/'skill_sharing_v1/FREEZE.json'),
          'copied_files':copied,'output':str(CODEX_OUTPUT),'original_experiment_requests':0})
    return {'copied_files':len(copied),'historical_unknown_requests':len(unknown),
            'historical_unknown_tokens':sum(x['input_tokens']+x['output_cap'] for x in unknown)}

def freeze_and_authorize(*,test_receipts,dry_run_receipts,user_message):
    if not user_message or not test_receipts or not dry_run_receipts:raise ValueError('Explicit instruction and validation evidence required')
    if (HERE/'FREEZE.json').exists():raise FileExistsError('Freeze is immutable')
    base=json.loads((ROOT/'skill_sharing_v1/FREEZE.json').read_text())
    verify_files(base['files'])
    files=dict(base['files'])
    for p in HERE.rglob('*.py'):files[str(p)]=sha(p)
    for p in CODEX_OUTPUT.rglob('*'):
        if p.is_file():files[str(p)]=sha(p)
    for p in [ROOT/'skill_sharing_v1/FREEZE.json',HERE/'PREPARATION.json',HERE/'EXTERNAL_UNKNOWNS.json',*map(Path,test_receipts),*map(Path,dry_run_receipts)]:
        if not p.is_file() or p.is_symlink():raise RuntimeError('Validation/input missing')
        files[str(p.resolve())]=sha(p)
    external=json.loads((HERE/'EXTERNAL_UNKNOWNS.json').read_text())
    if sha(external['source_path'])!=external['source_sha256']:raise RuntimeError('Legacy journal changed; inspect before freeze')
    files[external['source_path']]=external['source_sha256']
    freeze={'utc':utc(),'scope':'shared_nrp_v1','files':files,
            'unit_test_receipts':list(map(str,test_receipts)),'dry_run_receipts':list(map(str,dry_run_receipts))}
    claim(HERE/'FREEZE.json',freeze)
    session='shared-nrp-v1-'+sha(HERE/'FREEZE.json')[:12]
    nonce=secrets.token_hex(32)
    approval={'authorized':True,'scope':'shared_codex_run_once','route':'codex','run_id':'codex-skill-gate2',
        'session_id':session,'output':str(CODEX_OUTPUT),'socket':str(SOCKET),
        'resources_db':str(RUNTIME/'resources.sqlite'),'connection_nonce':nonce,
        'confirmation':{'user_message':user_message,'prior_launch_authorization':'完全准备之后允许启动实验'},
        'files':{str(HERE/'FREEZE.json'):sha(HERE/'FREEZE.json'),**files},
        'budget':{'requests':839,'input_tokens':12887040,'output_tokens':6873088,'wall_seconds':36000,'cleanup_seconds':3600},
        'input_cap':15360,'output_cap':8192,'previous_run_not_started':True}
    ap=HERE/'CODEX_APPROVAL.json';claim(ap,approval)
    admin=secrets.token_hex(32);keypath=RUNTIME/'registration.key'
    with keypath.open('x') as f:f.write(admin+'\n')
    keypath.chmod(0o600)
    cfg={'authorized':True,'scope':'shared_nrp_activation_once','session_id':session,
        'confirmation':{'user_message':user_message},'freeze_path':str(HERE/'FREEZE.json'),'freeze_sha256':sha(HERE/'FREEZE.json'),
        'runtime':str(RUNTIME),'resources_db':str(RUNTIME/'resources.sqlite'),'socket':str(SOCKET),
        'model_assets':str(CODEX_OUTPUT/'assets/model'),
        'legacy_exit_receipt':str(BASE/'share-as-you-go-gate1/gate01/EXIT_RECEIPT.json'),
        'external_unknown_manifest':str(HERE/'EXTERNAL_UNKNOWNS.json'),
        'initial_approvals':[str(ap)],'allowed_approvals':{str(ap):sha(ap)},
        'admin_key_path':str(keypath),'admin_key_sha256':hashlib.sha256(admin.encode()).hexdigest()}
    claim(HERE/'ACTIVATION.json',cfg)
    return {'frozen_files':len(files),'session_id':session,'activation':str(HERE/'ACTIVATION.json'),
            'opus_new_run_authorized':False,'codex_budget_unchanged':True}

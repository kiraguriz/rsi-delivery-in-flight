"""Create a reviewable inert template; signed approval only after final consent."""
import json
from pathlib import Path
import secrets
from rsiagent_return_v3.records import claim,sha,utc
from . import protocol as p
from .adapter import BUDGET


def template(run_id='opus-sup1'):
    plan=p.load_plan();freeze=p.HERE/'FREEZE.json'
    a=dict(authorized=False,final_user_approval=False,route='opus',scope='shared_opus_run_once',
      opus_runner=p.RUNNER,run_id=run_id,output=str(p.BASE/run_id),core_package=p.CORE,
      confirmation=dict(user_message='',utc=''),budget_mode='unbounded',budget=BUDGET,
      container_memory_mb=2048,container_limit=6,api_inflight_cap=4,
      six_container_memory_overcommit_authorized=False,input_cap=p.INPUT_CAP,output_cap=p.OUTPUT_CAP,
      provider_profile=dict(path=p.PROFILE.path,sha256=p.PROFILE.sha256),model_route='direct_provider',
      direct_model_provider_allowed=True,cpa_limits=plan['limits'],shared_ceiling_usd=20.0,
      shared_ceiling_increase_authorized=False,user_explicit_shared_ceiling_usd=None,
      ledger_path=p.PROFILE.raw['budget']['ledger_file'],files={},
      session_id=None,socket=None,resources_db=None,coordinator_freeze_sha256=None,adapter_sha256=None,
      entrypoint=dict(module=p.RUNNER+'.adapter',freeze_path=str(freeze),freeze_sha256=None))
    from . import supplement
    a.update(supplement=dict(path=str(supplement.MANIFEST),sha256=sha(supplement.MANIFEST))
             if supplement.MANIFEST.exists() else {},model_budget_run_id='opus-six1',scope_root=str(supplement.SCOPE_ROOT))
    if supplement.MANIFEST.exists():
        retained=json.loads(supplement.MANIFEST.read_text())
        a.update(retained_unknown_api_slots=retained['retained_unknown_api_slots'],
                 api_active_capacity=retained['active_api_capacity'],
                 retained_unknown_request_ids=[r['id'] for r in retained['retained_unknown_requests']],
                 supplement_limits=retained['incremental_limits'])
    if freeze.exists():
        f=json.loads(freeze.read_text());a['files']=dict(f['files'],**{str(freeze):sha(freeze)})
        a['entrypoint']['freeze_sha256']=sha(freeze)
    return a


def write(confirmation,*,run_id='opus-sup1'):
    """The caller must supply the final explicit user approval; never called in preparation."""
    if (confirmation.get('final_user_approval') is not True or not confirmation.get('user_message')
            or confirmation.get('user_explicit_shared_ceiling_usd')!=20.0
            or confirmation.get('cpa_limits')!=p.load_plan()['limits']):
        raise RuntimeError('Final approval must explicitly cover full limits and the $20 historical shared ledger ceiling')
    a=template(run_id);f=p.HERE/'FREEZE.json'
    if not f.is_file():raise RuntimeError('Freeze the reviewed runner before signing')
    activation=json.loads((p.ROOT/p.CORE/'ACTIVATION.json').read_text())
    a.update(authorized=True,final_user_approval=True,six_container_memory_overcommit_authorized=True,
      confirmation=dict(user_message=confirmation['user_message'],utc=utc()),
      shared_ceiling_increase_authorized=True,user_explicit_shared_ceiling_usd=20.0,
      adapter_sha256=sha(p.ROOT/p.CORE/'opus_adapter.py'),session_id=activation['session_id'],
      socket=activation['socket'],resources_db=activation['resources_db'],
      coordinator_freeze_sha256=activation['freeze_sha256'],connection_nonce=secrets.token_hex(32))
    if Path(a['output']).exists():raise RuntimeError('Run ID already consumed')
    from .adapter import preflight
    preflight(a)
    path=p.BASE/'opus-approvals'/(run_id+'.json');claim(path,a);path.chmod(0o600)
    return path


if __name__=='__main__':
    path=p.HERE/'APPROVAL_TEMPLATE.json'
    path.write_text(json.dumps(template(),ensure_ascii=False,indent=2)+'\n')
    print(path)

import json
import secrets
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p


def write():
    config=json.loads((p.ROOT/p.CORE/'ACTIVATION.json').read_text())
    freeze=p.HERE/'FREEZE.json'; frozen=json.loads(freeze.read_text())
    output=p.BASE/p.RUN_ID
    if output.exists():raise RuntimeError('Calibration identity already consumed')
    approval=dict(authorized=True,route='opus',scope='shared_opus_run_once',opus_runner=p.RUNNER,
        run_id=p.RUN_ID,output=str(output),core_package=p.CORE,
        confirmation=dict(user_message=p.AUTHORIZATION,utc=utc()),
        entrypoint=dict(module=p.RUNNER+'.adapter',freeze_path=str(freeze),freeze_sha256=sha(freeze)),
        adapter_sha256=sha(p.ROOT/p.CORE/'opus_adapter.py'),session_id=config['session_id'],
        socket=config['socket'],resources_db=config['resources_db'],coordinator_freeze_sha256=config['freeze_sha256'],
        budget_mode='unbounded',budget=dict(requests=None,input_tokens=None,output_tokens=None,wall_seconds=None),
        container_memory_mb=2048,input_cap=p.PROFILE.input_hard_cap,output_cap=p.PROFILE.output_cap,
        provider_profile=dict(path=p.PROFILE.path,sha256=p.PROFILE.sha256),model_route='direct_provider',
        direct_model_provider_allowed=True,connection_nonce=secrets.token_hex(32),cpa_limits=p.LIMITS,
        files=dict(frozen['files'],**{str(freeze):sha(freeze)}))
    path=p.BASE/'opus-approvals'/(p.RUN_ID+'.json');claim(path,approval);path.chmod(0o600)
    return path


if __name__=='__main__':print(write())

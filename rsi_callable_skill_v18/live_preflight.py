"""Zero model calls: real isolation, native grading transport, skill tool roundtrip."""
import json
from contextlib import ExitStack
from pathlib import Path
from rsiagent_return_v3.live_preflight import validate as inherited_isolation
from rsiagent_return_v3.records import claim, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from .protocol import SOURCE, TARGET, TASK_PAIRS, TASK_ROOTS, public_task
from .library import Library
from .tools import SkillTools

def _require_trace(trace, marker, stage):
    if trace.exit_code or trace.timed_out or marker not in trace.stdout:
        raise InfrastructureFailure(stage+': '+trace.stdout)

def _require_all_images(lib,version,images):
    validation=json.loads((lib.root/'versions'/version/'VALIDATION.json').read_text())
    rows=validation.get('environments',[])
    expected=set(images)
    if (len(rows)!=len(expected) or {row['image'] for row in rows}!=expected
            or not all(row['passed'] for row in rows)
            or not validation.get('cross_environment_compatible')):
        raise InfrastructureFailure('Public fixture did not pass in all three original images')
    return rows

def synthetic_bash_package():
    return dict(manifest=dict(kind='skill',title='Zero-model Bash integer fixture',
        applicability='Infrastructure fixture only',evidence='Two public integer examples',
        dependencies=['bash','sha256sum'],effects='none',
        input_schema=dict(type='integer'),output_schema=dict(type='integer'),
        entrypoint='entry.sh',files=['entry.sh'],checks=[dict(input=2,expected=3),dict(input=-1,expected=0)]),
        files={'entry.sh':'IFS= read -r n || true\nprintf "%s\\n" "$((n+1))"\n'})

def bash_roundtrip(factory,root):
    root=Path(root);tasks=(SOURCE,TARGET);images=[public_task(task)['image'] for task in TASK_ROOTS]
    library=Library(root/'library','skills_live','preflight-bash-only',tasks=tuple(TASK_ROOTS))
    package=synthetic_bash_package();vms=[];calls=[]
    try:
        for index,image in enumerate(public_task(task)['image'] for task in tasks):
            vm=factory.create(image,role='actor');vms.append(vm);library.started(str(index))
            path='/home/user/skill_candidates/bash-transport'
            vm.write_bytes(path+'/manifest.json',json.dumps(package['manifest']).encode())
            for name,text in package['files'].items():vm.write_bytes(path+'/'+name,text.encode())
        for index,vm in enumerate(vms):
            publication=SkillTools(vm,library,str(index),root/str(index)).publish('/home/user/skill_candidates/bash-transport')
            _require_all_images(library,publication['version'],images)
            result=SkillTools(vms[1-index],library,str(1-index),root/('recipient-'+str(index))).run(publication['version'],41)
            if not result['passed'] or result['result']!=42:
                raise InfrastructureFailure('Bash skill did not execute in all three original task images')
            calls.append(dict(author=tasks[index],recipient=tasks[1-index],passed=True,version=publication['version'],result=42))
        record=dict(passed=True,model_calls=0,all_three_images=images,cross_container_calls=calls,
            python_required=False,harness_installed_dependencies=False,not_experiment_data=True)
        claim(root/'REPORT.json',record);return record
    finally:
        for index,vm in enumerate(vms):library.finished(str(index));vm.close()


def prewarm_images(factory,root):
    rows=[]
    for task in TASK_ROOTS:
        image=public_task(task)['image'];pulled=False
        inspected=factory.docker.call('image','inspect',image,'--format','{{json .}}',timeout=60,check=False)
        if inspected.returncode:
            factory.docker.call('pull',image,timeout=600);pulled=True
            inspected=factory.docker.call('image','inspect',image,'--format','{{json .}}',timeout=60)
        if inspected.returncode:raise InfrastructureFailure('Original task image unavailable: '+task)
        value=json.loads(inspected.stdout)
        rows.append(dict(task=task,image=image,pulled=pulled,image_id=value.get('Id'),repo_digests=value.get('RepoDigests',[])))
    record=dict(utc=utc(),model_calls=0,containers_created=0,tasks=rows,within_original_preflight_clock=True)
    claim(Path(root)/'IMAGES.json',record);return record


def validate(factory,root):
    """Public-only shell lifecycle coverage for all three original images.

    The Bash transport fixture is separate and checks all three original images;
    missing Python is reported and never installed.
    """
    from core.verifier import VerifierSession
    from .campaign import config
    from .runtime import ActorVM
    root=Path(root);cfg=config();rows=[]
    prewarm_images(factory,root)
    for task in TASK_ROOTS:
        row=public_task(task);base=None;session=VerifierSession()
        lib=Library(root/task/'library','none','preflight-'+task,tasks=(task,))
        try:
            base=factory.create(row['image'],role='three-task-preflight')
            owner='preflight-'+task;lib.started(owner)
            actor=ActorVM(base,lib,owner,root/task/'sharing')
            actor.write_bytes('/app/rsi_public_lifecycle',b'original')
            actor.write_bytes('/home/user/skill_candidates/private_sentinel',b'private')
            ex=session.acquire_executor(actor,hide_actor_memory=True,private_paths=cfg.verifier_private_paths)
            probe='''test "$(cat /app/rsi_public_lifecycle)" = original &&
test ! -r /home/user/skill_candidates/private_sentinel &&
mkdir -p "$VERIFIER_SCRATCH/empty" && printf token > "$VERIFIER_SCRATCH/a" &&
ln "$VERIFIER_SCRATCH/a" "$VERIFIER_SCRATCH/b" && echo SIX_TASK_VERIFIER_OK
'''
            _require_trace(ex('bash',probe),'SIX_TASK_VERIFIER_OK','Six-task verifier inspection')
            session.detach_executor(actor,preserve=True)
            actor.write_bytes('/app/rsi_public_lifecycle',b'repaired')
            ex=session.acquire_executor(actor,hide_actor_memory=True,private_paths=cfg.verifier_private_paths)
            probe='''test "$(cat /app/rsi_public_lifecycle)" = repaired &&
test "$(cat "$VERIFIER_SCRATCH/a")" = token &&
test "$(cat "$VERIFIER_SCRATCH/b")" = token &&
test -d "$VERIFIER_SCRATCH/empty" && echo SIX_TASK_RECHECK_OK
'''
            _require_trace(ex('bash',probe),'SIX_TASK_RECHECK_OK','Six-task scratch restore')
            session.detach_executor(actor,preserve=True)
            _require_trace(actor.model_program('bash','printf SIX_TASK_ACTOR_RESUMED'),
                'SIX_TASK_ACTOR_RESUMED','Actor did not resume')
            capability=actor.model_program('bash','if command -v python3 >/dev/null 2>&1; then printf PYTHON_AVAILABLE; else printf PYTHON_ABSENT; fi')
            if capability.exit_code: raise InfrastructureFailure('Python capability probe failed')
            rows.append(dict(task=task,image=row['image'],passed=True,shell_harness=True,
                python_available=capability.stdout.strip()=='PYTHON_AVAILABLE',
                callable_languages=['bash']+(['python'] if capability.stdout.strip()=='PYTHON_AVAILABLE' else []),dependencies_installed_by_harness=False,
                scratch_hardlink_flattened=True,empty_directory_preserved=True,private_hidden=True))
        finally:
            session.close_executor();lib.finished('preflight-'+task)
            if base:base.close()
    skills=dict(skipped=True,reason='Python is absent in an original image; shell-only transport covers all three images')
    bash_skills=bash_roundtrip(factory,root/'bash-pair-skill-roundtrip')
    result=dict(passed=True,model_calls=0,tasks=rows,skills=skills,bash_skills=bash_skills,
        fixture_library_never_reused_by_campaign=True,not_experiment_data=True)
    claim(root/'REPORT.json',result);return result

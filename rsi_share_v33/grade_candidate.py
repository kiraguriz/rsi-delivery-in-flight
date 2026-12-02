"""Candidate images outlive disposable guest cleanup until a durable native grade."""
import json
from pathlib import Path
import re
import uuid

from rsiagent_return_v3.records import claim, sha, tree, utc


def pin(vm, root, public_lock):
    factory=vm.factory;root=Path(root);public_lock=Path(public_lock)
    if not hasattr(factory,'docker'):
        return None  # Directory-only native dryrun; covered separately with a Docker fixture.
    factory.guard()
    tag='rsi-grade-candidate:'+factory.run_id+'-'+uuid.uuid4().hex
    intent=dict(utc=utc(),image_tag=tag,container=vm.name,run_id=factory.run_id,
                public_lock_path=str(public_lock),public_lock_sha256=sha(public_lock),grade_only=True,
                disposable_factory_cleanup_must_not_delete=True)
    # Intent is durable BEFORE commit. Even a lost commit reply leaves an owned,
    # uniquely named candidate to inspect, without replaying an Actor/model call.
    claim(root/'GRADE_CANDIDATE_INTENT.json',intent)
    factory.docker.call('commit','--pause=true',vm.name,tag,timeout=600)
    result=factory.docker.call('image','inspect',tag,'--format','{{.Id}}')
    image_id=result.stdout.decode().strip()
    if re.fullmatch(r'sha256:[0-9a-f]{64}',image_id) is None:
        raise RuntimeError('Candidate image identity could not be verified; preserve intent and image')
    value=dict(intent,image_id=image_id)
    # Deliberately never added to factory.images: factory.close() owns only
    # disposable snapshots. This candidate has its own durable lifecycle.
    claim(root/'GRADE_CANDIDATE.json',value)
    return value


def release(vm, root, candidate, *, synthetic_preflight=False):
    if candidate is None:return
    root=Path(root);lock=Path(candidate['public_lock_path'])
    if sha(lock)!=candidate['public_lock_sha256']:
        raise RuntimeError('Candidate public lock changed; do not delete it')
    if synthetic_preflight:
        if json.loads(lock.read_text()).get('synthetic_zero_model_preflight') is not True:
            raise RuntimeError('An ungraded real candidate may not be discarded')
    else:
        result=json.loads((root/'RESULT.json').read_text())
        reward=(result.get('score',{}).get('rewards') or {}).get('reward')
        if result.get('state')!='scored' or type(reward) not in (int,float) or reward not in (0,1):
            raise RuntimeError('Only a durable native grade releases its candidate')
    factory=vm.factory
    actual=factory.docker.call('image','inspect',candidate['image_tag'],'--format','{{.Id}}')
    if actual.stdout.decode().strip()!=candidate['image_id']:
        raise RuntimeError('Candidate image no longer matches; preserve it for audit')
    factory.docker.call('image','rm',candidate['image_tag'],timeout=180)
    absent=factory.docker.call('image','inspect',candidate['image_tag'],check=False)
    evidence=absent.stderr.decode(errors='replace').lower()
    if absent.returncode==0 or not ('no such image' in evidence or 'no such object' in evidence):
        raise RuntimeError('Candidate image absence was not proven after release')
    claim(root/'GRADE_CANDIDATE_RELEASED.json',dict(utc=utc(),image_tag=candidate['image_tag'],
          image_id=candidate['image_id'],public_lock_sha256=candidate['public_lock_sha256'],
          after_durable_native_result=not synthetic_preflight,synthetic_preflight_discard=synthetic_preflight))


def grade_only(factory, source_root, output, bank, *, grader, guard):
    """A new registered cleanup/grade session, zero Actor/Verifier/model calls.

    The old attempt stays immutable. A new result references the exact old image
    and public lock. The caller must bind this source in a new signed manifest.
    """
    source_root=Path(source_root);output=Path(output)
    bound=source_root/'GRADE_CANDIDATE.json'
    candidate=json.loads((bound if bound.exists() else source_root/'GRADE_CANDIDATE_INTENT.json').read_text())
    public_lock=Path(candidate['public_lock_path'])
    if public_lock!=source_root/'PUBLIC_LOCK.json' or sha(public_lock)!=candidate['public_lock_sha256']:
        raise RuntimeError('Grade-only source public lock differs')
    if (source_root/'RESULT.json').exists():
        raise RuntimeError('A scored attempt must not be graded again')
    guard()
    image=factory.docker.call('image','inspect',candidate['image_tag'],'--format','{{.Id}}')
    actual_id=image.stdout.decode().strip()
    if re.fullmatch(r'sha256:[0-9a-f]{64}',actual_id) is None or candidate.get('image_id',actual_id)!=actual_id:
        raise RuntimeError('Grade-only immutable image is missing or changed')
    if 'image_id' not in candidate:
        candidate=dict(candidate,image_id=actual_id)
        claim(output/'GRADE_ONLY_RECONCILED_CANDIDATE.json',dict(utc=utc(),candidate=candidate,
              source_intent_sha256=sha(source_root/'GRADE_CANDIDATE_INTENT.json'),lost_commit_ack_reconciled=True))
    from explore.practice_loop import _read_memory_tree
    from . import protocol as p
    if tree(bank)!=json.loads(public_lock.read_text()).get('attached_memory',{}):
        raise RuntimeError('Grade-only frozen memory differs from the original public lock')
    volume=factory.memory_volume(p.IMAGE,_read_memory_tree(str(bank)))
    claim(output/'GRADE_ONLY_BOUND.json',dict(utc=utc(),source_root=str(source_root),
          candidate=candidate,bank_manifest=tree(bank),
          actor_replayed=False,model_calls=0))
    vm=factory.create(candidate['image_tag'],role='target',memory_volume=volume,restoring=True)
    try:
        score=grader(vm,output/'grading',public_lock)
        reward=(score.get('rewards') or {}).get('reward')
        if type(reward) not in (int,float) or reward not in (0,1):
            raise RuntimeError('Grade-only native reward is missing; preserve candidate')
        position=json.loads((source_root/'START.json').read_text())['position']
        claim(output/'RESULT.json',dict(state='scored',position=position,score=score,
              grade_only_source=str(source_root),public_lock_sha256=candidate['public_lock_sha256'],model_calls=0))
        vm.close()
        release(vm,output,candidate)
        return dict(state='scored',result_path=str(output/'RESULT.json'),model_calls=0)
    finally:vm.close()

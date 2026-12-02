"""Idempotent harness evidence copies; HTTP/model requests are never retried."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import uuid
import subprocess
from rsiagent_return_v3.records import event

SCRIPT='''set -eu
parent=${1%/*}
[ -d "$parent" ] && [ ! -L "$parent" ]
mkdir -- "$2"
trap 'rm -rf -- "$2"' EXIT
tar -xzf - -C "$2"
rm -rf -- "$1"
mv -- "$2" "$1"
printf 'RSI_EVIDENCE_PUSH_OK\\n'
'''


def archive(root):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():raise ValueError('Evidence root must be a real directory')
    buf=io.BytesIO();count=0
    with tarfile.open(fileobj=buf,mode='w:gz') as tar:
        for path in sorted(root.rglob('*')):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError('Evidence transport requires regular files and directories')
            relative=path.relative_to(root).as_posix()
            info=tarfile.TarInfo(relative);info.mode=path.stat().st_mode & 0o777
            if path.is_dir():info.type=tarfile.DIRTYPE;tar.addfile(info)
            else:
                data=path.read_bytes();info.size=len(data);tar.addfile(info,io.BytesIO(data));count+=1
    return buf.getvalue(),count


def push_dir(vm,host_dir,guest_path):
    from explore.commit import push_dir as original
    from explore.practice_loop import ACTOR_EXECUTION_EVIDENCE
    if guest_path!=ACTOR_EXECUTION_EVIDENCE or not hasattr(getattr(vm,'factory',None),'docker'):
        return original(vm,host_dir,guest_path)
    guard=getattr(vm.factory,'guard',None)
    if guard is not None:guard()
    payload,count=archive(host_dir)
    manifest=Path(host_dir)/'SHA256SUMS'
    expected=hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest.is_file() else None
    for attempt in (1,2):
        if guard is not None:guard()
        staging=guest_path+'.transfer-'+uuid.uuid4().hex
        try:
            result=vm.factory.docker.call('exec','-i',vm.name,'sh','-c',SCRIPT,'sh',guest_path,staging,
                                          data=payload,timeout=180,check=False)
            code=result.returncode;stderr=result.stderr.decode(errors='replace')[:1000]
            ok=code==0 and b'RSI_EVIDENCE_PUSH_OK\n' in result.stdout
        except (OSError,subprocess.TimeoutExpired) as exc:
            code=None;stderr=type(exc).__name__;ok=False
        verified_after_lost_ack=False
        if not ok and expected is not None and hasattr(vm,'run_command'):
            if guard is not None:guard()
            try:
                # The original exact file/directory/hash verifier is the proof.
                # No Actor program, grader or model call is replayed.
                from .tb2 import verify_actor_evidence
                verify_actor_evidence(vm,dict(path=str(host_dir),manifest_sha256=expected))
                ok=verified_after_lost_ack=True
            except (OSError,subprocess.TimeoutExpired):
                pass
            except Exception as exc:
                from explore.practice_loop import PracticeInfrastructureError
                if not isinstance(exc,PracticeInfrastructureError):raise
        event(vm.factory.output/'EVIDENCE_TRANSPORT.jsonl','actor_execution_evidence_transfer',
              container=vm.name,destination=guest_path,archive_sha256=hashlib.sha256(payload).hexdigest(),
              archive_bytes=len(payload),files=count,returncode=code,stderr=stderr,passed=ok,
              transfer_attempt=attempt,retried=attempt>1,verified_after_lost_ack=verified_after_lost_ack,
              retry_scope='same immutable harness archive only; no program/model replay')
        if ok:return True
        if expected is None:break
    return False

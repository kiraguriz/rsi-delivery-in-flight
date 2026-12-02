"""Offline preparation and explicit, separately invoked freeze/authorization.

No network, subprocess, Docker or VM operations. Preparing is not authorization.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil

from .common import HERE, ROOT, RUNTIME, SCOPE, claim, sha, utc
from .protocol import make_protocol
from .tasks import TASK_IDS, materialize_private, materialize_public

MODEL_FILES = ("tokenizer.json", "chat_template.jinja")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _tree(root):
    root = Path(root)
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise RuntimeError("Symlink forbidden in frozen inputs: " + str(path))
        if path.is_file():
            result[str(path.resolve())] = sha(path)
    return result


def prepare(output=RUNTIME, *, source_runtime=None, staging_manifest=None):
    """Create one new offline prepared tree; refuse reuse/overwrite of prior work."""
    output = Path(output).resolve()
    staging_manifest = Path(staging_manifest or ROOT/"nonsecurity_screen2/ASSET_STAGING.json").resolve()
    staging = _read(staging_manifest)
    source_runtime = Path(source_runtime or staging["runtime_root"]).resolve()
    model_sources = {}
    # Verify every source BEFORE touching output. Never copy native tests/solutions.
    for name in MODEL_FILES:
        source = source_runtime/"assets/model"/name
        expected = staging["model_assets"][name]
        if source.is_symlink() or sha(source) != expected["sha256"]:
            raise RuntimeError("Source model asset hash mismatch: " + str(source))
        if "bytes" in expected and source.stat().st_size != expected["bytes"]:
            raise RuntimeError("Source model asset size mismatch: " + str(source))
        model_sources[name] = {"path":str(source),"sha256":expected["sha256"],
                               "repo":expected.get("repo"),"revision":expected.get("revision")}
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Preparation output must be empty: " + str(output))
    output.mkdir(parents=True,exist_ok=True)
    protocol = make_protocol()
    claim(output/"PROTOCOL.json",protocol)
    for task_id in TASK_IDS:
        materialize_public(task_id,output/"prepared/public"/task_id)
        materialize_private(task_id,output/"prepared/private"/task_id)
    assets = output/"assets/model"
    assets.mkdir(parents=True)
    for name, source in model_sources.items():
        shutil.copyfile(source["path"],assets/name)
        if sha(assets/name) != source["sha256"]:
            raise RuntimeError("Copied model asset changed")
    provenance = {"schema":1,"utc":utc(),"source_manifest":str(staging_manifest),
                  "source_manifest_sha256":sha(staging_manifest),"model_assets":model_sources,
                  "copied_files":_tree(assets),"network_used":False}
    claim(output/"ASSET_STAGING.json",provenance)
    manifest = {"schema":1,"utc":utc(),"task_ids":list(TASK_IDS),
                "task_builder":str(HERE/"tasks.py"),"task_builder_sha256":sha(HERE/"tasks.py"),
                "files":_tree(output/"prepared"),"visibility":"public and host-only private trees remain separate"}
    claim(output/"PREPARED_MANIFEST.json",manifest)
    return {"output":str(output),"tasks":len(TASK_IDS),"prepared_files":len(manifest["files"]),
            "protocol_sha256":sha(output/"PROTOCOL.json"),"model_asset_count":len(MODEL_FILES)}


def _evidence(paths):
    result=[]
    for raw in paths:
        path=Path(raw).resolve()
        if path.is_symlink() or not path.is_file() or path.stat().st_size==0:
            raise RuntimeError("Nonempty evidence file required: " + str(path))
        result.append({"path":str(path),"sha256":sha(path)})
    return result


def verify_prepared(output):
    output=Path(output).resolve()
    if _read(output/"PROTOCOL.json") != make_protocol():
        raise RuntimeError("Prepared protocol differs from current code/draft")
    manifest=_read(output/"PREPARED_MANIFEST.json")
    if manifest["task_ids"] != list(TASK_IDS) or manifest["task_builder_sha256"] != sha(HERE/"tasks.py"):
        raise RuntimeError("Prepared tasks differ from current task builder")
    if manifest["files"] != _tree(output/"prepared"):
        raise RuntimeError("Prepared public/private tree changed")
    assets=_read(output/"ASSET_STAGING.json")
    if sha(assets["source_manifest"]) != assets["source_manifest_sha256"]:
        raise RuntimeError("Asset staging source manifest changed")
    if assets["copied_files"] != _tree(output/"assets/model"):
        raise RuntimeError("Prepared model assets changed")
    for source in assets["model_assets"].values():
        if sha(source["path"]) != source["sha256"]:
            raise RuntimeError("Original source asset changed")
    return True


def freeze(output=RUNTIME, *, test_results, dry_run_results, freeze_path=None,
           package_dir=None, shared_root=None):
    """Freeze only when called after final checks; test/dry-run receipt paths required.

    The caller checks evidence says PASS. This function binds exact receipt bytes,
    not a guessed text format. No freeze is generated by prepare() or import.
    package_dir/shared_root permit isolated temporary-tree unit tests.
    """
    output=Path(output).resolve()
    package=Path(package_dir or HERE).resolve()
    shared=Path(shared_root or ROOT).resolve()
    path=Path(freeze_path or package/"FREEZE.json").resolve()
    if path.exists():
        raise FileExistsError("Existing freeze is immutable")
    if not test_results or not dry_run_results:
        raise RuntimeError("Final tests and complete dry-run receipts required")
    verify_prepared(output)
    tests, dryruns = _evidence(test_results),_evidence(dry_run_results)
    files={str(p.resolve()):sha(p) for p in sorted(package.rglob("*.py")) if p.is_file()}
    if not files:
        raise RuntimeError("Route Python sources absent")
    files.update(_tree(output/"prepared"))
    files.update(_tree(output/"assets/model"))
    required=[output/"PROTOCOL.json",output/"PREPARED_MANIFEST.json",output/"ASSET_STAGING.json",
              shared/"skill_sharing_plan_20261024/PROTOCOL_DRAFT.json",
              shared/"skill_sharing_plan_20261024/TASK_DRAFT.json",
              shared/"nrp_api_v1/nrp_client.py",shared/"nonsecurity_screen2/model.py"]
    transport=shared/"continuous_memory_executor_v2_1_1"
    top_python=list(sorted(transport.glob("*.py")))
    if not top_python:
        raise RuntimeError("Shared transport Python sources absent")
    required.extend(top_python)
    ledger_path=transport/"NRP_CARRYOVER_LEDGER.json"
    ledger=_read(ledger_path)
    required.append(ledger_path)
    for entry in ledger["entries"]:
        if entry.get("replay_forbidden") is not True or entry.get("concurrency_slots")!=0 or entry.get("concurrency_reservation_tokens")!=0:
            raise RuntimeError("Carryover ledger must prohibit replay without holding capacity")
        source=shared/entry["source_job"]
        if sha(source)!=entry["source_job_sha256"]:
            raise RuntimeError("Carryover source hash mismatch")
        required.append(source)
    provenance=_read(output/"ASSET_STAGING.json")
    required.append(Path(provenance["source_manifest"]))
    required.extend(Path(s["path"]) for s in provenance["model_assets"].values())
    required.extend(Path(e["path"]) for e in tests+dryruns)
    for item in required:
        if item.is_symlink() or not item.is_file():
            raise RuntimeError("Frozen input missing or symlink: " + str(item))
        files[str(item.resolve())]=sha(item)
    for p in package.rglob("*.py"):
        if p.is_symlink():
            raise RuntimeError("Python source symlink forbidden")
    if str(path) in files:
        raise RuntimeError("Freeze cannot hash itself")
    result={"schema":1,"utc":utc(),"scope":SCOPE,"output":str(output),
            "protocol_sha256":sha(output/"PROTOCOL.json"),"files":files,
            "test_results":tests,"dry_run_results":dryruns,
            "carryover_ledger":str(ledger_path),"permanent_prior_charge_tokens":11344,
            "prior_charge_in_this_run_budget":False}
    claim(path,result)
    return result


def verify_freeze(freeze_path):
    frozen=_read(freeze_path)
    if frozen.get("scope")!=SCOPE or not frozen.get("files"):
        raise RuntimeError("Wrong or empty freeze")
    for raw,expected in frozen["files"].items():
        if sha(raw)!=expected:
            raise RuntimeError("Frozen file changed: " + raw)
    return frozen


def authorize(user_message, output=RUNTIME, *, freeze_path=None, approval_path=None,
              supervisor_path=None):
    """Bind explicit human authorization to exact frozen bytes, without launching.

    user_message must be the actual latest user instruction supplied by the caller.
    This function does not infer authorization from a nonempty sentence.
    """
    if not isinstance(user_message,str) or not user_message.strip():
        raise ValueError("Explicit original user authorization text required")
    output=Path(output).resolve()
    freeze_path=Path(freeze_path or HERE/"FREEZE.json").resolve()
    approval_path=Path(approval_path or HERE/"LIVE_APPROVAL.json").resolve()
    supervisor_path=Path(supervisor_path or HERE/"SUPERVISOR_CONFIG.json").resolve()
    if approval_path.exists() or supervisor_path.exists():
        raise FileExistsError("Authorization files already exist; no replacement")
    frozen=verify_freeze(freeze_path)
    if Path(frozen["output"]).resolve()!=output:
        raise RuntimeError("Authorization output mismatch")
    protocol=_read(output/"PROTOCOL.json")
    budget={"requests":protocol["model_calls_max"],"tokens":protocol["tokens_reserved_max"],
            "wall_seconds":protocol["work_seconds"],"cleanup_seconds":protocol["cleanup_seconds"]}
    if budget!={"requests":839,"tokens":19760128,"wall_seconds":36000,"cleanup_seconds":3600}:
        raise RuntimeError("This authorization tool accepts only the exact gate budget")
    approval={"schema":1,"utc":utc(),"authorized":True,"scope":SCOPE,"confirmation":{"user_message":user_message},
              "output":str(output),"freeze_sha256":sha(freeze_path),"protocol_sha256":sha(output/"PROTOCOL.json"),
              "model":protocol["model"],"budget":budget,"containers":4,
              "tokenizer_sha256":sha(output/"assets/model/tokenizer.json"),
              "template_sha256":sha(output/"assets/model/chat_template.jinja")}
    claim(approval_path,approval)
    base=output.parent
    # The launcher requires exact configured project paths and the shared venv.
    config={"schema":1,"authorized":True,"scope":SCOPE,"confirmation":{"user_message":user_message},
            "output":str(output),"containers":4,"hard_deadline_seconds":39600,
            "approval_path":str(approval_path),"freeze_path":str(freeze_path),
            "lock_path":str(base/"DUAL_APPROACH.lock"),"cwd":str(ROOT),
            "command":[str(base/"venv/bin/python"),"-B","-m","skill_sharing_v1.runner","--live","--output",str(output)],
            "bindings":{str(approval_path):sha(approval_path),str(freeze_path):sha(freeze_path)}}
    claim(supervisor_path,config)
    return {"approval_path":str(approval_path),"supervisor_path":str(supervisor_path),"scope":SCOPE}


def main():
    parser=argparse.ArgumentParser(description="Offline preparation only; no automatic freeze or launch")
    parser.add_argument("--output",type=Path,default=RUNTIME)
    args=parser.parse_args()
    print(json.dumps(prepare(args.output),ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()

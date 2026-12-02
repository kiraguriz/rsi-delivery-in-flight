"""Pinned assets, bounded request budget and execution freeze; no model calls."""
import argparse
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path

from .common import HERE, RUN_ROOT, save, utc

COMMIT = "69671fbaac6d67a7ef0dfec016cc38a64ef7a77c"
REPO = "https://github.com/laude-institute/terminal-bench-2"


def materialize(task_names):
    """Native tests are opaque files; never return their contents to a model."""
    url = f"https://codeload.github.com/laude-institute/terminal-bench-2/tar.gz/{COMMIT}"
    with urllib.request.urlopen(url, timeout=60) as response:
        blob = response.read(512 * 1024**2 + 1)
    if len(blob) > 512 * 1024**2:
        raise ValueError("Task archive too large")
    dest = RUN_ROOT / "tasks"
    records = []
    total = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        for member in tar:
            parts = Path(member.name).parts[1:]
            if len(parts) < 2 or parts[0] not in task_names:
                continue
            if parts[1] not in {"instruction.md", "task.toml", "environment", "tests"}:
                continue
            if ".." in parts or member.issym() or member.islnk():
                raise ValueError("Unsafe task archive member")
            if not member.isfile():
                continue
            total += member.size
            if member.size > 128 * 1024**2 or total > 1024**3:
                raise ValueError("Task extraction budget exceeded")
            data = tar.extractfile(member).read()
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.read_bytes() != data:
                raise ValueError("Existing pinned asset differs")
            target.write_bytes(data)
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
            records.append({"path": str(target), "bytes": len(data),
                            "visibility": "native_verifier_only" if parts[1] == "tests" else "public",
                            "sha256": hashlib.sha256(data).hexdigest()})
    for name in task_names:
        for required in ("instruction.md", "task.toml", "tests/test.sh"):
            if not (dest / name / required).is_file():
                raise ValueError(f"Required task asset missing: {name}/{required}")
    save(HERE / "TASK_ASSET_RECEIPT.json", {
        "utc": utc(), "source": url, "commit": COMMIT,
        "archive_sha256": hashlib.sha256(blob).hexdigest(), "files": records,
        "reference_solutions_extracted": False, "verifier_contents_inspected": False,
    })
    return records


def budget():
    envs, actor, maintenance, technical = 306, 32, 108 * 2, 8
    calls = envs * actor + maintenance + technical
    return {
        "formal_environments": envs, "actor_calls_per_environment": actor,
        "model_summary_calls": 0, "reflection_calls": 108,
        "semantic_verification_calls": 108, "technical_model_calls": technical,
        "model_calls_max": calls, "new_http_retries": 0,
        "input_tokens_per_call_max": 15360, "output_tokens_per_call_max": 8192,
        "input_tokens_reserved_max": calls * 15360,
        "output_tokens_reserved_max": calls * 8192,
        "total_tokens_reserved_max": calls * (15360 + 8192),
        "reasoning_tokens_are_subset_of_output": True,
        "workers": 2, "new_api_in_flight": 1, "global_api_cap": 2,
        "old_unknown_reservation_tokens": 21850,
        "max_aggregate_request_reservation": 21850 + 15360 + 8192,
        "conservative_aggregate_short_limit": 45875,
        "actor_timeout_seconds": 1800, "agent_setup_timeout_seconds": 300,
        "actor_new_request_admission_remaining_seconds_min": 620,
        "new_request_and_response_gap_seconds": 3,
        "environment_setup_timeout_seconds": 600,
        "native_verifier_timeout_seconds_max": 900,
        "trial_timeout_seconds": 4200,
        "http_deadline_seconds": 600, "source_drain_timeout_seconds": 14400,
        "overall_wall_seconds": 7 * 24 * 3600,
        "log_bytes_max": 32 * 1024**3, "external_free_bytes_min": 64 * 1024**3,
        "internal_free_bytes_min": 10 * 1024**3,
        "cleanup_reserve_seconds": 1200,
        "cash_price_unknown": True,
        "native_scoring_max": 306,
        "synthetic_offline_environments_max": 2,
        "technical_native_scoring_max": 2,
        "technical_environments_are_not_formal_samples": True,
        "capability_decision": "development_descriptive_only_no_Qstar_or_noninferiority_claim",
    }


def freeze():
    if not json.loads((HERE / "OFFLINE_ACCEPTANCE.json").read_text()).get("passed"):
        raise ValueError("Offline acceptance has not passed")
    manifest = json.loads((HERE / "TASK_MANIFEST.json").read_text())
    assets = json.loads((HERE / "TASK_ASSET_RECEIPT.json").read_text())
    tokenizer = json.loads((RUN_ROOT / "assets/PROVENANCE.json").read_text())
    for name, task in manifest["tasks"].items():
        path = RUN_ROOT / "tasks" / name / "task.toml"
        if hashlib.sha256(path.read_bytes()).hexdigest() != task["metadata_sha256"]:
            raise ValueError("Selected metadata changed at materialization")
    run = {"schema": 1, "utc": utc(), "task_manifest": manifest,
           "budget": budget(), "task_assets": assets,
           "images": json.loads((HERE / "IMAGE_RECEIPT.json").read_text()),
           "tokenizer": tokenizer, "model": "minimax-m2",
           "expected_returned_models": ["minimax-m2", "MiniMaxAI/MiniMax-M2.7"],
           "model_revision_verified": False,
           "sampling": {"temperature": 1.0, "top_p": .95, "top_k": 40, "n": 1},
           "memory_payload_tokens_max": 2048, "trial_lease_seconds": 1800,
           "environment": "tb2 Colima VZ 4CPU 6GiB, two 1CPU/2GiB fresh containers",
           "common_context_policy": "keep original instruction and newest complete dialogue pairs; no model summary; raw evidence unchanged",
           "reasoning_profile": "MiniMax official template: own reasoning field retained in transcript, previous reasoning omitted by template when a new user observation arrives",
           "authorization": "AUTHORIZATION.zh-CN.md"}
    save(HERE / "RUN_MANIFEST.json", run)
    paths = [p for p in HERE.iterdir() if p.suffix == ".py"]
    paths += [HERE / n for n in ("RUN_MANIFEST.json", "TASK_MANIFEST.json", "OFFLINE_ACCEPTANCE.json",
                                "IMAGE_RECEIPT.json", "NATIVE_ACCEPTANCE.json")]
    paths += [Path(e["path"]) for e in assets["files"]]
    paths += [RUN_ROOT / "assets" / n for n in tokenizer if n.endswith((".json", ".jinja"))]
    # Pin imported transport gate and actual installed harness as execution inputs.
    paths += [HERE.parent / "nrp_api_v1" / n for n in ("nrp_client.py", "config.json")]
    installed = RUN_ROOT.parent / "venv/lib/python3.12/site-packages/harbor"
    paths += list(installed.rglob("*.py"))
    frozen = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}
    save(HERE / "FREEZE.json", {"utc": utc(), "files": frozen})
    verify_freeze()
    return run


def verify_freeze():
    frozen = json.loads((HERE / "FREEZE.json").read_text())
    for path, sha in frozen["files"].items():
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != sha:
            raise ValueError("Frozen input changed: " + path)
    return len(frozen["files"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["assets", "budget", "freeze", "verify"])
    args = p.parse_args()
    if args.action == "budget":
        print(json.dumps(budget(), indent=2))
    elif args.action == "assets":
        m = json.loads((HERE / "TASK_MANIFEST.json").read_text())
        # schema-independent list is filled after the metadata selection is fixed.
        selected = m["practice_task_ids"] + m["development_task_ids"]
        names = [x if isinstance(x, str) else x["task_name"] for x in selected]
        print(json.dumps({"files_materialized": len(materialize(set(names)))}))
    elif args.action == "freeze":
        freeze()
        print("Execution inputs frozen and verified")
    else:
        print(json.dumps({"verified_files": verify_freeze()}))

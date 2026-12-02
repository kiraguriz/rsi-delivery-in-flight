"""Frozen public-metadata selection and all 306 experiment positions.

No API, image, environment, verifier or task instructions are read. Importing this
module has no side effects. Only --write creates TASK_MANIFEST.json beside it.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import random
import tomllib

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent / "terminal_bench_migration_study_20261019"
TB_COMMIT = "69671fbaac6d67a7ef0dfec016cc38a64ef7a77c"
HARBOR_COMMIT = "4043ea1778d63c0b91698696b243bbb2af47f470"
MASTER_SEED = 20261020
ARMS = ("N", "S", "A-new", "A-live")
REPETITIONS = 3
BATCH_SIZE = 3

# Chosen before this execution, using task names/tags, categories, and declared
# resources only. Closely related tools are an opportunity hypothesis, not a
# statement that transfer or native success has been observed.
EXPOSED = {
    "build-cython-ext": "prior technical image/compile probe and synthetic smoke",
    "log-summary-date-ranges": "prior technical probe and B/S pilot",
    "regex-log": "prior B/S pilot and public trajectory development",
    "multi-source-data-merger": "prior B/S pilot and public trajectory development",
}
PRACTICE = (
    "fix-git", "db-wal-recovery", "pytorch-model-recovery",
    "configure-git-webserver", "sqlite-with-gcov", "count-dataset-tokens",
    "git-leak-recovery", "pypi-server", "openssl-selfsigned-cert",
    "kv-store-grpc", "modernize-scientific-stack", "crack-7z-hash",
)
DEVELOPMENT = (
    "sanitize-git-repo", "sqlite-db-truncate", "pytorch-model-cli",
    "git-multibranch", "query-optimize", "hf-model-inference",
)
FAMILIES = {
    "version-control": (
        "fix-git", "configure-git-webserver", "git-leak-recovery",
        "sanitize-git-repo", "git-multibranch"),
    "database-file-recovery": (
        "db-wal-recovery", "sqlite-with-gcov", "sqlite-db-truncate", "query-optimize"),
    "python-packaging-model-data": (
        "pytorch-model-recovery", "count-dataset-tokens", "pypi-server",
        "modernize-scientific-stack", "pytorch-model-cli", "hf-model-inference"),
    "system-service-security": (
        "openssl-selfsigned-cert", "kv-store-grpc", "crack-7z-hash"),
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed_for(replicate: int, phase: str, task: str) -> int:
    """Paired across arms; development seed also paired across snapshots/zero.

    A cloud seed is a requested sampling parameter, not a determinism guarantee.
    Environment identity remains fresh even when model seeds match.
    """
    if replicate not in range(1, REPETITIONS + 1):
        raise ValueError("replicate outside frozen plan")
    if phase not in {"practice", "development"}:
        raise ValueError("seed phase")
    key = f"continuous-memory-v1:{MASTER_SEED}:{replicate}:{phase}:{task}"
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big") & 0x7fffffff


def source_batches(tasks=PRACTICE) -> list[dict]:
    if len(tasks) != 12 or len(set(tasks)) != 12:
        raise ValueError("exactly 12 distinct frozen source tasks required")
    return [dict(batch_id=i // BATCH_SIZE + 1, task_ids=list(tasks[i:i + BATCH_SIZE]),
                 source_ordinals=list(range(i + 1, i + BATCH_SIZE + 1)))
            for i in range(0, len(tasks), BATCH_SIZE)]


def eligible(metadata: dict) -> bool:
    e = metadata["environment"]
    return (float(e["cpus"]) <= 1 and e["memory"] == "2G"
            and metadata["agent"]["timeout_sec"] <= 900
            and not e.get("gpus", 0))


def load_metadata(study: Path = STUDY) -> tuple[dict, dict, dict]:
    registry = json.loads((study / "TB2_REGISTRY.json").read_text())
    audit = json.loads((study / "TASK_RESOURCE_AUDIT.json").read_text())
    source_manifest = json.loads((study / "TASK_METADATA_MANIFEST.json").read_text())
    expected = {r["name"]: r["sha256"] for r in source_manifest}
    registrations = {r["name"]: r for r in registry["tasks"]}
    audited = {r["task"]: r for r in audit["tasks"]}
    if len(registrations) != 89 or len(audited) != 89 or set(registrations) != set(audited):
        raise ValueError("frozen registry/audit universe changed")
    data = {}
    for task in sorted(registrations):
        path = study / "sources/task_metadata" / task / "task.toml"
        if sha256(path) != expected[task]:
            raise ValueError(f"frozen metadata SHA mismatch: {task}")
        item = tomllib.loads(path.read_text())
        reg = registrations[task]
        if reg["git_commit_id"] != TB_COMMIT or reg["path"] != task:
            raise ValueError(f"registry pin/path mismatch: {task}")
        # Audit agreement is important: do not silently trust one stale copy.
        if (item["environment"] != audited[task]["environment"]
                or item["agent"] != audited[task]["agent"]
                or item["metadata"]["category"] != audited[task]["category"]):
            raise ValueError(f"metadata/audit discrepancy: {task}")
        data[task] = item
    return data, registrations, expected


def build_manifest(study: Path = STUDY) -> dict:
    metadata, registry, expected = load_metadata(study)
    selected = set(PRACTICE) | set(DEVELOPMENT)
    if len(PRACTICE) != 12 or len(DEVELOPMENT) != 6 or len(selected) != 18:
        raise ValueError("selected partition shape")
    if selected & set(EXPOSED):
        raise ValueError("exposed task in new selection")
    if any(not eligible(metadata[t]) for t in selected):
        raise ValueError("selected task exceeds frozen local resource eligibility")
    tasks = {}
    for task in list(PRACTICE) + list(DEVELOPMENT):
        md = metadata[task]
        tasks[task] = dict(
            task_id=task, split="practice" if task in PRACTICE else "development",
            category=md["metadata"]["category"], tags=md["metadata"].get("tags", []),
            difficulty=md["metadata"].get("difficulty"),
            expert_time_estimate_min=md["metadata"].get("expert_time_estimate_min"),
            metadata_sha256=expected[task],
            source={k: registry[task][k] for k in ("git_url", "git_commit_id", "path")},
            environment=copy.deepcopy(md["environment"]),
            native_agent_timeout_s=md["agent"]["timeout_sec"],
            native_verifier_timeout_s=md["verifier"]["timeout_sec"],
            actor_override_timeout_s=1800,
            opportunity_families=[k for k, v in FAMILIES.items() if task in v],
            feasibility="declared resource compatible; image architecture/digest/size and runtime not yet verified",
        )
    rng = random.Random(MASTER_SEED)
    initial_order = list(ARMS)
    rng.shuffle(initial_order)
    blocks = []
    runs = []
    positions = []
    zeros = []
    for rep in range(1, REPETITIONS + 1):
        order = initial_order[rep - 1:] + initial_order[:rep - 1]
        block = dict(replicate=rep, arm_order=order, run_ids=[])
        for j, task in enumerate(DEVELOPMENT, 1):
            pid = f"r{rep:02d}_ZERO_d{j:02d}"
            zeros.append(pid)
            positions.append(dict(position_id=pid, run_id=f"r{rep:02d}_ZERO", replicate=rep,
                                  arm="ZERO", phase="zero", snapshot="initial", task_id=task,
                                  task_index=j, source_batch=None,
                                  pair_key=f"r{rep:02d}:development:{task}",
                                  seed=seed_for(rep, "development", task),
                                  memory="empty", score_claim_id=pid))
        for arm in order:
            rid = f"r{rep:02d}_{arm}"
            block["run_ids"].append(rid)
            run = dict(run_id=rid, replicate=rep, arm=arm,
                       practice_task_ids=list(PRACTICE), source_batches=source_batches(),
                       practice_position_ids=[], evaluation_position_ids={"mid": [], "final": []},
                       memory_initial="empty", independent_memory_namespace=rid)
            for j, task in enumerate(PRACTICE, 1):
                pid=f"{rid}_p{j:02d}"
                run["practice_position_ids"].append(pid)
                positions.append(dict(position_id=pid, run_id=rid, replicate=rep, arm=arm,
                                      phase="practice", snapshot=None, task_id=task, task_index=j,
                                      source_batch=(j - 1)//BATCH_SIZE + 1,
                                      pair_key=f"r{rep:02d}:practice:{task}",
                                      seed=seed_for(rep, "practice", task),
                                      memory="runtime_policy", score_claim_id=pid))
            for snap in ("mid", "final"):
                for j, task in enumerate(DEVELOPMENT, 1):
                    pid=f"{rid}_{snap}_d{j:02d}"
                    run["evaluation_position_ids"][snap].append(pid)
                    positions.append(dict(position_id=pid, run_id=rid, replicate=rep, arm=arm,
                                          phase="evaluation", snapshot=snap, task_id=task,
                                          task_index=j, source_batch=None,
                                          pair_key=f"r{rep:02d}:development:{task}",
                                          seed=seed_for(rep, "development", task),
                                          memory="supported_only_frozen", score_claim_id=pid))
            runs.append(run)
        blocks.append(block)
    return dict(
        schema_version="continuous-memory-task-manifest/1", master_seed=MASTER_SEED,
        benchmark="Terminal-Bench 2.0", task_commit=TB_COMMIT, harbor_commit=HARBOR_COMMIT,
        selector="public metadata/manual opportunity cohorts fixed before new execution; no outcome-based filtering",
        task_resource_audit_sha256=sha256(study/"TASK_RESOURCE_AUDIT.json"),
        registry_sha256=sha256(study/"TB2_REGISTRY.json"),
        metadata_manifest_sha256=sha256(study/"TASK_METADATA_MANIFEST.json"),
        exposure_exclusions=EXPOSED, practice_task_ids=list(PRACTICE),
        development_task_ids=list(DEVELOPMENT), tasks=tasks,
        opportunity_families={k:list(v) for k,v in FAMILIES.items()},
        opportunity_claim="public-name/tag hypothesis only; not verified transfer or image equivalence",
        reserved_final_pool=sorted(set(registry)-selected-set(EXPOSED)),
        final_pool_note="not downloaded or executed by this selection; not a frozen final test set; re-audit exposure and near-duplicate task families before future final evaluation",
        resource_profile=dict(logical_environment_workers=2, task_cpu_limit=1,
                              task_memory="2G", task_declared_storage="10G",
                              vm_cpus=4, vm_memory="6G", image_preflight_required=True),
        harness=dict(name="ResearchTerminus", inheritance="fixed Harbor Terminus2",
                     modifications=["transport", "context", "memory"],
                     identical_across_arms=True, actor_calls_max=32, summaries_max=0,
                     actor_timeout_override_s=1800, native_grader_timeout_unchanged=True,
                     official_leaderboard_comparable=False),
        arms=list(ARMS), blocks=blocks, runs=runs, positions=positions,
        execution_plan=dict(common_zero_position_ids=zeros,
                            learning_run_order=[r["run_id"] for r in runs],
                            evaluation_run_order=[r["run_id"] for r in runs],
                            evaluation_after_learning_no_feedback=True),
        snapshots=dict(mid="atomic cut at sixth known-terminal practice source; no drain or pause",
                       final="bounded maintenance drain after all twelve sources; cutoff if unfinished",
                       source12_record="ledger-only; no third evaluation"),
        counts=dict(practice=144, evaluation=144, zero=18, total=306,
                    distinct_selected_tasks=18, practice_sources_per_memory_arm=36,
                    all_memory_arm_sources=108, independent_learning_runs=12),
        seed_note="Requested paired cloud seeds do not imply determinism; fresh environments and independent memory per run; repeated tasks are not independent new tasks",
    )


def validate_manifest(manifest: dict) -> None:
    """Validate content, not just its headline counts."""
    expected=build_manifest()
    if manifest != expected:
        raise ValueError("manifest differs from frozen deterministic selection")
    p=manifest["positions"]
    if len(p)!=306 or len({r["position_id"] for r in p})!=306:
        raise ValueError("position denominator/uniqueness")
    for phase,n in (("practice",144),("evaluation",144),("zero",18)):
        if sum(r["phase"]==phase for r in p)!=n:
            raise ValueError("phase denominator")


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--write",action="store_true",help="write only TASK_MANIFEST.json beside this script")
    args=parser.parse_args()
    manifest=build_manifest()
    validate_manifest(manifest)
    if args.write:
        (HERE/"TASK_MANIFEST.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(dict(counts=manifest["counts"],blocks=manifest["blocks"],
                          selected=manifest["practice_task_ids"]+manifest["development_task_ids"],
                          held_out=len(manifest["reserved_final_pool"])),ensure_ascii=False))

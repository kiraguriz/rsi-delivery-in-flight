"""v2 task selection: public-metadata families, no-memory baselines, family-clustered plans.

No API, image, environment, verifier or task instruction is read; importing has no
side effects. Inputs:
  * the frozen TB2 metadata of the migration study (same files and checks as v1);
  * per-task no-memory success counts from campaign01, taken from the independent
    analysis RESULTS.json (SHA pinned below);
  * optionally a screening result in the same {task: {success, known}} shape.

The rule is fixed before any screening result exists:
  1. Families come from task names, tags and categories only (FAMILIES).
  2. A task is an evaluation candidate if it has at least MIN_OBS no-memory runs and
     its success rate is within EVAL_RANGE (room to improve, not hopeless).
  3. Each family keeps up to EVAL_PER_FAMILY candidates closest to 50% as held-out
     evaluation tasks; all its other members are practice tasks.
  4. A family qualifies with at least one evaluation task and MIN_PRACTICE practice
     tasks; the plan uses FAMILIES_PER_STREAM qualifying families.
  5. Practice runs family by family (clustered); at most WORKERS_PER_STREAM tasks
     of a stream run at once, so the first tasks of each family overlap in time.

Plans: "screening" (tasks without a baseline, no memory), "gate" (mechanism gate:
A-new and A-live, one replicate, practice only) and "main" (N, S, A-new, A-live).
CLI: python3 -I -B selection.py [--write]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import random
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent / "terminal_bench_migration_study_20261019"
ANALYSIS = HERE.parent / "campaign01_result_analysis_20261021" / "RESULTS.json"
ANALYSIS_SHA256 = "e1ab0a949f5dca2011022557c1669212fc753c3b2cba9a960046190a1a94aed2"
TB_COMMIT = "69671fbaac6d67a7ef0dfec016cc38a64ef7a77c"
HARBOR_COMMIT = "4043ea1778d63c0b91698696b243bbb2af47f470"
MASTER_SEED = 20261021
ARMS = ("N", "S", "A-new", "A-live")
GATE_ARMS = ("A-new", "A-live")

EVAL_RANGE = (0.2, 0.8)
MIN_OBS = 3
EVAL_PER_FAMILY = 2
MIN_PRACTICE = 3
FAMILIES_PER_STREAM = 3
WORKERS_PER_STREAM = 4
SOURCE_BATCH_SIZE = 4          # S publishes after each round of WORKERS_PER_STREAM sources
REPLICATES = 3
SCREEN_RUNS = 3
ACTOR_TIMEOUT_S = 1800

# Tasks used before campaign01 (v1 exclusions) and tasks whose public tags say no
# verified solution exists. Public metadata only; no outcome is used here.
EXCLUDED = {
    "build-cython-ext": "prior technical image/compile probe and synthetic smoke",
    "log-summary-date-ranges": "prior technical probe and B/S pilot",
    "regex-log": "prior B/S pilot and public trajectory development",
    "multi-source-data-merger": "prior B/S pilot and public trajectory development",
    "polyglot-rust-c": "public tag no-verified-solution",
}

# Fixed from names, tags and categories before any screening (DESIGN_V2.zh-CN.md §3).
FAMILIES = {
    "version-control": ("fix-git", "configure-git-webserver", "git-leak-recovery",
                        "git-multibranch", "sanitize-git-repo"),
    "database-query": ("db-wal-recovery", "sqlite-with-gcov", "sqlite-db-truncate",
                       "query-optimize", "sparql-university"),
    "python-ml-packaging": ("pytorch-model-recovery", "pytorch-model-cli", "count-dataset-tokens",
                            "hf-model-inference", "pypi-server", "cancel-async-tasks"),
    "security-crypto": ("openssl-selfsigned-cert", "crack-7z-hash", "vulnerable-secret",
                        "fix-code-vulnerability", "password-recovery"),
    "native-build": ("build-pmars", "polyglot-c-py", "polyglot-rust-c", "make-doom-for-mips",
                     "write-compressor", "extract-elf"),
    "scientific-numeric": ("adaptive-rejection-sampler", "raman-fitting", "largest-eigenval",
                           "tune-mjcf", "modernize-scientific-stack", "model-extraction-relu-logits"),
}


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def seed_for(replicate: int, phase: str, task: str) -> int:
    """Paired across arms; evaluation seeds are also shared with ZERO."""
    if phase not in {"practice", "evaluation", "screening"}:
        raise ValueError("seed phase")
    key = f"continuous-memory-v2:{MASTER_SEED}:{replicate}:{phase}:{task}"
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big") & 0x7fffffff


def eligible(metadata: dict) -> bool:
    """Same local resource rule as v1: one CPU, 2G, native agent timeout <= 900 s, no GPU."""
    e = metadata["environment"]
    return (float(e["cpus"]) <= 1 and e["memory"] == "2G"
            and metadata["agent"]["timeout_sec"] <= 900 and not e.get("gpus", 0))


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
        if (item["environment"] != audited[task]["environment"] or item["agent"] != audited[task]["agent"]
                or item["metadata"]["category"] != audited[task]["category"]):
            raise ValueError(f"metadata/audit discrepancy: {task}")
        data[task] = item
    return data, registrations, expected


def campaign01_baseline(path: Path = ANALYSIS) -> dict:
    """No-memory runs only: every campaign01 evaluation (memory was empty) and every
    practice run that received no memory."""
    if sha256(path) != ANALYSIS_SHA256:
        raise ValueError("campaign01 analysis results changed")
    data = json.loads(Path(path).read_text())
    out = {}
    for task, v in data["practice"]["per_task"].items():
        out[task] = {"success": v["no_memory_success"], "known": v["no_memory_known"], "source": "campaign01"}
    for task, v in data["evaluation_noise"]["per_dev_task"].items():
        out[task] = {"success": v["success"], "known": v["known"], "source": "campaign01"}
    return out


def merge_baselines(base: dict, screening: dict | None) -> dict:
    out = copy.deepcopy(base)
    for task, v in (screening or {}).items():
        if not (type(v.get("success")) is int and type(v.get("known")) is int and 0 <= v["success"] <= v["known"]):
            raise ValueError(f"bad screening counts: {task}")
        old = out.get(task, {"success": 0, "known": 0, "source": "none"})
        out[task] = {"success": old["success"] + v["success"], "known": old["known"] + v["known"],
                     "source": "campaign01+screening" if old["known"] else "screening"}
    return out


def rate(base: dict, task: str) -> float | None:
    v = base.get(task)
    return v["success"] / v["known"] if v and v["known"] else None


def select(base: dict, metadata: dict) -> dict:
    """Apply the frozen rule; returns qualifying families and what still needs screening."""
    families, unknown = {}, set()
    for name, tasks in FAMILIES.items():
        members = [t for t in tasks if t not in EXCLUDED and eligible(metadata[t])]
        candidates = [t for t in members if base.get(t, {}).get("known", 0) >= MIN_OBS
                      and EVAL_RANGE[0] <= rate(base, t) <= EVAL_RANGE[1]]
        candidates.sort(key=lambda t: (abs(rate(base, t) - 0.5), t))
        evaluation = sorted(candidates[:EVAL_PER_FAMILY])
        practice = [t for t in members if t not in evaluation]
        missing = [t for t in members if base.get(t, {}).get("known", 0) < MIN_OBS]
        unknown.update(missing)
        families[name] = {"members": members, "evaluation": evaluation, "practice": practice,
                          "without_baseline": missing,
                          "qualified": bool(evaluation) and len(practice) >= MIN_PRACTICE}
    ranked = sorted((n for n, f in families.items() if f["qualified"]),
                    key=lambda n: (-len(families[n]["evaluation"]), -len(families[n]["practice"]), n))
    chosen = ranked[:FAMILIES_PER_STREAM]
    rng = random.Random(MASTER_SEED)
    order = list(chosen)
    rng.shuffle(order)
    stream = []
    for name in order:
        tasks = list(families[name]["practice"])
        rng.shuffle(tasks)
        stream.extend(tasks)
    evaluation = [t for name in order for t in families[name]["evaluation"]]
    return {"rule": {"eval_range": list(EVAL_RANGE), "min_obs": MIN_OBS, "eval_per_family": EVAL_PER_FAMILY,
                     "min_practice": MIN_PRACTICE, "families_per_stream": FAMILIES_PER_STREAM},
            "families": families, "qualified_ranked": ranked, "family_order": order,
            "practice_order": stream, "evaluation_tasks": evaluation,
            "ready_for_main": len(chosen) == FAMILIES_PER_STREAM,
            "screening_tasks": sorted(unknown),
            "baseline_rates": {t: {**base[t], "rate": rate(base, t)} for t in sorted(base)}}


def task_record(task: str, metadata: dict, registry: dict, expected: dict, family: str, role: str) -> dict:
    md = metadata[task]
    return dict(task_id=task, role=role, family=family, category=md["metadata"]["category"],
                tags=md["metadata"].get("tags", []), difficulty=md["metadata"].get("difficulty"),
                expert_time_estimate_min=md["metadata"].get("expert_time_estimate_min"),
                metadata_sha256=expected[task],
                source={k: registry[task][k] for k in ("git_url", "git_commit_id", "path")},
                environment=copy.deepcopy(md["environment"]),
                native_agent_timeout_s=md["agent"]["timeout_sec"],
                native_verifier_timeout_s=md["verifier"]["timeout_sec"],
                actor_override_timeout_s=ACTOR_TIMEOUT_S,
                # Name kept from v1: the runtime scopes memory by these families.
                opportunity_families=[family])


def family_of(task: str) -> str:
    return next(name for name, tasks in FAMILIES.items() if task in tasks)


def _base_manifest(kind: str, tasks: dict, selection: dict) -> dict:
    return dict(schema_version="continuous-memory-task-manifest/2", plan=kind, master_seed=MASTER_SEED,
                benchmark="Terminal-Bench 2.0", task_commit=TB_COMMIT, harbor_commit=HARBOR_COMMIT,
                families={n: list(t) for n, t in FAMILIES.items()}, excluded=EXCLUDED,
                selection_rule=selection["rule"], tasks=tasks,
                execution=dict(workers_per_stream=WORKERS_PER_STREAM, source_batch_size=SOURCE_BATCH_SIZE,
                               actor_calls_max=32, actor_timeout_override_s=ACTOR_TIMEOUT_S,
                               streams_in_parallel=1, evaluation_after_learning=True),
                seed_note="Requested cloud seeds do not imply determinism; every position uses a fresh environment.")


def build_screening(selection: dict, metadata: dict, registry: dict, expected: dict) -> dict:
    tasks = {t: task_record(t, metadata, registry, expected, family_of(t), "screening")
             for t in selection["screening_tasks"]}
    positions = []
    for k in range(1, SCREEN_RUNS + 1):
        for j, task in enumerate(selection["screening_tasks"], 1):
            pid = f"s{k:02d}_SCREEN_t{j:02d}"
            positions.append(dict(position_id=pid, run_id=f"s{k:02d}_SCREEN", replicate=k, arm="SCREEN",
                                  phase="screening", snapshot=None, task_id=task, family=tasks[task]["family"],
                                  task_index=j, pair_key=f"s{k:02d}:screening:{task}",
                                  seed=seed_for(k, "screening", task), memory="empty", score_claim_id=pid))
    manifest = _base_manifest("screening", tasks, selection)
    manifest.update(arms=["SCREEN"], runs=[], positions=positions, blocks=[],
                    counts=dict(screening=len(positions), tasks=len(tasks), runs_per_task=SCREEN_RUNS,
                                total=len(positions)))
    return manifest


def build_learning(kind: str, selection: dict, metadata: dict, registry: dict, expected: dict, *,
                   arms=ARMS, replicates=REPLICATES, families=None, evaluation=True, zero=True,
                   views=("supported_plus_trial",)) -> dict:
    order = families or selection["family_order"]
    if not order:
        raise ValueError("no qualifying family")
    practice = [t for t in selection["practice_order"] if family_of(t) in order]
    evals = [t for t in selection["evaluation_tasks"] if family_of(t) in order] if evaluation else []
    tasks = {t: task_record(t, metadata, registry, expected, family_of(t), "practice") for t in practice}
    tasks.update({t: task_record(t, metadata, registry, expected, family_of(t), "evaluation") for t in evals})
    rng = random.Random(MASTER_SEED + 1)
    initial = list(arms)
    rng.shuffle(initial)
    blocks, runs, positions = [], [], []
    for rep in range(1, replicates + 1):
        arm_order = initial[(rep - 1) % len(initial):] + initial[:(rep - 1) % len(initial)]
        block = dict(replicate=rep, arm_order=arm_order, run_ids=[])
        if zero:
            for j, task in enumerate(evals, 1):
                pid = f"r{rep:02d}_ZERO_d{j:02d}"
                positions.append(dict(position_id=pid, run_id=f"r{rep:02d}_ZERO", replicate=rep, arm="ZERO",
                                      phase="zero", snapshot="initial", task_id=task, family=family_of(task),
                                      task_index=j, pair_key=f"r{rep:02d}:evaluation:{task}",
                                      seed=seed_for(rep, "evaluation", task), memory="empty",
                                      score_claim_id=pid))
        for arm in arm_order:
            rid = f"r{rep:02d}_{arm}"
            block["run_ids"].append(rid)
            ids = [f"{rid}_p{j:02d}" for j in range(1, len(practice) + 1)]
            run = dict(run_id=rid, replicate=rep, arm=arm, family_order=list(order),
                       practice_task_ids=list(practice), practice_position_ids=ids,
                       source_batches=[ids[i:i + SOURCE_BATCH_SIZE] for i in range(0, len(ids), SOURCE_BATCH_SIZE)],
                       evaluation_position_ids={view: [] for view in views},
                       memory_initial="empty", independent_memory_namespace=rid)
            for j, task in enumerate(practice, 1):
                positions.append(dict(position_id=ids[j - 1], run_id=rid, replicate=rep, arm=arm,
                                      phase="practice", snapshot=None, task_id=task, family=family_of(task),
                                      task_index=j, source_batch=(j - 1) // SOURCE_BATCH_SIZE + 1,
                                      pair_key=f"r{rep:02d}:practice:{task}",
                                      seed=seed_for(rep, "practice", task), memory="runtime_policy",
                                      score_claim_id=ids[j - 1]))
            for view in views:
                tag = "final" if view == "supported" else "finalT"
                for j, task in enumerate(evals, 1):
                    pid = f"{rid}_{tag}_d{j:02d}"
                    run["evaluation_position_ids"][view].append(pid)
                    positions.append(dict(position_id=pid, run_id=rid, replicate=rep, arm=arm,
                                          phase="evaluation", snapshot="final", task_id=task,
                                          family=family_of(task), task_index=j, memory_view=view,
                                          pair_key=f"r{rep:02d}:evaluation:{task}",
                                          seed=seed_for(rep, "evaluation", task),
                                          memory=f"{view}_frozen", score_claim_id=pid))
            runs.append(run)
        blocks.append(block)
    manifest = _base_manifest(kind, tasks, selection)
    count = {phase: sum(p["phase"] == phase for p in positions) for phase in ("practice", "evaluation", "zero")}
    manifest.update(arms=list(arms), replicates=replicates, family_order=list(order),
                    practice_task_ids=practice, evaluation_task_ids=evals, evaluation_views=list(views),
                    runs=runs, positions=positions, blocks=blocks,
                    snapshots={"final": "after every practice source ended and maintenance drained (bounded)"},
                    counts=dict(count, total=len(positions), practice_per_stream=len(practice),
                                evaluation_tasks=len(evals), streams=len(runs)))
    return manifest


def validate(manifest: dict) -> None:
    """Structure checks that do not depend on how the manifest was built."""
    positions = manifest["positions"]
    ids = [p["position_id"] for p in positions]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate position id")
    by_id = {p["position_id"]: p for p in positions}
    for p in positions:
        if p["task_id"] not in manifest["tasks"]:
            raise ValueError("position task missing from task table")
        if p["family"] != manifest["tasks"][p["task_id"]]["family"]:
            raise ValueError("position family mismatch")
    for run in manifest["runs"]:
        flat = [x for batch in run["source_batches"] for x in batch]
        if flat != run["practice_position_ids"]:
            raise ValueError("source batches must partition practice positions in order")
        practice_tasks = {by_id[x]["task_id"] for x in flat}
        for view, keys in run["evaluation_position_ids"].items():
            for key in keys:
                p = by_id[key]
                if p["task_id"] in practice_tasks:
                    raise ValueError("evaluation task is also practised in its stream")
                if p["family"] not in run["family_order"]:
                    raise ValueError("evaluation family not practised in its stream")
                if p.get("memory_view") != view:
                    raise ValueError("evaluation view mismatch")
    pairs = {}
    for p in positions:
        pairs.setdefault((p["pair_key"]), set()).add(p["seed"])
    if any(len(seeds) != 1 for seeds in pairs.values()):
        raise ValueError("paired positions must share one seed")


def build_all(screening: dict | None = None) -> dict:
    metadata, registry, expected = load_metadata()
    base = merge_baselines(campaign01_baseline(), screening)
    selection = select(base, metadata)
    out = {"selection": selection,
           "screening": build_screening(selection, metadata, registry, expected)}
    if selection["family_order"]:
        out["gate"] = build_learning("gate", selection, metadata, registry, expected, arms=GATE_ARMS,
                                     replicates=1, families=selection["family_order"][:2],
                                     evaluation=False, zero=False)
        out["main"] = build_learning("main", selection, metadata, registry, expected)
    for name in ("screening", "gate", "main"):
        if name in out:
            validate(out[name])
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="write plans/ beside this script")
    parser.add_argument("--screening-results", help="JSON {task: {success, known}} from a screening run")
    args = parser.parse_args()
    screening = json.loads(Path(args.screening_results).read_text()) if args.screening_results else None
    out = build_all(screening)
    if args.write:
        plans = HERE / "plans"
        plans.mkdir(exist_ok=True)
        (plans / "SELECTION.json").write_text(json.dumps(out["selection"], ensure_ascii=False, indent=1) + "\n")
        for name in ("screening", "gate", "main"):
            if name in out:
                (plans / f"TASK_MANIFEST_{name}.json").write_text(
                    json.dumps(out[name], ensure_ascii=False, indent=1) + "\n")
    sel = out["selection"]
    print(json.dumps({"qualified": sel["qualified_ranked"], "ready_for_main": sel["ready_for_main"],
                      "family_order": sel["family_order"], "practice_order": sel["practice_order"],
                      "evaluation_tasks": sel["evaluation_tasks"],
                      "screening_tasks": sel["screening_tasks"],
                      "counts": {k: out[k]["counts"] for k in ("screening", "gate", "main") if k in out}},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

"""v2 report: lock public labels, then read evaluation results, then summarise.

Order matters. lock_public() hashes every public/mechanism file (memory journals,
events, snapshots, transport log, STATUS) and writes PUBLIC_LOCK.json before any
evaluation or ZERO result file is opened. Practice results are already public
inside the method: they are the learning signal recorded in STATUS and memory.

Outputs in the campaign directory: PUBLIC_LOCK.json, REPORT.json, REPORT.zh-CN.md.
Everything is descriptive; no statistical test or threshold is applied here.
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics as st
import shutil
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .common import save, utc

LOCKED_GLOBS = ("events.jsonl", "STATUS.json", "MECHANISM_LABELS.json", "memory/*.jsonl", "snapshots/*.json", "public/*.jsonl",
                "transport/transport_events.jsonl", "transport/*.request.json", "transport/*.receipt.json", "source_contexts/*.json", "CONTENT_FREEZE.json")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def lock_public(output, state):
    output = Path(output)
    files = sorted({p for pattern in LOCKED_GLOBS for p in output.glob(pattern) if p.is_file()})
    # STATUS and journals continue to receive shutdown events. Lock immutable copies.
    if (output / "PUBLIC_LOCK.json").exists():
        raise RuntimeError("Public lock already exists; never replace an unblinding boundary")
    hashes = {}
    for p in files:
        rel = p.relative_to(output)
        dest = output / "public_lock" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
        hashes[str(dest.relative_to(output))] = _sha(dest)
    lock = {"utc": utc(), "files": hashes, "file_count": len(hashes),
            "lock_sha256": hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
            "evaluation_results_read_before_lock": False}
    save(output / "PUBLIC_LOCK.json", lock)
    return lock


def _jsonl(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def _epoch(utc_text):
    return datetime.fromisoformat(utc_text).timestamp()


def memory_mechanism(output, manifest):
    """Per learning run: entry states, promotions, deliveries (new-start vs in-flight)."""
    from .memory import MemoryStore, _matches
    tm = manifest["task_manifest"]
    out = {}
    events = _jsonl(Path(output) / "events.jsonl")
    starts, actor_starts, ends, publications, attempts, known_responses = {}, {}, {}, {}, {}, {}
    for event in events:
        seq = event["seq"]
        if event["kind"] == "practice_exposure_attempt":
            starts.setdefault(event["position"], seq)
            attempts[event["request_id"]] = event
        elif event["kind"] == "trial_phase":
            if event["phase"] == "agent-end":
                ends[event["position"]] = seq
            elif event["phase"] == "agent-start":
                actor_starts[event["position"]] = seq
        elif event["kind"] == "memory_publication":
            for revision in event["revisions"]:
                publications.setdefault(revision, seq)
        elif event["kind"] == "actor_delivery" and event["known"]:
            known_responses[event["request_id"]] = seq
    for run in tm["runs"]:
        if run["arm"] == "N":
            continue
        path = Path(output) / "memory" / f"{run['run_id']}.jsonl"
        if not path.exists():
            continue
        batches = run["source_batches"]
        state = MemoryStore(path, mode=run["arm"], source_batches=batches, run_id=run["run_id"],
                            trial_capacity=manifest.get("trial_capacity", 2),
                            outcome_signal=manifest.get("outcome_signal", False) is True).audit()
        entries = list(state["entries"].values())
        first_seen = {}
        for recipient, snap in state["tasks"].items():
            first_seen[recipient] = {e["revision_id"] for e in json.loads(snap["payload_json"])["entries"]}
        deliveries = {"new_start": set(), "in_flight": set(), "preexisting_late": set(), "timing_unknown": set()}
        known = [x for x in state["exposures"].values() if x["delivery"] == "known"]
        for x in known:
            recipient, revision = x["recipient"], x["entry"]["revision_id"]
            pair = (recipient, revision)
            timing = [a for request_id, a in attempts.items()
                      if a["position"] == recipient and revision in a["selected"]
                      and request_id in known_responses
                      and starts.get(recipient, float("inf")) < publications.get(revision, -1)
                      < a["seq"] < known_responses[request_id] < ends.get(recipient, -1)]
            if timing:
                kind = "in_flight"
            elif revision in first_seen.get(recipient, set()):
                kind = "new_start"
            elif publications.get(revision, float("inf")) <= starts.get(recipient, -1):
                kind = "preexisting_late"
            else:
                kind = "timing_unknown"
            deliveries[kind].add(pair)
        feedback = list(state["feedback"].values())
        positions = {p["position_id"]: p for p in tm["positions"]}
        revisions = state.get("revisions", {e["revision_id"]: e for e in entries})
        candidates, with_next_call, overlapped = set(), set(), set()
        for revision, entry in revisions.items():
            published = publications.get(revision)
            if published is None:
                continue
            for recipient in run["practice_position_ids"]:
                if recipient == entry["source_id"] or recipient not in positions:
                    continue
                pos = positions[recipient]
                scope = {"benchmark": "terminal-bench-2", "platform": "linux", "architecture": "amd64",
                         "families": tm["tasks"][pos["task_id"]]["opportunity_families"]}
                if starts.get(recipient, float("inf")) < published < ends.get(recipient, -1) and _matches(entry["scope"], scope):
                    candidates.add((recipient, revision))
                    if any(a["position"] == recipient and published < a["seq"] < ends[recipient]
                           for a in attempts.values()):
                        with_next_call.add((recipient, revision))
        for recipient, revision in deliveries["in_flight"]:
            source = revisions[revision]["source_id"]
            if max(actor_starts.get(source, float("inf")), actor_starts.get(recipient, float("inf"))) < min(ends.get(source, -1), ends.get(recipient, -1)):
                overlapped.add((recipient, revision))
        out[run["run_id"]] = {
            "arm": run["arm"],
            "entries": len(entries),
            "status": dict(Counter(e["status"] for e in entries)),
            "promotion_rules": dict(Counter(e.get("promotion", {}).get("rule") for e in entries if e.get("promotion"))),
            "source_outcomes": dict(Counter(state.get("outcomes", {}).values())),
            "known_exposure_requests": len(known),
            "new_start_deliveries": len(deliveries["new_start"]),
            "in_flight_deliveries": len(deliveries["in_flight"]),
            "in_flight_recipients": len({r for r, _ in deliveries["in_flight"]}),
            "feedback": len(state["feedback"]),
            "adopted_direct_any": sum(f["adopted"] for f in feedback),
            "in_flight_adopted_direct_any": sum(f["adopted"] and (f["source_id"], f["revision_id"]) in deliveries["in_flight"] for f in feedback),
            "adopted_direct_unknown": sum(f["adopted"] and f["result"] == "unknown" for f in feedback),
            "adopted_direct_support": sum(f["adopted"] and f["result"] == "support" for f in feedback),
            "in_flight_adopted_direct_support": sum(f["adopted"] and f["result"] == "support"
                and (f["source_id"], f["revision_id"]) in deliveries["in_flight"] for f in feedback),
            "adopted_direct_refute": sum(f["adopted"] and f["result"] == "refute" for f in feedback),
            "unresolved_feedback": sum(f["result"] == "unknown" for f in feedback),
            "preexisting_late_deliveries": len(deliveries["preexisting_late"]),
            "delivery_timing_unknown": len(deliveries["timing_unknown"]),
            "strict_in_flight_pairs": sorted([list(p) for p in deliveries["in_flight"]]),
            "donor_recipient_actor_overlap_deliveries": len(overlapped),
            "scope_eligible_in_flight_pairs": len(candidates),
            "eligible_pairs_with_later_dispatch": len(with_next_call),
            "delivery_outcomes": dict(Counter(e.get("outcome", "legacy_unknown") for e in events
                if e["kind"] == "actor_delivery" and e["position"] in run["practice_position_ids"])),
            "published_source_tasks": len({e["source_id"] for e in revisions.values()}),
        }
    return out


def _result_reward(output, key, state_entry):
    """Binary reward from the trial's result.json (trial directory or verified archive)."""
    archive = Path(output) / "archives" / f"{key}.zip"
    data = None
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            if "result.json" in z.namelist():
                data = json.loads(z.read("result.json"))
    if data is None:
        return None
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    value = rewards.get("reward")
    if type(value) not in (int, float) or not math.isfinite(value) or value not in (0, 1):
        return None
    return int(value)


def costs(output):
    """Actual tokens per request key from the transport log; roles from reservations."""
    events = _jsonl(Path(output) / "transport" / "transport_events.jsonl")
    role = {e["request_key"]: e["role"] for e in events if e["kind"] == "reserved"}
    used = {}
    for e in events:
        if e["kind"] == "response_known":
            used[e["request_key"]] = e["usage"]["total_tokens"] if "total_tokens" in e["usage"] else (
                e["usage"]["prompt_tokens"] + e["usage"]["completion_tokens"])
    by_position = defaultdict(lambda: Counter())
    for key, tokens in used.items():
        by_position[key.split(":", 1)[0]][role[key]] += tokens
    return by_position


def finalize(output, manifest, state, transport_snapshot):
    output = Path(output)
    tm = manifest["task_manifest"]
    mechanism = memory_mechanism(output, manifest)
    save(output / "MECHANISM_LABELS.json", mechanism)
    lock = lock_public(output, state)                       # 1. lock before reading any evaluation result
    rows = []
    for p in tm["positions"]:                                # 2. results, practice from STATUS, others from files
        s = state["positions"][p["position_id"]]
        if s["status"] != "finished":
            outcome = "unknown"
        elif p["phase"] == "practice":
            outcome = {"pass": "success", "fail": "failure"}.get(s.get("practice_outcome"), "unknown")
        else:
            reward = _result_reward(output, p["position_id"], s)
            outcome = "unknown" if reward is None else ("success" if reward == 1 else "failure")
        rows.append({k: p.get(k) for k in ("position_id", "run_id", "replicate", "arm", "phase", "task_id",
                                           "family", "memory_view", "pair_key")} | {"outcome": outcome,
                                                                                    "status": s["status"]})
    tokens = costs(output)
    summary = defaultdict(lambda: defaultdict(Counter))
    for r in rows:
        group = r["phase"] if r["phase"] != "evaluation" else "evaluation:" + (r["memory_view"] or "")
        summary[r["arm"]][group][r["outcome"]] += 1
    learning = {}
    for run in tm["runs"]:
        rid = run["run_id"]
        ids = run["practice_position_ids"]
        actor = [tokens[k]["actor"] for k in ids]
        maintenance = sum(tokens[k]["reflection"] + tokens[k]["verification"] for k in ids)
        stream = state["streams"].get(rid, {})
        learning[rid] = {"arm": run["arm"], "replicate": run["replicate"],
                         "practice_actor_tokens": sum(actor), "maintenance_tokens": maintenance,
                         "learning_tokens": sum(actor) + maintenance,
                         "wall_minutes": ((stream["ended_epoch"] - stream["started_epoch"]) / 60
                                          if stream.get("ended_epoch") else None)}
    by_arm = defaultdict(list)
    for rid, v in learning.items():
        by_arm[v["arm"]].append(v)
    arm_costs = {arm: {"learning_tokens_mean": st.mean(v["learning_tokens"] for v in vs),
                       "maintenance_tokens_mean": st.mean(v["maintenance_tokens"] for v in vs),
                       "wall_minutes_mean": (st.mean(v["wall_minutes"] for v in vs)
                                             if all(v["wall_minutes"] is not None for v in vs) else None)}
                 for arm, vs in by_arm.items()}
    report = {"schema": "continuous-memory-v2-report/1", "generated_utc": utc(), "plan": tm["plan"],
              "public_lock_sha256": lock["lock_sha256"],
              "outcomes_by_arm": {a: {g: dict(c) for g, c in groups.items()} for a, groups in summary.items()},
              "learning_costs_by_run": learning, "learning_costs_by_arm": arm_costs,
              "memory_mechanism_by_run": mechanism,
              "interpretation": {
                  "experimental_unit": "independent learning stream; positions share memory and are not independent",
                  "a_live_vs_a_new": "total policy effect including downstream changes in generated memory",
                  "equal_capability_efficiency": "not identified by a final-only development design",
                  "adoption": "direct public action/observation evidence; not proof of causal benefit"},
              "transport": {k: v for k, v in transport_snapshot.items() if k != "requests"},
              "positions": rows,
              "limitations": ["Descriptive development results; no test or threshold applied.",
                              "Synthetic runs exercise the pipeline only and say nothing about real agents.",
                              "Practice pass/fail is the method's learning signal; evaluation results "
                              "were read only after PUBLIC_LOCK.json was written."]}
    if tm["plan"] == "gate":
        live = [m for m in mechanism.values() if m["arm"] == "A-live"]
        control_violations = sum(m["in_flight_deliveries"] for m in mechanism.values() if m["arm"] == "A-new")
        delivered = sum(m["in_flight_deliveries"] for m in live)
        adopted = sum(m["in_flight_adopted_direct_any"] for m in live)
        report["gate_assessment"] = {
            "status": ("control_violation" if control_violations else "adoption_demonstrated" if adopted
                       else "delivery_only" if delivered else "mechanism_not_demonstrated"),
            "strict_live_delivery_pairs": delivered, "strict_live_adoption_pairs": adopted,
            "control_in_flight_delivery_pairs": control_violations,
            "performance_effect_claim": False, "automatic_rerun_or_expansion": False}
    save(output / "REPORT.json", report)
    (output / "REPORT.zh-CN.md").write_text(render_markdown(report))
    if tm["plan"] == "screening":
        # Input for `selection.py --screening-results`: unknown runs are left out of both counts.
        counts = defaultdict(lambda: {"success": 0, "known": 0, "planned": 0, "unknown": 0, "position_ids": []})
        for r in rows:
            counts[r["task_id"]]["planned"] += 1
            counts[r["task_id"]]["position_ids"].append(r["position_id"])
            counts[r["task_id"]]["unknown"] += r["outcome"] == "unknown"
            if r["outcome"] in ("success", "failure"):
                counts[r["task_id"]]["known"] += 1
                counts[r["task_id"]]["success"] += r["outcome"] == "success"
        save(output / "SCREENING_RESULTS.json", dict(sorted(counts.items())))
    return report


def render_markdown(report):
    lines = [f"# v2 运行报告（{report['plan']}）", "",
             f"生成于 {report['generated_utc']}；公开标签锁 `{report['public_lock_sha256'][:16]}…` 先于读取评价结果写入。",
             "", "## 各组结果（成功/失败/未知）", "", "| 组 | 阶段 | 成功 | 失败 | 未知 |", "|---|---|---:|---:|---:|"]
    for arm, groups in sorted(report["outcomes_by_arm"].items()):
        for group, c in sorted(groups.items()):
            lines.append(f"| {arm} | {group} | {c.get('success', 0)} | {c.get('failure', 0)} | {c.get('unknown', 0)} |")
    lines += ["", "## 学习成本（每条学习流平均）", "", "| 组 | 学习 token | 维护 token | 墙时/分钟 |", "|---|---:|---:|---:|"]
    for arm, c in sorted(report["learning_costs_by_arm"].items()):
        wall = "—" if c["wall_minutes_mean"] is None else f"{c['wall_minutes_mean']:.2f}"
        lines.append(f"| {arm} | {c['learning_tokens_mean']:,.0f} | {c['maintenance_tokens_mean']:,.0f} | {wall} |")
    lines += ["", "## 记忆机制（每条学习流）", "",
              "| 学习流 | 条目 | 状态 | 晋升规则 | 新开始送达 | 在途送达 | 在途接收任务 |", "|---|---:|---|---|---:|---:|---:|"]
    for rid, m in sorted(report["memory_mechanism_by_run"].items()):
        lines.append(f"| {rid} | {m['entries']} | {json.dumps(m['status'], ensure_ascii=False)} | "
                     f"{json.dumps(m['promotion_rules'], ensure_ascii=False)} | {m['new_start_deliveries']} | "
                     f"{m['in_flight_deliveries']} | {m['in_flight_recipients']} |")
    if report.get("gate_assessment"):
        lines += ["", "## 机制闸门分级", "", "```json", json.dumps(report["gate_assessment"], ensure_ascii=False, indent=2), "```"]
    lines += ["", "采用指有公开动作和观察支持的实际使用；它不证明因果收益。试用条目、未知结果和失败来源均单独标记。"]
    lines += ["", "## 限制", ""] + [f"- {x}" for x in report["limitations"]] + [""]
    return "\n".join(lines)

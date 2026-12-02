"""Post-run reporting only: public-label lock precedes native result unblinding.

No grader, model, task, solution, or test is executed/imported. Native result.json
is the only native file parsed. Other archive members are opaque hash/CRC input.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import time
import uuid
import zipfile


class ReportIntegrityError(RuntimeError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path, value, *, exclusive=False):
    path = Path(path)
    if exclusive and path.exists():
        raise FileExistsError(path)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".pending")
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n"); handle.flush(); os.fsync(handle.fileno())
        if exclusive:
            # Atomic no-overwrite publication; a rival report cannot replace lock.
            os.link(temp, path)
            temp.unlink()
        else:
            os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise ReportIntegrityError("Incomplete public journal tail: " + str(path))
    rows = [json.loads(line) for line in raw.decode().splitlines()]
    previous, sequence = "0" * 64, None
    for row in rows:
        if "sha256" in row and "previous" in row:
            current = dict(row); signature = current.pop("sha256")
            expected_seq = 1 if sequence is None else sequence + 1
            if current.get("previous") != previous or current.get("seq") != expected_seq or digest(current) != signature:
                raise ReportIntegrityError("Memory journal hash chain mismatch")
            previous, sequence = signature, current["seq"]
        elif "hash" in row and "prev" in row:
            current = dict(row); signature = current.pop("hash")
            expected_seq = 0 if sequence is None else sequence + 1
            if current.get("prev") != previous or current.get("seq") != expected_seq or digest(current) != signature:
                raise ReportIntegrityError("Event journal hash chain mismatch")
            previous, sequence = signature, current["seq"]
    return rows


def public_paths(output):
    output = Path(output)
    paths = [output / "events.jsonl"]
    for directory, pattern in (("memory", "*.jsonl"), ("public", "*.jsonl"), ("snapshots", "*.json")):
        paths.extend(sorted((output / directory).glob(pattern)))
    return [p for p in paths if p.is_file()]


def automatic_labels(output, task_manifest):
    """Public mechanism labels only; never inspect native outcomes here."""
    output = Path(output)
    labels = {"origin": "program_and_budgeted_model_semantic_verifier",
              "independent_human_review": False, "causal_adoption_confirmed": False,
              "runs": {}, "runtime_event_counts": dict(Counter(e.get("kind") for e in read_jsonl(output / "events.jsonl")))}
    for run in task_manifest.get("runs", []):
        rid = run["run_id"]
        path = output / "memory" / (rid + ".jsonl")
        state = {}
        for row in read_jsonl(path):
            event = row.get("event", row)
            if event.get("kind") == "init":
                if event.get("config", {}).get("run_id", rid) != rid:
                    raise ReportIntegrityError("Memory run identity mismatch")
                state = {"entries": {}, "exposures": {}, "feedback": {}, "pending": [], "version": 0}
            else:
                for key, value in event.get("state_updates", {}).items():
                    state[key] = copy.deepcopy(value)
                for key, values in event.get("map_updates", {}).items():
                    state.setdefault(key, {}).update(copy.deepcopy(values))
                for key, values in event.get("map_deletes", {}).items():
                    for item in values:
                        state.get(key, {}).pop(item, None)
        entries = state.get("entries", {})
        exposures = state.get("exposures", {})
        feedback = state.get("feedback", {})
        labels["runs"][rid] = {
            "public_memory_journal_present": path.exists(), "version": state.get("version", 0),
            "entry_status_counts": dict(Counter(e.get("status", "unknown") for e in entries.values())),
            "pending_updates": len(state.get("pending", [])),
            "exposure_attempts": len(exposures),
            "known_response_exposures": sum(e.get("delivery") == "known" for e in exposures.values()),
            "unknown_response_exposures": sum(e.get("delivery") in ("unknown", "dispatch_attempted") for e in exposures.values()),
            "proved_not_sent_selections": sum(e.get("delivery") == "not_sent" for e in exposures.values()),
            "recipients": sorted({e.get("recipient") for e in exposures.values() if e.get("recipient")}),
            "automatic_adopted_feedback": sum(e.get("adopted") is True for e in feedback.values()),
            "automatic_feedback_results": dict(Counter(e.get("result", "unknown") for e in feedback.values())),
            "independent_human_review": False, "causal_effect_established": False,
        }
    # Parse public journals too, to catch malformed/truncated evidence before lock.
    labels["public_event_counts"] = {p.stem: len(read_jsonl(p)) for p in sorted((output / "public").glob("*.jsonl"))}
    return labels


def lock_public_labels(output, task_manifest):
    output = Path(output)
    labels = automatic_labels(output, task_manifest)
    files = {str(p.relative_to(output)): file_hash(p) for p in public_paths(output)}
    core = {"schema": "continuous-memory-public-lock/1", "task_manifest_sha256": digest(task_manifest),
            "files": files, "automatic_labels_sha256": digest(labels), "independent_human_review": False}
    lock_path, labels_path = output / "PUBLIC_LABEL_LOCK.json", output / "PUBLIC_LABELS_AUTO.json"
    if lock_path.exists():
        old = json.loads(lock_path.read_text())
        if any(old.get(key) != value for key, value in core.items()):
            raise ReportIntegrityError("Public evidence changed after label lock; do not relabel after grades")
        if not labels_path.exists() or digest(json.loads(labels_path.read_text())) != core["automatic_labels_sha256"]:
            raise ReportIntegrityError("Locked automatic labels missing or changed")
        return old, labels
    if labels_path.exists():
        if digest(json.loads(labels_path.read_text())) != digest(labels):
            raise ReportIntegrityError("Uncommitted automatic labels changed")
    else:
        atomic_json(labels_path, labels, exclusive=True)
    lock = dict(core, locked_utc=datetime.now(timezone.utc).isoformat(),
                locked_monotonic=time.monotonic(), lock_sha256=digest(core))
    atomic_json(lock_path, lock, exclusive=True)
    return lock, labels


def empty_cost():
    return {"calls_reserved": 0, "submitted_calls": 0, "known_length_calls": 0,
            "settled_input": 0, "settled_output": 0, "settled_total": 0,
            "reasoning_reported_subset": 0, "reasoning_detail_unknown_calls": 0,
            "cached_input_reported_subset": 0, "cache_detail_unknown_calls": 0,
            "input_reserved": 0, "output_reserved": 0, "unsettled_calls": 0,
            "unsettled_actual_lower": 0, "unsettled_commitment_upper": 0,
            "cost_lower": 0, "cost_upper": 0}


def owner_of(key, positions):
    # Match exact position ID, never a run-prefix substring (r01_N vs r01_N2).
    prefix = key.split(":", 1)[0]
    return positions.get(prefix)


def cost_category(record, owner):
    if record.get("role") == "technical":
        return "technical"
    if owner is None:
        return "unmapped"
    if owner.get("phase") in ("evaluation", "zero"):
        return "evaluation"
    if record.get("role") in ("reflection", "verification", "summary"):
        return "maintenance"
    return "execution"


def attribute_costs(records, positions, *, run_id=None, learning_only=False):
    """Use request-level records; snapshot-wide totals must NEVER be added."""
    accounts = {name: empty_cost() for name in ("execution", "maintenance", "evaluation", "technical", "unmapped")}
    for key, record in records.items():
        owner = owner_of(key, positions)
        if run_id is not None and (owner is None or owner.get("run_id") != run_id):
            continue
        category = cost_category(record, owner)
        if learning_only and (owner is None or owner.get("phase") != "practice" or category not in ("execution", "maintenance")):
            continue
        row = accounts[category]
        row["calls_reserved"] += 1
        row["submitted_calls"] += record.get("request_id") is not None
        row["known_length_calls"] += record.get("phase") == "known_length"
        row["input_reserved"] += record.get("input_upper", 0)
        row["output_reserved"] += record.get("output_cap", 0)
        usage = record.get("actual_usage")
        valid = (isinstance(usage, dict) and all(type(usage.get(k)) is int and usage[k] >= 0
                                               for k in ("prompt_tokens", "completion_tokens")))
        if valid:
            row["settled_input"] += usage["prompt_tokens"]
            row["settled_output"] += usage["completion_tokens"]
            detail = usage.get("completion_tokens_details")
            reason = detail.get("reasoning_tokens") if isinstance(detail, dict) else None
            if type(reason) is int and 0 <= reason <= usage["completion_tokens"]:
                row["reasoning_reported_subset"] += reason
            else:
                row["reasoning_detail_unknown_calls"] += 1
            detail = usage.get("prompt_tokens_details")
            cached = detail.get("cached_tokens") if isinstance(detail, dict) else None
            if type(cached) is int and 0 <= cached <= usage["prompt_tokens"]:
                row["cached_input_reported_subset"] += cached
            else:
                row["cache_detail_unknown_calls"] += 1
        elif record.get("phase") != "not_sent":
            row["unsettled_calls"] += 1
            row["unsettled_commitment_upper"] += record.get("input_upper", 0) + record.get("output_cap", 0)
    for row in accounts.values():
        row["settled_total"] = row["settled_input"] + row["settled_output"]
        row["cost_lower"] = row["settled_total"]
        row["cost_upper"] = row["settled_total"] + row["unsettled_commitment_upper"]
    return accounts


def combine_learning(accounts):
    return {key: accounts["execution"][key] + accounts["maintenance"][key] for key in empty_cost()}


def tally(rows):
    counts = Counter(r["outcome"] for r in rows)
    n = len(rows)
    lo, hi = counts["success"], counts["success"] + counts["unknown"]
    return {"denominator": n, "success": counts["success"], "failure": counts["failure"],
            "unknown": counts["unknown"], "success_count_interval": [lo, hi],
            "success_rate_interval": [lo/n, hi/n] if n else None}


def _safe_members(z):
    names = z.namelist()
    if len(set(names)) != len(names) or any(PurePosixPath(n).is_absolute() or ".." in PurePosixPath(n).parts for n in names):
        raise ReportIntegrityError("Unsafe/duplicate archive member")
    return names


def _load_native_result(output, position, pos_state):
    expected = "cmv1-" + position["position_id"].lower().replace("_", "-")
    actual = pos_state.get("trial_name", expected)
    if actual != expected:
        raise ReportIntegrityError("Trial identity differs from fixed position")
    result = Path(output) / "trials" / actual / "result.json"
    if result.is_file() and not result.is_symlink():
        data = result.read_bytes()
        return json.loads(data), str(result), hashlib.sha256(data).hexdigest()
    archive = Path(output).parent / "archives" / (position["position_id"] + ".zip")
    if archive.is_file() and not archive.is_symlink():
        with zipfile.ZipFile(archive) as z:
            names = _safe_members(z)
            if "result.json" not in names:
                return None, None, None
            data = z.read("result.json")  # no verifier file is semantically read
        return json.loads(data), str(archive) + "::result.json", hashlib.sha256(data).hexdigest()
    return None, None, None


def native_outcome(output, position, pos_state):
    row = {k: position.get(k) for k in ("position_id", "run_id", "replicate", "arm", "phase", "snapshot", "task_id", "pair_key")}
    row.update(outcome="unknown", reward=None, native_rewards=None, status=pos_state.get("status", "not_recorded"),
               native_result_source=None, native_result_sha256=None)
    # This function is called ONLY after lock_public_labels returns durably.
    if not (Path(output) / "claims" / "score" / position["position_id"]).is_file():
        row["unknown_reason"] = "native_score_claim_missing"
        return row
    try:
        data, source, sha = _load_native_result(output, position, pos_state)
        if data is None:
            row["unknown_reason"] = "native_result_missing"
            return row
        if data.get("task_name", position["task_id"]) != position["task_id"]:
            raise ReportIntegrityError("Native task identity mismatch")
        expected = "cmv1-" + position["position_id"].lower().replace("_", "-")
        if data.get("trial_name", expected) != expected:
            raise ReportIntegrityError("Native trial identity mismatch")
        row.update(native_result_source=source, native_result_sha256=sha)
        verifier = data.get("verifier_result")
        rewards = verifier.get("rewards") if isinstance(verifier, dict) else None
        row["native_rewards"] = rewards
        value = rewards.get("reward") if isinstance(rewards, dict) else None
        if type(value) not in (float, int) or not math.isfinite(value) or value not in (0, 1):
            row["unknown_reason"] = "missing_or_nonbinary_native_reward"
            return row
        row.update(reward=value, outcome="success" if value == 1 else "failure")
        return row
    except (OSError, ValueError, TypeError, zipfile.BadZipFile, ReportIntegrityError) as exc:
        row["unknown_reason"] = "native_result_unreadable_or_inconsistent: " + type(exc).__name__
        return row


def _epoch(value):
    if isinstance(value, (float, int)):
        return value
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def stream_wall(stream, report_state):
    start = stream.get("started_epoch")
    if start is None:
        start = _epoch(stream.get("started_utc"))
    end = _epoch(stream.get("ended_utc"))
    observed = end if end is not None else _epoch(report_state.get("updated_utc"))
    return {"started_utc": stream.get("started_utc"), "ended_utc": stream.get("ended_utc"),
            "elapsed_seconds": max(0, observed-start) if start is not None and observed is not None else None,
            "right_censored": end is None, "includes_resume_downtime": bool(stream.get("resumed")),
            "overlapping_service_times_summed": False}


def snapshot_reports(output, task_manifest, position_index, all_outcomes):
    result = {}
    for run in task_manifest.get("runs", []):
        rid = run["run_id"]
        result[rid] = {}
        for node in ("mid", "final"):
            path = Path(output) / "snapshots" / f"{rid}_{node}.json"
            scores = [x for x in all_outcomes if x["run_id"] == rid and x["phase"] == "evaluation" and x["snapshot"] == node]
            info = {"native_results": tally(scores), "snapshot_present": path.exists(),
                    "learning_cost": None, "learning_wall_seconds": None}
            if path.exists():
                frozen = json.loads(path.read_text())
                if frozen.get("run_id") != rid or frozen.get("node") != node:
                    raise ReportIntegrityError("Snapshot identity mismatch")
                records = frozen.get("ledger", {}).get("requests")
                if not isinstance(records, dict):
                    raise ReportIntegrityError("Snapshot lacks request-level ledger; cannot safely attribute global totals")
                accounts = attribute_costs(records, position_index, run_id=rid, learning_only=True)
                info.update(learning_cost=combine_learning(accounts), learning_accounts=accounts,
                            learning_wall_seconds=frozen.get("learning_wall_seconds"),
                            runtime_memory_sha256=digest(frozen.get("runtime_memory")),
                            supported_memory_sha256=digest(frozen.get("supported_memory")),
                            status_counts=frozen.get("status_counts", {}),
                            snapshot_file_sha256=file_hash(path))
            result[rid][node] = info
    return result


def verify_trial_archives(output, position_index):
    audit = {"verified": [], "missing": [], "opaque_verifier_files_hashed_not_parsed": True}
    for key in position_index:
        path = Path(output).parent / "archives" / (key + ".zip")
        if not path.exists():
            audit["missing"].append(key)
            continue
        with zipfile.ZipFile(path) as z:
            names = _safe_members(z)
            if z.testzip() is not None:
                raise ReportIntegrityError("Trial archive CRC mismatch: " + key)
            hashes = {}
            for name in names:
                if name.endswith("/"):
                    continue
                h = hashlib.sha256()
                with z.open(name) as handle:
                    for block in iter(lambda: handle.read(1024*1024), b""):
                        h.update(block)
                hashes[name] = h.hexdigest()
        side = path.with_suffix(".manifest.json")
        sha = file_hash(path)
        if side.exists():
            old = json.loads(side.read_text())
            if old.get("files") != hashes or old.get("sha256") != sha:
                raise ReportIntegrityError("Trial archive manifest mismatch: " + key)
        audit["verified"].append({"position_id": key, "path": str(path), "sha256": sha,
                                   "files": len(hashes), "crc_verified": True, "member_sha_verified": side.exists()})
    return audit


def archive_report_boundary(output, position_index, lock):
    output = Path(output)
    target = output.parent / (output.name + "_FINAL.zip")
    side = target.with_suffix(".manifest.json")
    if target.exists():
        if not side.exists():
            raise ReportIntegrityError("Existing final archive lacks manifest")
        existing = json.loads(side.read_text())
        if existing.get("public_label_lock_sha256") != lock["lock_sha256"] or existing.get("sha256") != file_hash(target):
            raise ReportIntegrityError("Existing final archive identity mismatch")
        with zipfile.ZipFile(target) as z:
            names = _safe_members(z)
            if z.testzip() is not None:
                raise ReportIntegrityError("Existing final archive CRC mismatch")
            hashes = {}
            for name in names:
                h = hashlib.sha256()
                with z.open(name) as handle:
                    for block in iter(lambda: handle.read(1024*1024), b""):
                        h.update(block)
                hashes[name] = h.hexdigest()
            if hashes != existing.get("files"):
                raise ReportIntegrityError("Existing final archive member manifest mismatch")
        return existing
    files = [("campaign/"+str(p.relative_to(output)), p) for p in sorted(output.rglob("*"))
             if p.is_file() and not p.is_symlink()]
    for key in position_index:
        for ext in (".zip", ".manifest.json"):
            path = output.parent / "archives" / (key+ext)
            if path.is_file() and not path.is_symlink():
                files.append(("trial_archives/"+path.name, path))
    temp = target.with_name(target.name + "." + uuid.uuid4().hex + ".pending")
    hashes = {}
    try:
        with zipfile.ZipFile(temp, "x", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for name, path in files:
                # Stream large archives; no model sees opaque verifier members.
                h = hashlib.sha256()
                with path.open("rb") as src, z.open(name, "w", force_zip64=True) as dst:
                    for block in iter(lambda: src.read(1024*1024), b""):
                        h.update(block); dst.write(block)
                hashes[name] = h.hexdigest()
        with zipfile.ZipFile(temp) as z:
            if z.testzip() is not None:
                raise ReportIntegrityError("Final archive CRC mismatch")
            for name in _safe_members(z):
                h = hashlib.sha256()
                with z.open(name) as handle:
                    for block in iter(lambda: handle.read(1024*1024), b""):
                        h.update(block)
                if h.hexdigest() != hashes[name]:
                    raise ReportIntegrityError("Final archive member hash mismatch")
        os.replace(temp, target)
        record = {"schema": "continuous-memory-final-archive/1", "scope": "report_sealing_boundary",
                  "sha256": file_hash(target), "path": str(target), "files": hashes,
                  "crc_verified": True, "member_sha256_verified": True,
                  "public_label_lock_sha256": lock["lock_sha256"],
                  "later_controller_status_updates_included": False}
        atomic_json(side, record, exclusive=True)
        return record
    finally:
        if temp.exists():
            temp.unlink()


def _render(report):
    total = report["native_results"]["all_positions"]
    lines = ["# 异步持续记忆：完整开发对照报告", "", report["interpretation"], "",
             f"固定分母 {total['denominator']}：成功 {total['success']}，失败 {total['failure']}，未知 {total['unknown']}；成功数范围 {total['success_count_interval']}。",
             "", "## 原生结果", "", "|运行流|阶段/节点|成功|失败|未知|分母|", "|---|---|---:|---:|---:|---:|"]
    for key, row in report["native_results"]["by_run_phase_node"].items():
        lines.append(f"|{key[0]}|{key[1]}/{key[2]}|{row['success']}|{row['failure']}|{row['unknown']}|{row['denominator']}|")
    lines += ["", "## 全额成本", "", "思考是输出子集，不重复相加；缓存不从逻辑token中扣除。未结算请求实际成本下界可为0，完整承诺保留。技术成本单列，不混入某个方法流。", "",
              "|账本|请求claim|已结算输入|已结算输出|其中已报告思考|未结算承诺上界|token范围|", "|---|---:|---:|---:|---:|---:|---|"]
    for name, cost in report["cost_accounts"].items():
        lines.append(f"|{name}|{cost['calls_reserved']}|{cost['settled_input']}|{cost['settled_output']}|{cost['reasoning_reported_subset']}|{cost['unsettled_commitment_upper']}|{cost['cost_lower']}–{cost['cost_upper']}|")
    lines += ["", "## 每流真实墙时及冻结节点", "", "|运行流|学习实际秒数/删失|中期可用记忆秒数|最终可用记忆秒数|", "|---|---:|---:|---:|"]
    for rid, wall in report["stream_walls"].items():
        snaps = report["snapshots"].get(rid, {})
        lines.append(f"|{rid}|{wall['elapsed_seconds']} / {wall['right_censored']}|{snaps.get('mid',{}).get('learning_wall_seconds')}|{snaps.get('final',{}).get('learning_wall_seconds')}|")
    lines += ["", "节点成本逐请求按run_id过滤，仅累积本流practice执行＋维护；没有把快照里的全campaign账本总量直接相加。详表与每个位置的native结果见REPORT.json。真实墙时包含排队、工具、原生检查、维护及归档；不是HTTP耗时之和。", "",
              "## 公开标签与解释边界", "", "公开events/public/memory/snapshots及自动机制标签已先锁哈希，再打开native result.json。标签是程序记录与预算内模型语义核验产生；独立人工采用审查尚未做，不能称双盲或据此证明采用因果。", "",
              "本轮是开发描述：未预设可确认的Q*与非劣检验，不宣称同等能力、省token且省墙时的效果已经成立。未知分数和未知成本不删去、不填零；多次测量不是更多独立学习流。", "",
              f"已有trial ZIP通过检查 {len(report['trial_archive_audit']['verified'])} 份；缺失 {len(report['trial_archive_audit']['missing'])} 个位置的trial ZIP（未启动/中断位置仍在分母）。完整封包覆盖报告封存时刻的现有证据；后续控制器状态更新不冒充已在封包中。ZIP SHA、成员SHA与CRC结果见同名外部manifest。", ""]
    return "\n".join(lines)


def finalize(output, manifest, state, transport_snapshot):
    """Called by the stopped/drained coordinator at reporting time, never pre-run."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if state.get("stage") not in ("reporting", "complete", "stopped_requires_repair"):
        raise ReportIntegrityError("Native unblinding permitted only at explicit reporting/final stop boundary")
    task_manifest = manifest.get("task_manifest", manifest)
    positions_list = task_manifest["positions"]
    positions = {p["position_id"]: p for p in positions_list}
    if len(positions) != len(positions_list):
        raise ReportIntegrityError("Duplicate manifest position IDs")
    lock, labels = lock_public_labels(output, task_manifest)  # MUST precede all native reads
    if not isinstance(transport_snapshot.get("requests"), dict):
        raise ReportIntegrityError("Final report requires request-level transport ledger")
    input_hash = digest({"manifest": manifest, "transport": transport_snapshot})
    report_path = output / "REPORT.json"
    if report_path.exists():
        previous = json.loads(report_path.read_text())
        if previous.get("report_input_sha256") != input_hash or previous.get("public_label_lock_sha256") != lock["lock_sha256"]:
            raise ReportIntegrityError("Report inputs changed; preserve prior report rather than silently rewrite")
        if not (output / "REPORT.zh-CN.md").exists():
            _write_markdown(output, previous)
        archive_report_boundary(output, positions, lock)
        return previous
    # Preserve immutable report-boundary copies before unblinding results.
    for name, value in (("MANIFEST", manifest), ("STATE", state), ("TRANSPORT", transport_snapshot)):
        path = output / ("REPORT_INPUT_" + name + ".json")
        if path.exists():
            if name != "STATE" and digest(json.loads(path.read_text())) != digest(value):
                raise ReportIntegrityError("Report boundary input changed after interrupted sealing")
        else:
            atomic_json(path, value, exclusive=True)
    state = json.loads((output / "REPORT_INPUT_STATE.json").read_text())
    outcomes = [native_outcome(output, p, state.get("positions", {}).get(p["position_id"], {})) for p in positions_list]
    grouped = defaultdict(list)
    for item in outcomes:
        grouped[(item["run_id"], item["phase"], item["snapshot"] or "practice")].append(item)
    group_counts = {key: tally(rows) for key, rows in sorted(grouped.items())}
    records = transport_snapshot["requests"]
    costs = attribute_costs(records, positions)
    run_ids = sorted({p["run_id"] for p in positions_list})
    per_run = {rid: attribute_costs(records, positions, run_id=rid) for rid in run_ids}
    by_arm = {arm: tally([r for r in outcomes if r["arm"] == arm]) for arm in sorted({p["arm"] for p in positions_list})}
    arm_nodes = defaultdict(list)
    for item in outcomes:
        arm_nodes[(item["arm"], item["phase"], item["snapshot"] or "practice")].append(item)
    archive_audit = verify_trial_archives(output, positions)
    report = {"schema": "continuous-memory-report/1", "generated_utc": datetime.now(timezone.utc).isoformat(),
              "report_input_sha256": input_hash, "public_label_lock_sha256": lock["lock_sha256"],
              "public_labels_locked_before_native_unblinding": True,
              "interpretation": "本轮仅为完整开发对照的描述性结果；没有确认非劣、同等能力效率提升或共享因果效果。",
              "claims": {"noninferiority_established": False, "equal_ability_efficiency_established": False,
                         "causal_sharing_benefit_established": False, "independent_human_adoption_review": False},
              "native_results": {"all_positions": tally(outcomes), "by_arm_all_phases_descriptive": by_arm,
                                 "by_run_phase_node": [[list(k), v] for k,v in group_counts.items()],
                                 "by_arm_phase_node": [[list(k), tally(v)] for k,v in sorted(arm_nodes.items())],
                                 "positions": outcomes},
              "cost_accounts": costs, "costs_by_run": per_run,
              "reasoning_is_output_subset": True, "cash_cost_usd": None,
              "snapshots": snapshot_reports(output, task_manifest, positions, outcomes),
              "stream_walls": {r["run_id"]: stream_wall(state.get("streams", {}).get(r["run_id"], {}), state)
                               for r in task_manifest.get("runs", [])},
              "automatic_public_labels": labels,
              "trial_archive_audit": archive_audit,
              "archive": {"path": str(output.parent / (output.name+"_FINAL.zip")),
                          "manifest": str(output.parent / (output.name+"_FINAL.manifest.json")),
                          "scope": "report_sealing_boundary", "verification": "external_manifest"},
              "limitations": ["自动公开反馈未经独立人工审查；存在共同模型/设计者偏差。",
                              "相同任务多快照/多次采样不是独立学习流；仅开发描述。",
                              "未结算上界是请求预留包络，不是已知真实消耗；迟到回执不能回写生成时点。",
                              "全campaign累计成本必须按请求归属筛到每流；技术与评价成本另列。",
                              "归档不包含封存后控制器继续写入的状态；不为补档重跑或补评。"]}
    atomic_json(report_path, report, exclusive=True)
    _write_markdown(output, report)
    archive_report_boundary(output, positions, lock)
    return report


def _write_markdown(output, report):
    view = copy.deepcopy(report)
    view["native_results"]["by_run_phase_node"] = {tuple(k): v for k,v in report["native_results"]["by_run_phase_node"]}
    fd = os.open(Path(output) / "REPORT.zh-CN.md", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(_render(view)); handle.flush(); os.fsync(handle.fileno())

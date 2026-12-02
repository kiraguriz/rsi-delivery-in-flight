"""Lock public mechanism labels before reading even synthetic outcome fixtures."""
import json
from collections import Counter
from pathlib import Path

from continuous_memory_executor_v2_1_1.common import save, utc
from continuous_memory_executor_v2_1_1.report import lock_public
from . import settings

COUNTS = ("note_written", "note_released", "note_first_delivery", "note_exposure", "note_used",
          "note_not_delivered", "share_not_leading", "share_over_limit", "note_stop_judgment")


def cost_at(events, keys, until=float("inf")):
    sent, usage = {}, {}
    for event in events:
        if event.get("position") not in keys:
            continue
        if event["kind"] == "request_sent" and event["sent_at"] <= until:
            sent[event["request_key"]] = event
        elif event["kind"] == "request_result" and event["monotonic"] <= until:
            if event["outcome"] in {"known_stop", "known_length"} and event.get("usage"):
                usage[event["request_key"]] = event["usage"]
    known = [usage[k] for k in sent if k in usage]
    pending = len(set(sent) - set(usage))
    inputs = sum(u["prompt_tokens"] for u in known)
    outputs = sum(u["completion_tokens"] for u in known)
    return {"input_tokens_known": inputs, "output_tokens_known": outputs,
            "cache_tokens_known": sum((u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) for u in known),
            "unsettled_requests": pending, "input_reserved_unsettled": pending * settings.INPUT_CAP,
            "output_reserved_unsettled": pending * settings.OUTPUT_CAP,
            "tokens_accounted": inputs + outputs + pending * (settings.INPUT_CAP + settings.OUTPUT_CAP),
            "requests_sent": len(sent)}


def finalize(output, manifest, state, transport_snapshot, *, synthetic, read_score=None):
    output = Path(output)
    if (output / "PUBLIC_LOCK.json").exists():
        raise RuntimeError("one-shot public lock already exists")
    events = [json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()]
    labels = {}
    for group in manifest["task_manifest"]["groups"]:
        own = [e for e in events if e.get("group_id") == group["group_id"]]
        counts = Counter(e["kind"] for e in own)
        labels[group["group_id"]] = {k: counts[k] for k in COUNTS}
        labels[group["group_id"]].update(
            total_exposures=counts["note_exposure"] + counts["note_first_delivery"],
            early_delivery=sum(e["kind"] == "note_first_delivery" and e["early"] for e in own),
            early_used=sum(e["kind"] == "note_used" and e["early"] for e in own),
            share_command_output_tokens=sum(e["tokens"] for e in own if e["kind"] == "share_output_meter"),
            accepted_note_text_output_tokens=sum(e["tokens"] for e in own if e["kind"] == "note_text_output_meter"),
            note_input_tokens=sum(e.get("note_tokens", 0) for e in own if e["kind"] == "request_sent"))
    save(output / "MECHANISM_LABELS.json", labels)
    save(output / "STATUS.json", state)
    lock = lock_public(output, state)
    # No evaluation file has been read above this line.
    if read_score is None:
        if not synthetic:
            raise RuntimeError("native score reader must be supplied after preparation/approval")
        read_score = lambda key: json.loads((output / "outcomes" / f"{key}.json").read_text())["reward"]
    rows = []
    for group in manifest["task_manifest"]["groups"]:
        keys = group["position_ids"]
        outcomes = {}
        for key in keys:
            entry = state["positions"][key]
            score = read_score(key) if entry["status"] == "finished" else None
            outcomes[key] = "success" if score == 1 else "failure" if score == 0 else "unknown"
        successes = [k for k in keys if outcomes[k] == "success"]
        first = min(successes, key=lambda k: state["positions"][k]["ended_at"]) if successes else None
        timing = state["groups"][group["group_id"]]
        rows.append({"group_id": group["group_id"], "task_id": group["task_id"], "arm": group["arm"],
                     "positions": {k: {**state["positions"][k], "result": outcomes[k],
                                       **cost_at(events, {k})} for k in keys},
                     "success": len(successes), "failure": list(outcomes.values()).count("failure"),
                     "unknown": list(outcomes.values()).count("unknown"), "at_least_one_pass": bool(successes),
                     "wall_seconds": timing["ended_at"] - timing["started_at"],
                     "started_positions": sum(state["positions"][k]["status"] != "pending" for k in keys),
                     "first_success": None if first is None else {
                         "position": first, "ended_at": state["positions"][first]["ended_at"],
                         "elapsed_seconds": state["positions"][first]["ended_at"] - timing["started_at"],
                         **cost_at(events, set(keys), state["positions"][first]["ended_at"])},
                     "mechanism": labels[group["group_id"]], **cost_at(events, set(keys))})
    written = [e["note"]["text"] for e in events if e["kind"] == "note_written"]
    report = {"schema": "share-as-you-go-report/1", "utc": utc(), "synthetic": synthetic,
              "groups": rows, "budget": manifest["budget"], "public_lock": lock,
              "transport": transport_snapshot, "cash_cost_usd": None,
              "evaluation": {"model_calls": 0, "native_grading_executed": not synthetic},
              "memory": {"note_texts_written": len(written), "included_in_execution_cost": True},
              "limitations": ["synthetic runs prove mechanics only", "behavioral use is a heuristic; manual audit needed",
                              "error recurrence and contradicted notes require later public-record annotation"]}
    save(output / "REPORT.json", report)
    return report

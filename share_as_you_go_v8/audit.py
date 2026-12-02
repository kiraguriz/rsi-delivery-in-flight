"""Read-only check of saved dry-run evidence; no task, model or environment access."""
import argparse
import hashlib
import json
import tarfile
from collections import Counter, defaultdict
from pathlib import Path

from continuous_memory_executor_v2_1_1.common import digest
from continuous_memory_executor_v2_1_1.run import TECHNICAL_PROMPTS
from nonsecurity_screen2 import model
from . import settings


def audit(output):
    output = Path(output)
    archive_path = output / "records.tar.gz"
    archived = {}
    if archive_path.exists():
        metadata_path = output / "ARCHIVE.json"
        if metadata_path.exists():
            metadata = json.loads(metadata_path.read_text())
            assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == metadata["sha256"]
        # Read members directly: do not extract files or trust member paths.
        with tarfile.open(archive_path, "r:gz") as archive:
            archived = {m.name: archive.extractfile(m).read() for m in archive.getmembers() if m.isfile()}
    def read(relative):
        path = output / relative
        return path.read_bytes() if path.is_file() else archived[relative]
    report = json.loads((output / "REPORT.json").read_text())
    manifest = json.loads((output / "MANIFEST.json").read_text())
    events = [json.loads(line) for line in read("events.jsonl").splitlines()]
    assert report["synthetic"] is True
    assert next(e for e in events if e["kind"] == "plan_bound")["manifest_sha256"] == digest(manifest)
    for name, sha in report["public_lock"]["files"].items():
        assert hashlib.sha256(read(name)).hexdigest() == sha, name
    requests = {}
    request_paths = {str(p.relative_to(output)) for p in (output / "transport").glob("*.request.json")}
    request_paths.update(n for n in archived if n.startswith("transport/") and n.endswith(".request.json"))
    for name in request_paths:
        body = json.loads(read(name))
        requests[digest(body)] = body
    by_arm = defaultdict(Counter)
    spans = []
    for group in report["groups"]:
        own = [e for e in events if e.get("group_id") == group["group_id"]]
        starts = [e for e in own if e["kind"] == "position_started"]
        assert len(starts) == settings.TEAM and len({e["started_at"] for e in starts}) == 1
        spans.append((min(e["monotonic"] for e in own), max(e["monotonic"] for e in own if e["kind"] == "position_ended"),
                      group["task_id"]))
        ends = {e["author"]: e["ended_at"] for e in own if e["kind"] == "author_finished"}
        notes = {e["note"]["id"]: e["note"] for e in own if e["kind"] == "note_written"}
        releases = {e["note_id"]: e["released_at"] for e in own if e["kind"] == "note_released"}
        delivered = set()
        for event in own:
            if event["kind"] in {"note_exposure", "note_first_delivery"}:
                assert event["recipient"] != event["author"]
                assert releases[event["note_id"]] <= event["sent_at"]
                body = requests[event["payload_hash"]]
                block = body["messages"][-1]["content"].split("\n\n[TEAM NOTES]", 1)[1]
                note = notes[event["note_id"]]
                assert f"#{note['id']}  agent {note['author']}, step {note['step']}" in block
                assert note["text"] in block
                if group["arm"] == "on_finish":
                    assert ends[event["author"]] <= event["sent_at"]
                if event["kind"] == "note_first_delivery":
                    pair = (event["recipient"], event["note_id"])
                    assert pair not in delivered
                    delivered.add(pair)
                    assert event["early"] == (event["sent_at"] < ends[event["author"]])
        if group["arm"] == "none":
            assert not releases and not delivered
        stats = by_arm[group["arm"]]
        stats.update(group["mechanism"])
        stats.update(groups=1, positions=len(group["positions"]), success=group["success"],
                     failure=group["failure"], unknown=group["unknown"], requests=group["requests_sent"],
                     tokens=group["tokens_accounted"])
    # Groups may overlap, but never more than GROUPS_IN_PARALLEL at once, and never beyond the container cap.
    for i, (s1, e1, t1) in enumerate(spans):
        assert not any(t1 == t2 and s1 < e2 and s2 < e1 for s2, e2, t2 in spans[i + 1:]), "same-task groups overlapped"
    edges = sorted([(s, 1) for s, _, _ in spans] + [(e, -1) for _, e, _ in spans], key=lambda x: (x[0], x[1]))
    running = peak_groups = 0
    for _, step in edges:
        running += step
        peak_groups = max(peak_groups, running)
    assert peak_groups <= settings.GROUPS_IN_PARALLEL
    assert report["transport"]["inflight_peak"] <= settings.LANES
    all_kinds = Counter(e["kind"] for e in events)
    assert all_kinds["share_over_limit"] and all_kinds["share_not_leading"]
    assert any(len(e["note"]["text"]) == 300 for e in events if e["kind"] == "note_written")
    assert by_arm["live"]["early_delivery"] > 0
    positions = len(manifest["task_manifest"]["positions"])
    assert sum(len(g["positions"]) for g in report["groups"]) == positions
    technical = [b for b in requests.values() if b["messages"][-1]["content"] in TECHNICAL_PROMPTS]
    assert len(technical) == manifest["budget"]["technical_calls"]
    assert all(b["model"] == model.ALIAS and b["chat_template_kwargs"] == {"reasoning_effort": model.REASONING_EFFORT}
               for b in requests.values())
    return {"ok": True, "synthetic": True, "groups": len(report["groups"]), "positions": positions,
            # Paired seeds make some first requests identical across arms, so bodies are fewer than files.
            "requests": len(request_paths), "unique_request_bodies": len(requests),
            "api_inflight_peak": report["transport"]["inflight_peak"], "groups_running_peak": peak_groups,
            "by_arm": dict(by_arm), "public_lock_files_verified": len(report["public_lock"]["files"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.output), ensure_ascii=False, indent=2))

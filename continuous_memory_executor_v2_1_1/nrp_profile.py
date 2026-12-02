"""NRP MiniMax profile for the next executor: 4 lanes, carry-over ledger (offline).

User decision, 2026-10-20: the old Kimi unknown request is charged permanently at
its 11,344-token upper bound, is never resent, and no longer holds a concurrency
slot in the next executor; scheduling is designed for 4 lanes. campaign01 and the
old nrp_api_v1 client state are not changed by this module.

Limits follow NRP's fair-use page (2026-10-04) and the measurements in
nrp_concurrency_research_20261020/REPORT.zh-CN.md.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .scheduler import AdmissionConfig, AdmissionCore, AdaptiveLanes

PACKAGE_ROOT = Path(__file__).resolve().parent
LEDGER = PACKAGE_ROOT / "NRP_CARRYOVER_LEDGER.json"
REPO_SUBTREE = PACKAGE_ROOT.parent        # 10_rsiagent_self_improvement

MINIMAX_4_LANES = {
    "model": "minimax-m2",
    "context_tokens": 204_800,
    "policy_max_concurrency": 8,          # NRP per-user table; not auto-enforced
    "lanes": 4,
    "lanes_floor": 2,
    "context_budget": 71_680,             # floor(0.35 * 204,800)
    "reservation": "prompt_plus_cap",     # strictest reading until NRP answers
    "max_tokens": {"actor": 4096, "evaluation": 4096, "reflection": 8192,
                   "verification": 8192, "technical": 1024},
    "min_gap_s": 0.0,                     # v1 used a fixed 3 s gap
    "output_tokens_per_window": 200_000,  # the one limit NRP enforces (HTTP 429)
}


class CarryoverError(ValueError):
    pass


def admission_config(profile: dict = MINIMAX_4_LANES, *, external_reserved: int = 0) -> AdmissionConfig:
    """external_reserved stays 0: the closed Kimi request holds no MiniMax capacity."""
    return AdmissionConfig(lanes=profile["lanes"], context_budget=profile["context_budget"],
                           reservation=profile["reservation"], external_reserved=external_reserved,
                           output_tokens_per_window=profile["output_tokens_per_window"],
                           min_gap_s=profile["min_gap_s"])


def build_admission(profile: dict = MINIMAX_4_LANES, **adaptive) -> tuple[AdmissionCore, AdaptiveLanes]:
    core = AdmissionCore(admission_config(profile))
    controller = AdaptiveLanes(core, ceiling=profile["lanes"], floor=profile["lanes_floor"], **adaptive)
    return core, controller


def output_cap(role: str, profile: dict = MINIMAX_4_LANES) -> int:
    return profile["max_tokens"][role]


def load_carryover(path: Path = LEDGER, *, verify_sources: bool = True) -> dict:
    """Load and validate the carry-over ledger; refuse anything that would hold a slot or allow replay."""
    ledger = json.loads(Path(path).read_text())
    if ledger.get("schema") != 1 or not ledger.get("decision", {}).get("text"):
        raise CarryoverError("ledger schema/decision missing")
    entries = ledger.get("entries")
    if not isinstance(entries, list) or not entries:
        raise CarryoverError("ledger has no entries")
    for e in entries:
        if e.get("replay_forbidden") is not True:
            raise CarryoverError("carried-over unknown requests must never be resent")
        if e.get("concurrency_slots") != 0 or e.get("concurrency_reservation_tokens") != 0:
            raise CarryoverError("closed entries hold no concurrency")
        lo, hi = e.get("charge_tokens_lower_bound"), e.get("charge_tokens_upper_bound")
        if not (isinstance(lo, int) and isinstance(hi, int) and 0 <= lo <= hi):
            raise CarryoverError("charge bounds required")
        if not e.get("request_id") or not e.get("body_sha256"):
            raise CarryoverError("request id and body hash required")
        if verify_sources and e.get("source_job"):
            source = REPO_SUBTREE / e["source_job"]
            if hashlib.sha256(source.read_bytes()).hexdigest() != e["source_job_sha256"]:
                raise CarryoverError("source job changed: " + e["source_job"])
    return ledger


def forbidden(ledger: dict) -> dict:
    return {"request_ids": {e["request_id"] for e in ledger["entries"]},
            "body_sha256": {e["body_sha256"] for e in ledger["entries"]}}


def check_not_forbidden(request_id: str, body_sha256: str, ledger: dict) -> None:
    """Call before every dispatch: a closed unknown request is never resent."""
    blocked = forbidden(ledger)
    if request_id in blocked["request_ids"] or body_sha256 in blocked["body_sha256"]:
        raise CarryoverError("refusing to resend a closed unknown request")


def carryover_charge(ledger: dict) -> dict:
    """Token charge carried into whole-study totals (reports use the upper bound)."""
    return {"lower": sum(e["charge_tokens_lower_bound"] for e in ledger["entries"]),
            "upper": sum(e["charge_tokens_upper_bound"] for e in ledger["entries"])}

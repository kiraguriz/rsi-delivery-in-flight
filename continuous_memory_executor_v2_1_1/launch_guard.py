"""Read-only start-up checks for the next executor.

The next executor uses its own admission (4 MiniMax lanes) instead of the old
nrp_api_v1 slots. Running it while campaign01 still sends MiniMax requests would
exceed the planned lanes and 35% budget, so it refuses to start until
campaign01's monitor state reports completion. Nothing here reads or locks the
old client's private state.
"""
from __future__ import annotations

import json
from pathlib import Path

from .nrp_profile import LEDGER, REPO_SUBTREE, CarryoverError, load_carryover

CAMPAIGN01_MONITOR = REPO_SUBTREE / "terminal_bench_continuous_memory_executor_v1" / "MONITOR_STATE.json"


def campaign01_status(path: Path = CAMPAIGN01_MONITOR) -> dict:
    try:
        state = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {"ok": False, "reason": "campaign01 monitor state missing; cannot confirm it has stopped"}
    if state.get("live_run_started") and not state.get("complete"):
        return {"ok": False, "reason": "campaign01 still running ({}/{} positions); it holds a MiniMax lane"
                .format(state.get("terminal_positions"), state.get("total_positions"))}
    return {"ok": True, "reason": "campaign01 complete" if state.get("complete") else "campaign01 not started"}


def preflight(ledger_path: Path = LEDGER, monitor_path: Path = CAMPAIGN01_MONITOR) -> dict:
    checks = {"campaign01": campaign01_status(monitor_path)}
    try:
        load_carryover(ledger_path)
        checks["carryover_ledger"] = {"ok": True, "reason": "closed Kimi unknown: charged, never resent, no slot"}
    except (CarryoverError, OSError, ValueError) as exc:
        checks["carryover_ledger"] = {"ok": False, "reason": str(exc)}
    return {"ok": all(c["ok"] for c in checks.values()), "checks": checks}

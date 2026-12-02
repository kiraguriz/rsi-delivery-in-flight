"""Mock task profiles for the synthetic coordinator run (offline pipeline tests only)."""
import hashlib


def default_profiles(task_manifest, *, tool_s=0.03, verify_s=0.01):
    """Deterministic durations of 2-9 actor calls and one shared hint per family.

    Different durations make some same-family tasks finish while others still run,
    which is what creates in-flight delivery opportunities in a clustered stream.
    """
    profiles = {}
    for task, info in task_manifest["tasks"].items():
        h = int(hashlib.sha256(task.encode()).hexdigest(), 16)
        profiles[task] = {"calls": 2 + h % 8, "tool_s": tool_s, "verify_s": verify_s,
                          "pass_p": 0.6, "hint": info["family"] + "-trick"}
    return profiles

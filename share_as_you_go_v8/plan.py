"""Replaceable plan for share-as-you-go runs after the gate; no task contents, environment or live client access.

Same layout as the gate (each task: ABCCBA groups of TEAM copies, seeds paired across arms), with
the limits in settings.py: one group at a time, 32,768 input and 32,768 output per request.
"""
import hashlib
import json
from pathlib import Path

from nonsecurity_screen1.screen1 import CANDIDATES, campaign01_instruction
from nonsecurity_screen2 import model
from . import settings

HERE = Path(__file__).resolve().parent
PLAN = HERE / "plans" / "TASK_MANIFEST_v8.json"
MASTER = 20261030                  # v6: fresh draws; plans for runs set their own seeds
# v6: plans for the screen and round 3 name their own tasks (share_as_you_go_screen_v6).
DEFAULT_TASKS = ("cancel-async-tasks", "build-pmars", "code-from-image")  # tests and the freeze only
TECHNICAL_CALLS, TECHNICAL_OUTPUT = 3, settings.TECHNICAL_OUTPUT
POSITION_WALL = settings.ACTOR_SECONDS + 2400   # v8: one trial plus v5's 2,400 s of setup and grading margin
GROUP_WALL = POSITION_WALL + 300                 # one position plus environment and teardown margin
SHARE_INSTRUCTION = '''You are one of 4 agents working on this same task at the same time, each in a separate, identical copy of the environment. When you learn something a teammate would want to know — a fact about the environment, the cause or fix of an error, or an approach you tried and whether it worked — share it in one line, as a separate command: `share fact|tried|idea "<what you found>"`. Teammates' notes, if any, appear in a [TEAM NOTES] block that is rebuilt at every step; NEW marks notes you have not seen before. Check them yourself before relying on them. Do not share decisions to stop or claims that the task is finished.'''
ARMS = ("none", "on_finish", "live")
assert settings.TEAM == 4, "SHARE_INSTRUCTION names a team of 4"


def budget(tasks):
    """Protocol maxima (every copy at 32 replies) plus the three technical requests."""
    groups, environments = tasks * 6, tasks * 6 * settings.TEAM
    calls = environments * settings.ACTOR_CALLS_MAX
    output = calls * settings.OUTPUT_CAP + TECHNICAL_CALLS * TECHNICAL_OUTPUT
    rounds = -(-groups // settings.GROUPS_IN_PARALLEL)
    return {"groups": groups, "environments": environments, "native_scores_planned": environments,
            "model_calls_max": calls + TECHNICAL_CALLS,
            "role_call_caps": {"evaluation": calls, "technical": TECHNICAL_CALLS},
            "input_tokens_reserved_max": (calls + TECHNICAL_CALLS) * settings.INPUT_CAP,
            "output_tokens_reserved_max": output,
            "hard_token_reservation": (calls + TECHNICAL_CALLS) * settings.INPUT_CAP + output,
            "position_wall_seconds": POSITION_WALL, "group_wall_seconds": GROUP_WALL,
            "overall_wall_seconds": rounds * GROUP_WALL, "cleanup_seconds": 1200, "technical_calls": TECHNICAL_CALLS}


CAP_SENTENCE = "You have at most 32 responses including completion confirmation. "


def instruction_suffix():
    """campaign01's rules without its reply-count sentence: v8 has no reply cap to tell the model about."""
    common = campaign01_instruction()
    if common.count(CAP_SENTENCE) != 1:
        raise ValueError("campaign01 instruction no longer names its 32-response cap")
    return common.replace(CAP_SENTENCE, "") + "\n\n" + SHARE_INSTRUCTION


def make_plan(tasks=None):
    tasks = list(DEFAULT_TASKS if tasks is None else tasks)
    known = {r["task"]: r for r in json.loads(CANDIDATES.read_text())["chosen"]}
    if not set(tasks) <= set(known):
        raise ValueError("Tasks must come from the screened candidates")
    if not 1 <= len(tasks) <= 5 or len(set(tasks)) != len(tasks):
        raise ValueError("A run takes 1 to 5 distinct tasks")
    heavy = [t for t in tasks if float(str(known[t]["memory"]).rstrip("Gg")) > settings.TASK_MEMORY_MAX_GB]
    if heavy:
        raise ValueError(f"{settings.CONTAINERS} copies need tasks declaring at most "
                         f"{settings.TASK_MEMORY_MAX_GB}G: " + ", ".join(heavy))
    groups, positions = [], []
    for index, task in enumerate(tasks):
        repeats = dict.fromkeys(ARMS, 0)
        for slot, letter in enumerate((0, 1, 2, 2, 1, 0), 1):
            arm = ARMS[(letter + index) % 3]
            repeats[arm] += 1
            gid = f"t{index+1:02d}-g{slot:02d}-{arm}"
            ids = []
            for replica in range(1, settings.TEAM + 1):
                key = f"{gid}-r{replica}"
                # Paired across arms: the same task, repetition and replica share one seed,
                # so arms differ only in when notes are released.
                seed = int.from_bytes(hashlib.sha256(
                    f"{MASTER}:{task}:{repeats[arm]}:{replica}".encode()).digest()[:4], "big") & 0x7fffffff
                positions.append({"position_id": key, "group_id": gid, "run_id": gid,
                                  "task_id": task, "arm": arm, "replicate": replica,
                                  "repetition": repeats[arm], "seed": seed, "phase": "evaluation", "wave": 0})
                ids.append(key)
            groups.append({"group_id": gid, "task_id": task, "arm": arm,
                           "position_ids": ids, "waves": [ids], "workers": settings.TEAM})
    return {"schema": "share-as-you-go-v8/1", "master_seed": MASTER,
            "model": model.describe(), "settings": settings.describe(),
            "tasks": {t: {"task_id": t, "memory": known[t]["memory"]} for t in tasks}, "positions": positions,
            "groups": groups, "order": [g["group_id"] for g in groups], "runs": [],
            "instruction_suffix": instruction_suffix(),
            "execution": {"max_containers": settings.CONTAINERS, "max_api_lanes": settings.LANES,
                          "groups_in_parallel": settings.GROUPS_IN_PARALLEL,
                          "actor_calls_max": settings.ACTOR_CALLS_MAX,
                          "actor_timeout_seconds": settings.ACTOR_SECONDS, "input_cap": settings.INPUT_CAP,
                          "output_cap": settings.OUTPUT_CAP, "notes_cap": settings.NOTES_CAP,
                          "temperature": 1.0, "top_p": 0.95, "top_k": 40},
            "budget": budget(len(tasks)), "budget_reference": {str(n): budget(n) for n in range(1, 6)}}


def execution_manifest(plan):
    return {"task_manifest": plan, "budget": plan["budget"], "outcome_signal": False,
            "memory_payload_tokens_max": settings.NOTES_CAP, "model": plan["model"]}

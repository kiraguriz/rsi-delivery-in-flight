"""Prespecified diagnostic, without changing any previous experiment."""
import hashlib
import json
from pathlib import Path
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID = 'opus-transfer-live1'
OUTPUT = BASE / RUN_ID
PROFILE = HERE / 'luna-cpa.toml'
LIMITS = dict(budget_usd=3.0, max_requests=2000, max_tokens=30_000_000)
WORK_SECONDS = 21600
CLEANUP_SECONDS = 1800
ARMS = ('N', 'A', 'H', 'L')
SOURCE = 'git-multibranch'
TARGETS = ('configure-git-webserver', 'nginx-request-logging')
TASK_DIRS = {
    SOURCE: BASE / 'continuous-memory-v1/tasks' / SOURCE,
    TARGETS[0]: BASE / 'continuous-memory-v1/tasks' / TARGETS[0],
    TARGETS[1]: BASE / 'skill-stream12-preparation/tasks' / TARGETS[1],
}
UNKNOWN_ID = 'c795b8215e1f4662b19160de4fae62c7'
NOTE_CAP = 2000
PIECE_CAP = 600
SEED = 2026110213
AUTHORIZATION = ('按这个方案的基础上添加live路线，先选题和离线验证，合格后在上述预算内跑完。'
                 '保留全部原始数据和失败记录，结束后给我分析报告，不自动追加。'
                 '记得我们现在有6并发，所以理论上应该是能更快完成？')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def task(name):
    directory = TASK_DIRS[name]
    metadata = tomllib.loads((directory / 'task.toml').read_text())
    env = metadata['environment']
    if env.get('cpus', 1) != 1 or env['memory'] != '2G' or metadata['agent']['timeout_sec'] != 900:
        raise ValueError('Task outside fixed resource/time envelope: ' + name)
    return dict(task=name, dir=str(directory), metadata=metadata,
                image=env['docker_image'], instruction=(directory / 'instruction.md').read_text())


def positions():
    result = [dict(id='source-1', task=SOURCE, arm='source', replicate=1)]
    for arm in ARMS:
        for name, rep in ((TARGETS[0], 1), (TARGETS[1], 1), (TARGETS[0], 2)):
            result.append(dict(id=f'{arm}-{name}-r{rep}', task=name, arm=arm, replicate=rep))
    for row in result:
        row['seed_label'] = int(digest([SEED, row['id']])[:8], 16)
    return result


def plan():
    return dict(schema='opus-transfer-live/1', run_id=RUN_ID, tasks={n:task(n) for n in TASK_DIRS},
        positions=positions(), limits=LIMITS, work_seconds=WORK_SECONDS, cleanup_seconds=CLEANUP_SECONDS,
        task_attempt_limit=13, original_authorized_task_ceiling=26, actor_seconds=900,
        actor_parallel=3, verifier_parallel=1, container_cap=6, memory_admission_mb=9216,
        api_cap_including_old_unknown=6, retained_unknown_ids=[UNKNOWN_ID], new_api_capacity=5,
        source_note_checkpoints=[1, 3, 'source_end'], note_piece_chars=PIECE_CAP,
        note_total_chars=NOTE_CAP, source_notes_append_only=True,
        static_automatic_uses_same_final_notes_as_live=True,
        human_expert_review=False, H='primary Codex agent reviews source public evidence only',
        source_scores=False, provider_seeds_sent=False,
        live_policy='Start source and two distinct targets together; queued repeat starts when a worker is free. '
                    'Record late starts and actual note exposure; never force source to wait to manufacture overlap.',
        scoring_policy='Lock each candidate, delivery and public adoption observations before native grade; '
                       'no score is read by researcher until H material and all public observations are locked.',
        comparison='Task-equal descriptive A/N, H/N, L/N, L/A. Source shared within family; '
                   'live-first schedule is temporally confounded and cannot prove causal wall-time benefit.',
        investment_gate='No success loss on either target; task-equal token saving >=20%, both target '
                        'directions agree, no both-failure saving; live additionally needs observed '
                        'pre-source-end delivery and subsequent target program. One family cannot '
                        'establish generalization or statistical equivalence.',
        failed_family='Legacy C compilation rejected: no sufficiently specific common failure/decision '
                      'established across one source and two targets. No replacement search during run.',
        new_model_calls_on_failure='No unknown replay, no extra source, no replacement receiver; '
                                   'retain all errors and unused positions. Repair only within original clock/caps.',
        stop_after_fixed_positions=True, authorization=AUTHORIZATION)

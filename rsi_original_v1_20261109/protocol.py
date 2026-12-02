"""The original RSIAgent pipeline on one Terminal-Bench 2 task: settings.

Both practice phases are run by the original's own loops (explore.phase1_wave.evolve_parallel_phase1 and
core.self_evolving_loop.run_self_evolving_loop) with the values of its ALE adapter (benchmarks/ale/learning.py,
config/ale/protocol.lock.json). Role settings start from the original's own role files; role_config() below applies
only what this deployment needs. Every difference from the original code is listed in CHANGES.zh-CN.md and pinned in
test_original.py.

An exam is the original's own evaluation (benchmarks/ale/worker.py evaluation, its baseline and Phase 3): the same loop
call with the settings of config/osworld/baseline.yaml, and no stop tool. The original's memory, our note and no memory
at all are to be examined by this one procedure (user, 2026-11-09).
"""
from pathlib import Path
import tomllib

from rsiagent_return_v3.bootstrap import FRAMEWORK, activate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
UPSTREAM_COMMIT = '4d7ef43770dda341fccd9a5743db92407687c615'

# ---- the original's own values ---------------------------------------------------------------------------------
PROJECT_BUDGET = 8                    # config/ale/protocol.lock.json phase1.project_budget (checked between waves)
MAX_PARALLEL = 4                      # phase1.parallelism
CHECKPOINT_PROJECTS = (0, 4, 8)       # benchmarks/ale/learning.py
TARGET_QUERY_CONDITIONED = True
PARK_VERIFIED_BRANCHES = True
LEARN_ON_PASS = True                  # phase2.stop_policy curriculum_review = both flags on
CURRICULUM_AFTER_PASS = True
ROLE_PROFILES = {                     # benchmarks/ale/protocol.py ROLES
    'target': 'roles/target.yaml',
    'actor': 'roles/actor.yaml',
    'verifier': 'roles/practice_verifier.yaml',
    'curriculum': 'roles/curriculum.yaml',
    'memory': 'roles/actor.yaml',
}
EXAM_PROFILE = 'osworld/baseline.yaml'   # the original's evaluation role: target.yaml without the Phase 2 routing flags

# ---- this deployment -------------------------------------------------------------------------------------------
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')      # the Actor's; one block runs at one of them
ALIASES = {role: 'rsi/' + role for role in ROLE_PROFILES}
# The original runs its Actor on one model and its Verifier and Curriculum on another (config/roles/*.yaml).
PROVIDER = {'target': 'luna', 'actor': 'luna', 'memory': 'luna', 'verifier': 'haiku', 'curriculum': 'haiku'}
HAIKU_EFFORT = 'high'                                    # user, 2026-11-09
# The Verifier's settings are the very file our own runs use, so both methods are checked by the same Verifier.
VERIFIER_PROFILE = ROOT / 'opus_transfer_hybrid_20261102' / 'verifier.yaml'
OUTPUT_CAP = 128000
EXAMS = 4
PRIVATE_PATHS = ('/home/user/.memory', '/home/user/work', '/root/.memory')
HEADLESS = ('\nThis execution environment is a headless Linux terminal container. There is no desktop or '
            'visual-model endpoint. Inspect image files programmatically when necessary. Public benchmark '
            'requirements remain unchanged.\n')
NO_USER = 'All public task inputs are available; no extra hints.'
# The sending layer's one corrective turn for an exam reply that ended incomplete without any tool call
# (opus_hard_screen_v7_20261104.protocol.RECOVERY_NOTE), without its mention of the stop tool.
EXAM_RECOVERY_NOTE = ('[Harness note] Your previous reply ended without calling a tool, so it was discarded. Reply now '
                      'with exactly one tool call: `program` to keep working, or `done` to hand the candidate to the '
                      'existing checks and independent verification (a check may honestly print FAIL for a requirement '
                      'that still fails).')

# Time limits. The original's are 10 hours for a target attempt and 24 hours for every other role
# (config/roles/*.yaml); a Terminal-Bench 2 task carries its own agent time limit, used here for every Actor.
# Turn limit (user, 2026-11-09: the original's 500 and 2,000 are too much for our API). One number for every Actor
# conversation: an exam, a target attempt, a practice project, a memory commit. Of 395 attempts with a recorded turn
# count (Luna low and medium, 21 tasks, 30-minute limit) the longest took 63 turns and the median 12; the quickest
# pace seen is 8-12 s a turn, so 30 minutes hold about 150-220 turns. The limit is there for a runaway loop.
ACTOR_TURNS = 150
CURRICULUM_SECONDS = 2700
MEMORY_SECONDS = 2700
PHASE2_CEILING_SECONDS = 3 * 3600     # provisional (design, 2026-11-09): no new target cycle or practice after it
# A target attempt of Phase 2 that reaches the task's time limit (or the turn limit) without a verdict is taken as
# handed in: the Verifier inspects the candidate as it stands and its verdict decides, as for a practice project at
# its limit. The original would stop Phase 2 there without learning (its own limits are emergency watchdogs).
INSPECT_AT_TIME_LIMIT = True
TIME_LIMIT_CONTEXT = ('The Actor\'s attempt reached its time or turn limit before it declared completion. '
                      'Investigate the candidate as it stands, independently.')

TASKS = {
    'llm-inference-batching-scheduler': dict(
        dir=BASE / 'nonsecurity-screen2/tasks/llm-inference-batching-scheduler',
        # what a practice container must not hold: the target's own request data (the scripts stay)
        target_inputs=('/app/task_file/input_data/requests_bucket_1.jsonl',
                       '/app/task_file/input_data/requests_bucket_2.jsonl')),
}


def task(name):
    """The public side of a task: instruction, image and its own agent time limit. Tests and solution are not read."""
    entry = TASKS[name]
    folder = Path(entry['dir'])
    meta = tomllib.loads((folder / 'task.toml').read_text())
    return dict(task=name, dir=str(folder), metadata=meta, image=meta['environment']['docker_image'],
                instruction=(folder / 'instruction.md').read_text(), agent_seconds=int(meta['agent']['timeout_sec']),
                target_inputs=tuple(entry['target_inputs']))


def role_config(role, *, seconds, memory_dir=''):
    """The original's role file with this deployment's necessary settings; nothing else is touched.

    seconds: the task's own agent time limit.
    """
    if role not in ROLE_PROFILES:
        raise ValueError('Not a role of the original pipeline: ' + str(role))
    activate()
    from config.settings import load
    return deploy(load(str(FRAMEWORK / 'config' / ROLE_PROFILES[role])), role, seconds, memory_dir)


def exam_config(seconds, memory_dir=''):
    """An exam's Actor settings: the original's evaluation role file, deployed exactly as the target role is."""
    activate()
    from config.settings import load
    return deploy(load(str(FRAMEWORK / 'config' / EXAM_PROFILE)), 'target', seconds, memory_dir)


def deploy(cfg, role, seconds, memory_dir=''):
    from config.settings import load
    # models: aliases the transport routes by; no OpenRouter provider routing
    cfg.model = ALIASES[role]
    cfg.provider_order = ()
    cfg.provider_require_parameters = False
    cfg.max_tokens = OUTPUT_CAP
    if cfg.verifier_model:
        cfg.verifier_model = ALIASES['verifier']
    if cfg.agentic_verifier_config:
        cfg.agentic_verifier_config = str(VERIFIER_PROFILE)
    # one Actor model: the original resumes a stalled attempt once in a fresh conversation on its Verifier's model;
    # the provider chain here cannot restart a conversation in place, so a stalled attempt ends
    cfg.escalation_model = ''
    cfg.escalation_agentic_verifier_config = ''
    cfg.max_resumes = 0
    # no visual endpoint; reasoning stays with the provider (the transport returns none to put in the history)
    cfg.vision_model = ''
    cfg.vision_model_2 = ''
    cfg.reasoning_in_history = False
    # context: the framework's folding is off; the sending layer summarises at the proxy's input bound
    cfg.history_keep_pairs = 0
    # Docker instead of a QEMU desktop: the Verifier inspects a read-only snapshot
    cfg.verifier_execution_mode = 'effect_isolated'
    cfg.verifier_private_paths = PRIVATE_PATHS
    cfg.env_memory_dir = memory_dir
    cfg.system_extra += HEADLESS
    # time and turn limits of this machine; the Curriculum's and the Verifier's turn limits are the original's
    if role in ('target', 'actor'):
        cfg.wall_clock_secs, cfg.max_iters = seconds, ACTOR_TURNS
    elif role == 'curriculum':
        cfg.wall_clock_secs = CURRICULUM_SECONDS
    elif role == 'memory':
        cfg.wall_clock_secs, cfg.max_iters = MEMORY_SECONDS, ACTOR_TURNS
    else:
        cfg.wall_clock_secs = load(str(VERIFIER_PROFILE)).wall_clock_secs
    return cfg


def effort_check(effort):
    if effort not in EFFORTS:
        raise ValueError('The Actor effort must be one of ' + ', '.join(EFFORTS))
    return effort

"""One question: does a 60-minute allowance improve success over 15 minutes?"""
from pathlib import Path
from model_providers_v2.profile import load_profile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
PROFILE_PATH = ROOT/'model_providers_v1/providers/gpt-6-luna-cpa-budget-v18.toml'
PROFILE = load_profile(PROFILE_PATH)
CORE = 'shared_nrp_v1_35'
RUNNER = 'rsi_share_v19'
RUN_ID = 'opus-budget2'
CALIBRATION_ID = 'opus-budgetcal1'
ARMS = ('sync', 'on_finish', 'live', 'empty')
CAPS = (900, 3600)
REPLICATES = 2
WORKERS = 3
WORK_SECONDS = 10 * 3600
ADMISSION_SECONDS = 9 * 3600
CLEANUP_SECONDS = 2700
LIMITS = dict(budget_usd=8.0, max_requests=6000, max_tokens=200_000_000,
              max_seconds=WORK_SECONDS+CLEANUP_SECONDS)
CALIBRATION_LIMITS = dict(budget_usd=1.5, max_requests=12, max_tokens=10_000_000, max_seconds=1200)
AUTHORIZATION = ('用户：我觉得你可以开始做这样一轮尝试，用CPA，然后因为我现在要睡觉了，'
 '我觉得你可以做一个大概十个小时的实验。你考虑一下，看看该怎么样去做。\n'
 '用户补充：上一轮 Opus 的实验七轮中选最难的三轮，比较十五分钟和一个小时的成功率；'
 'token 和时间不作主要优劣指标，用结果确定合理预算。')


def role_config(cap, memory_dir=''):
    from rsi_share_v17.protocol import role_config as inherited
    cfg = inherited('target', memory_dir=memory_dir)
    cfg.history_keep_pairs = 0
    cfg.wall_clock_secs = cap
    cfg.max_iters = None
    # This is task completion, not a transition into a new memory-training phase.
    # Both budget arms receive identical repair/verification semantics.
    cfg.verifier_evolve_route = False
    cfg.verifier_failure_starts_evolution = False
    cfg.system_extra = cfg.system_extra.replace(
        'Model turn counts and cumulative cost/time do not terminate your work.',
        'Work until completion; the harness enforces a finite safety budget.')
    cfg.system_extra += ('\nDo not assume Python is installed. This task image starts with a shell and curl. '
                         'Use the live-service probes when verifying runtime properties.\n')
    return cfg

"""Import the pinned upstream working tree, never the old Terminus2 agent."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
FRAMEWORK = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/rsiagent-return-v3/framework')


def activate():
    if not (FRAMEWORK/'core/execution_limits.py').is_file():
        raise RuntimeError('Prepare and verify the official framework before importing it')
    if 'core' in sys.modules:
        origin = Path(sys.modules['core'].__file__).resolve()
        if not origin.is_relative_to(FRAMEWORK):
            raise RuntimeError('An unrelated core module is already imported')
    if str(FRAMEWORK) not in sys.path:
        sys.path.insert(0, str(FRAMEWORK))
    return FRAMEWORK


def role_config(role, *, memory_dir=''):
    activate()
    from config.settings import load
    profile = 'target' if role in {'target', 'source'} else ('actor' if role in {'learning', 'memory'} else role)
    cfg = load(str(FRAMEWORK/f'config/roles/{profile}.yaml'))
    # Aliases label accounting contexts only. Every alias maps to the same frozen
    # MiniMax deployment in our broker backend, without model fallback.
    cfg.model = 'minimax/' + role
    cfg.reasoning_effort = 'high'
    cfg.max_tokens = 16384
    cfg.provider_order = ()
    cfg.provider_require_parameters = False
    cfg.primary_temperature = 1.0
    cfg.temperature = 1.0
    cfg.top_p = 1.0
    cfg.agent_decided_stop = True
    cfg.max_iters = None
    cfg.wall_clock_secs = None
    cfg.max_consec_dry = None
    cfg.max_consec_degen = None
    cfg.max_consec_done = None
    cfg.max_consec_repeat = None
    cfg.max_resumes = 0
    cfg.escalation_model = ''
    cfg.escalation_agentic_verifier_config = ''
    cfg.vision_model = ''
    cfg.vision_model_2 = ''
    cfg.reasoning_in_history = False
    cfg.verifier_model = 'minimax/verifier'
    cfg.agentic_verifier_config = str(HERE/'profiles/verifier.yaml')
    cfg.verifier_hide_actor_memory = True
    cfg.verifier_private_paths = ('/home/user/.memory', '/home/user/work', '/root/.memory')
    cfg.verifier_persist_scratch = True
    cfg.verifier_execution_mode = 'effect_isolated'
    cfg.verifier_unverified_evidence = True
    cfg.verifier_evolve_route = True
    cfg.verifier_local_verdict_only = True
    cfg.verifier_failure_starts_evolution = True
    cfg.env_memory_dir = memory_dir
    # Identical long-context policy in both target arms. It is a request/context
    # capacity mechanism, never a cumulative token or attempt termination rule.
    cfg.history_keep_pairs = 40
    cfg.keep_chars = 180000
    cfg.ctx_high_water = 360000
    cfg.ctx_low_water = 180000
    cfg.worklog_max_chars = 100000
    cfg.trace_context_max_chars = 100000
    cfg.system_extra += ('\nThis execution environment is a headless Linux terminal container. '
                         'There is no desktop or visual-model endpoint. Inspect image files '
                         'programmatically when necessary. Public benchmark requirements '
                         'remain unchanged. Model turn counts and cumulative cost/time do '
                         'not terminate your work.\n')
    if role not in {'target', 'source'}:
        cfg.practice_mode = True
        cfg.independent_verify = False
    return cfg

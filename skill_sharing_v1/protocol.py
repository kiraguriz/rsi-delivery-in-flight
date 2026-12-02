from __future__ import annotations
import hashlib
import json
from .common import ROOT, IMAGE, MODEL_ID, SCOPE

INPUT_CAP = 15360
OUTPUT_CAP = 8192
CALLS_PER_POSITION = 32
WORKERS = 4
CONTEXT_BUDGET = WORKERS * (INPUT_CAP + OUTPUT_CAP)
REQUEST_CAP = 26 * CALLS_PER_POSITION + 4 + 3
TOKEN_CAP = REQUEST_CAP * (INPUT_CAP + OUTPUT_CAP)
WORK_SECONDS = 36000
CLEANUP_SECONDS = 3600
POSITION_SECONDS = 3600
MASTER_SEED = 20261024

def seed(task_id):
    return int.from_bytes(hashlib.sha256(f'{MASTER_SEED}:{task_id}'.encode()).digest()[:4], 'big') & 0x7fffffff

def make_protocol():
    draft = json.loads((ROOT/'skill_sharing_plan_20261024/PROTOCOL_DRAFT.json').read_text())
    positions = []
    for task in ('source_A', 'source_B'):
        positions.append({'id': task, 'task_id': task, 'split': 'source', 'arm': 'source', 'seed': seed(task)})
    for split, field in [('development', 'development_arm_order'), ('holdout', 'holdout_arm_order')]:
        for task, arms in draft['execution_order_draft'][field].items():
            for arm in arms:
                positions.append({'id': task+'__'+arm, 'task_id': task, 'split': split, 'arm': arm, 'seed': seed(task)})
    return {
        'schema': 1, 'scope': SCOPE, 'model': {'alias': 'minimax', 'id': MODEL_ID, 'reasoning_effort': 'high'},
        'positions': positions, 'image': IMAGE, 'workers': WORKERS,
        'actor_calls_max': CALLS_PER_POSITION, 'input_cap': INPUT_CAP, 'output_cap': OUTPUT_CAP,
        'context_budget': CONTEXT_BUDGET, 'output_tokens_per_minute': 200000,
        'model_calls_max': REQUEST_CAP, 'tokens_reserved_max': TOKEN_CAP,
        'role_call_caps': {'evaluation': 832, 'reflection': 4, 'technical': 3, 'actor': 0, 'verification': 0},
        'work_seconds': WORK_SECONDS, 'cleanup_seconds': CLEANUP_SECONDS, 'position_seconds': POSITION_SECONDS,
        'position_seconds_scope': 'Actor/model-work deadline; uniform public measurement and isolated grading are additional local time within the overall campaign budget plus bounded in-progress cleanup.',
        'payload_tokens_per_source_max': 512, 'payload_tokens_total_max': 1024,
        'source_grade_feedback': False, 'unknown_requests_replayed': False,
        'native_score_read_after_public_lock': True, 'automatic_429_retries': 0,
        'development_gate': {
            'require_valid_skills': 2, 'require_skill_dev_successes': 2,
            'require_both_no_memory_dev_success': True,
            'require_payload_file_use_on_both_dev': True,
            'require_positive_receiver_token_savings': True,
            'planned_reuse_count': 6,
            'rule': 'Both dev tasks must succeed in none and skills; each delivered skill module must remain byte-identical and have an observed function call in a uniform public-sample profiling execution. Skill target tokens < none target tokens. Six times mean per-task savings must cover two source positions plus skill extractions. Otherwise stop before holdout and retain all results.',
            'interpretation': 'Prespecified engineering feasibility screen, not statistical equivalence or confirmation.'
        },
        'whole_study_carryover_charge_tokens': 11344,
        'carryover_counted_in_this_run': False,
    }

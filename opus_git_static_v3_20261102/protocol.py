from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-git-static3'
OUTPUT=BASE/RUN_ID
SOURCE=BASE/'opus-transfer-live1'
TASK='configure-git-webserver'
TASK_DIR=BASE/'continuous-memory-v1/tasks'/TASK
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
LIMITS=dict(budget_usd=3.,max_requests=400,max_tokens=8_000_000)
WORK_SECONDS=10800
CLEANUP_SECONDS=1800
SEED=2026110209
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
PROBE_ACCEPTANCE=ROOT/'opus_git_probe_validation_20261102/INDEPENDENT_ACCEPTANCE.json'
PRIOR_INTERRUPTED_RUN=BASE/'opus-git-static2'
PRIOR_INTERRUPTED_TOKENS=396446

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def positions():
    # Sequential pairs, two concurrent Actors in each; startup order is fixed.
    return [dict(id=f'p{i}-{a}',pair=i,arm=a,task=TASK,
                 seed_label=int(hashlib.sha256(f'{SEED}/{i}/{a}'.encode()).hexdigest()[:8],16))
            for i,order in enumerate((('N','M'),('M','N'),('N','M')),1) for a in order]

def task():
    import tomllib
    meta=tomllib.loads((TASK_DIR/'task.toml').read_text())
    if meta['agent']['timeout_sec']!=900 or meta['environment']['memory']!='2G':
        raise ValueError('Original task envelope drift')
    return dict(task=TASK,dir=str(TASK_DIR),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(TASK_DIR/'instruction.md').read_text(),actor_seconds=900)

def plan():
    return dict(schema='opus-git-static/3',run_id=RUN_ID,positions=positions(),
        source_task='git-multibranch',receiver_task=TASK,source_run='opus-transfer-live1',
        source_policy='Unedited complete prior automatic note, no new source or writer',
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        maximum_actor_positions=6,technical_haiku_generations_max=4,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        actor_parallel=2,verifier_parallel=1,api_cap=6,container_cap=6,
        planned_container_peak=3,planned_container_memory_mb=6144,
        no_live=True,no_automatic_additions=True,no_scientific_replay=True,
        provider_seed_sent=False,scientific_unit='Three paired attempts on one fixed receiving task, one historical source',
        gate=dict(all_six_original_scores_complete=True,N_success=3,M_success=3,
                  pairs_with_lower_total_receiver_tokens=3,full_cost_token_saving_min=.10,
                  includes_historical_source_once=True,includes_all_new_technical_tokens=True),
        limitations=['Selected using prior favorable exploratory signal; prospective new observations only',
                     'No generalization, independent-task replication, causal adoption, or live claim',
                     'Haiku and corrected service probe differ from old run; do not pool old scores',
                     'Zero-model fixture acceptance establishes execution wiring, not verifier judgment quality'],
        predecessor_run='opus-git-static2',predecessor_is_terminal=True,
        predecessor_positions_replayed=False,fresh_run_and_clock=True,
        probe_acceptance=dict(path=str(PROBE_ACCEPTANCE),sha256=sha(PROBE_ACCEPTANCE),
            must_have_passed=True,model_http=0,native_scores=0),
        historical_failure_cost=dict(tokens=PRIOR_INTERRUPTED_TOKENS,http=41,estimated_usd=.03125604,
            evidence=str(ROOT/'opus_git_static_final_20261102/INDEPENDENT_AUDIT.json'),
            primary_gate_unchanged=True,additional_sensitivity_charges_all_to_M=True,
            never_pooled_as_new_scientific_results=True),
        authorization='Preparation only; launch requires user approval bound to this plan and frozen files')

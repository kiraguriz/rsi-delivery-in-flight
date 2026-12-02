from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-git-static6'
OUTPUT=BASE/RUN_ID
# Host checks that fail here leave the run identity unused (no VM, guest or model yet).
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
SOURCE=BASE/'opus-transfer-live1'
TASK='configure-git-webserver'
TASK_DIR=BASE/'continuous-memory-v1/tasks'/TASK
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
# Caps cover actual use plus worst-case reservations of up to four requests in flight
# (Haiku reserves $1.32/1.128M tokens and Luna $0.306/1.178M tokens per request).
LIMITS=dict(budget_usd=8.,max_requests=600,max_tokens=14_000_000)
WORK_SECONDS=10800
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110306
WORKERS=4
STAGGER_SECONDS=40
VM_CPUS=6
VM_GIB=6
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
# Both historical unknowns keep their full risk; their slots were released by the user.
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
PROBE_ACCEPTANCE=ROOT/'opus_git_probe_validation_20261102/INDEPENDENT_ACCEPTANCE.json'
RESOURCE_ACCEPTANCE=HERE/'CAPACITY_REVIEW.json'  # reviewed; raw audit kept in CAPACITY_READINESS.json
PRIOR_INTERRUPTED_TOKENS=460349
WRITER_TOKENS=32341

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def positions():
    # Frozen start order; at most WORKERS run at once and the next starts when one ends.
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
    return dict(schema='opus-git-static/6',run_id=RUN_ID,positions=positions(),
        source_task='git-multibranch',receiver_task=TASK,source_run='opus-transfer-live1',
        source_policy='Unedited complete prior automatic note, no new source or writer',
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        maximum_actor_positions=6,technical_haiku_generations_max=4,technical_image=IMAGE,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,
        verifier_per_position=True,
        execution='Frozen start order, at most four positions at once; each position is locked and '
                  'scored after its own requests settle; no score changes later materials or order',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB,system_reserve_mib=2048),
        container_memory_limit_mib=2048,
        admission_reservation_mib=dict(actor=896,verifier=64),
        measured_peaks_mib=dict(actor=558,verifier=13,preflight=335),
        host_admission=dict(baseline_seconds=120,max_wait_seconds=HOST_ADMISSION_MAX_WAIT,
            swap_max_mibps=8,before_run_identity=True),
        vm_warm_baseline_seconds=60,vm_warm_baseline_maximum_wait_seconds=180,
        pressure_rules='Unchanged: swap >32 MiB/s three samples, critical, guest <1 GiB, PSI>10, OOM, invalid evidence',
        no_live=True,no_automatic_additions=True,no_scientific_replay=True,
        public_lock='Each original candidate locked before its own native score',
        provider_seed_sent=False,
        scientific_unit='Three paired attempts on one fixed receiving task, one historical source',
        primary_question='With equal native success, does the unedited peer note make the receiver cheaper?',
        gate=dict(all_six_original_scores_complete=True,N_success=3,M_success=3,
                  pairs_with_lower_total_receiver_tokens=3,receiver_saving_min=0.1,
                  includes_writer_tokens=WRITER_TOKENS,includes_historical_source=False),
        secondary=dict(full_cost_including_source_once=True,full_cost_saving_min_reported=0.1,
                       prior_interruption_sensitivity=True,break_even_receivers=True,
                       actor_only_tokens=True),
        limitations=['Selected using prior favorable exploratory signal; prospective new observations only',
                     'No generalization, independent-task replication, causal adoption, or live claim',
                     'Haiku and corrected service probe differ from old run; do not pool old scores',
                     'Source cost was measured with the old Luna verifier; full-cost result is secondary',
                     'Zero-model fixture acceptance establishes execution wiring, not verifier judgment quality'],
        predecessors=['opus-git-static2','opus-git-static3'],predecessor_package_not_launched='opus-git-static5',
        predecessor_positions_replayed=False,fresh_run_and_clock=True,
        probe_acceptance=dict(path=str(PROBE_ACCEPTANCE),sha256=sha(PROBE_ACCEPTANCE),
            must_have_passed=True,model_http=0,native_scores=0),
        historical_failure_cost=dict(tokens=PRIOR_INTERRUPTED_TOKENS,http=56,estimated_usd=.03779594,
            evidence=[str(ROOT/'opus_git_static_final_20261102/INDEPENDENT_AUDIT.json'),
                      str(ROOT/'opus_git_static3_final_20261103/INDEPENDENT_AUDIT.json')],
            sensitivity_only=True,never_pooled_as_new_scientific_results=True),
        historical_unknowns=dict(ids=HISTORICAL_UNKNOWN_IDS,state='unknown_released',
            risk_retained=True,slots_released_by_user=True),
        resource_acceptance=dict(path=str(RESOURCE_ACCEPTANCE),must_have_passed=True,zero_model_only=True),
        authorization='User 2026-11-03: change first, then run; higher concurrency; remaining choices by assessment')

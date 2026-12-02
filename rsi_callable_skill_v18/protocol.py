"""Fixed twelve-position sample and campaign/position admission bounds."""
import hashlib
from pathlib import Path
import tomllib
from rsiagent_return_v3.protocol import BASE, TB_COMMIT
from rsiagent_return_v3.records import sha

TASK_QUEUE = ('configure-git-webserver', 'nginx-request-logging', 'git-multibranch')
TASK_PAIRS = (TASK_QUEUE,)  # Compatibility alias: the sole public task family.
TASK_ROOTS = {name: BASE / ('skill-stream12-preparation/tasks' if name == 'nginx-request-logging'
    else 'continuous-memory-v1/tasks') / name for name in TASK_QUEUE}
SOURCE, TARGET = TASK_QUEUE[0], TASK_QUEUE[2]
TASKS = TASK_ROOTS

def public_task(name):
    if name not in TASK_ROOTS: raise ValueError('Task outside three-task prospective registry')
    root = TASK_ROOTS[name]
    if name=='nginx-request-logging' and sha(root/'task.toml')!='f41393eea6490092669c0a6abcb3087b751e933d1182fb04471fc56495aeb377':
        raise RuntimeError('Pinned original B task metadata changed')
    meta = tomllib.loads((root/'task.toml').read_text())
    env=meta['environment']
    if (env['memory'] != '2G' or env.get('cpus',1) != 1
            or meta['agent']['timeout_sec'] != 900 or meta['verifier']['timeout_sec'] != 900):
        raise RuntimeError('Original task envelope changed: '+name)
    return dict(task=name, dir=str(root), instruction=(root/'instruction.md').read_text(),
        image=env['docker_image'], metadata=meta,
        public_files={str(root/n):sha(root/n) for n in
            ('instruction.md','task.toml','environment/Dockerfile')})

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUN_ID = 'codex-skill36'
OUTPUT = BASE / RUN_ID
BUDGET_PATH = BASE/'skill-stream12-20261030-budget/STATE.json'
ARMS = ('none', 'skills_live')
# One non-PII identifier for the entire skill route, across runs, arms and roles.
# Never rotate it after an enforcement warning or failure. The count and compact
# APIs do not accept this field; only generation bodies carry it.
SAFETY_LABEL = 'Research/10_rsiagent_self_improvement/skill-route'
SAFETY_IDENTIFIER = hashlib.sha256(SAFETY_LABEL.encode()).hexdigest()[:32]


def safety_identifier():
    expected=hashlib.sha256(b'Research/10_rsiagent_self_improvement/skill-route').hexdigest()[:32]
    if SAFETY_IDENTIFIER!=expected:
        raise RuntimeError('Fixed skill safety identifier changed; rotation is forbidden')
    return SAFETY_IDENTIFIER

def groups():
    rows=[]
    for rep, order in ((1,ARMS),(2,ARMS[::-1])):
        # This host seed distinguishes fresh contexts; Responses receives no seed.
        seed=int.from_bytes(hashlib.sha256(f'rsi-stream12:{rep}'.encode()).digest()[:4],'big') & 0x7fffffff
        for arm in order:
            gid=f'g{rep:02d}-{arm}'
            rows.append(dict(id=gid,pair=rep,repetition=rep,arm=arm,seed=seed,tasks=list(TASK_QUEUE),
                positions=[dict(id=f'{gid}-{i}',group=gid,pair=rep,repetition=rep,arm=arm,seed=seed,task=task)
                    for i,task in enumerate(TASK_QUEUE,1)]))
    return rows


def remaining_groups():return groups()[1:]

def queue_notice():
    return 'Public task queue and goals (identical for both conditions):\n'+ '\n\n'.join(
        f'{i}. {name}\n{public_task(name)["instruction"]}' for i,name in enumerate(TASK_QUEUE,1))

def manifest():
    from .model import profile, effort
    provider=profile()
    from model_providers_v2 import load_profile
    original_provider=load_profile(provider.path)
    return dict(schema='rsi-callable-skill-protocol/5', run_id=RUN_ID, output=str(OUTPUT), budget_path=str(BUDGET_PATH),
        continuation_run=True, original_run_id='codex-skill35', new_positions=9, new_groups=3, admission_margin_seconds=120,
        cohort='luna-stream12', planned_blocks=2, planned_groups=4, planned_positions=12,
        replicates_per_task_condition=2, second_block_gate=None, automatic_second_round=False,
        primary_comparison='skills_live_vs_none', secondary_comparison=None,
        groups=groups(), positions=[p for g in groups() for p in g['positions']],
        budget_mode='bounded', budget=dict(requests=800,input_tokens=30000000,output_tokens=30000000,wall_seconds=16200),
        campaign_limits=dict(generation_compact_attempts=800, physical_http_attempts=2000,
            tokens_actual_plus_unknown_reservations=30000000, model_usd_including_inflight_reservations=None,
            work_seconds=16200, preflight_seconds=1200, closeout_seconds=1800, group_seconds=3000,
            group_model_seconds=900),
        per_task_replies=None, per_task_wall_seconds=900, no_cumulative_limits=False,
        model=provider.model, reasoning_effort=effort(provider),
        provider_config=provider.path, provider_profile=original_provider.summary(),
        effective_provider_profile=provider.summary(), callable_runtimes=['python','bash'],
        bash_abi='JSON payload stdin; exactly one JSON result stdout; host schema and guest source hashes',
        pricing_overlay=__import__(__package__+'.pricing',fromlist=['metadata']).metadata(provider),
        api=provider.dialect, provider_transport='model_providers_v2',
        action_protocol='responses_native_functions_strict_required_single', compaction=provider.compaction_mode, compact_threshold=provider.compaction_threshold,
        history_keep_pairs=0, encrypted_reasoning_carried=True,
        background=True, stream=True, old_model_results_comparable=False,
        input_cap=provider.input_hard_cap, output_cap=provider.output_cap, request_seconds=provider.request_deadline_seconds,
        context_pool=provider.token_pool, request_lanes=provider.concurrency, container_limit=4,
        memory_mb_per_container=2048, cpu_per_container=1, actor_workers=2,
        sharing='asynchronous_public_artifact_after_local_checks', initial_library='empty_per_arm_repetition_flow',
        evaluator='original_TB2_sealed_after_public_lock', tb2_commit=TB_COMMIT,
        tasks={t: public_task(t) for t in TASK_ROOTS},
        framework_commit='4d7ef43770dda341fccd9a5743db92407687c615',
        framework_roles='official_actor_independent_verifier_context_management',
        serial_phase2_curriculum=False, old_static_memory_reused=False,
        task_queue=list(TASK_QUEUE), queue_goals_visible_to_both_arms=True, wire_seed_sent=False,
        scheduling='A and B concurrently; C on first free Actor/resources, independent of native grading',
        primary_mechanism='both C recipients execute a different-task published skill on own inputs and use its result',
        claim_scope='interrupted first flow v17 plus remaining nine v18; billing unknown retained, no complete scientific benefit comparison')

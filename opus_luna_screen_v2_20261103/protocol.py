from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-luna-screen2'
OUTPUT=BASE/RUN_ID
# Host checks that fail here leave the run identity unused (no VM, guest or model yet).
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
# Zero-model image inventory before launch (inventory.py); never consumes the run identity.
INVENTORY_ROOT=BASE/(RUN_ID+'-inventory')
# Full local task folders. Only task.toml and instruction.md are read here; tests run inside the native grader.
TASK_DIRS={
    'git-multibranch':BASE/'continuous-memory-v1/tasks/git-multibranch',
    'nginx-request-logging':BASE/'continuous-memory-v2-1-2/tasks/nginx-request-logging',
    'log-summary-date-ranges':BASE/'continuous-memory-v2-1-2/tasks/log-summary-date-ranges',
    'multi-source-data-merger':BASE/'continuous-memory-v2-1-2/tasks/multi-source-data-merger',
    'tune-mjcf':BASE/'tb2-screen15-preparation/tasks/tune-mjcf',
    'sqlite-db-truncate':BASE/'continuous-memory-v1/tasks/sqlite-db-truncate',
    'kv-store-grpc':BASE/'continuous-memory-v1/tasks/kv-store-grpc',
    'pypi-server':BASE/'continuous-memory-v1/tasks/pypi-server',
    'query-optimize':BASE/'continuous-memory-v1/tasks/query-optimize',
    'regex-log':BASE/'real-pilot01/tasks/regex-log',
    'sqlite-with-gcov':BASE/'continuous-memory-v1/tasks/sqlite-with-gcov',
}
# The current Luna/Haiku setup has seen these two below full success: every git-multibranch source used the
# whole 900 s (opus-git-live2, opus-git-stagger1; unscored), and nginx-request-logging was 3/4 (opus-transfer-live1).
SIGNAL_TASKS=('git-multibranch','nginx-request-logging')
# The other four are drawn from the remaining eligible tasks with a fixed seed; the rest are reserves in this order.
DRAW_SEED=20261103
DRAW_POOL=('kv-store-grpc','log-summary-date-ranges','multi-source-data-merger','pypi-server','query-optimize',
           'regex-log','sqlite-db-truncate','sqlite-with-gcov','tune-mjcf')
DRAWN=('log-summary-date-ranges','multi-source-data-merger','tune-mjcf','sqlite-db-truncate')
TASKS=SIGNAL_TASKS+DRAWN
RESERVES=('kv-store-grpc','pypi-server','query-optimize','regex-log','sqlite-with-gcov')
REPEATS=4
# The technical gate uses configure-git-webserver's pinned image (already local; opus-git-static7).
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
# Twenty-four positions at up to ~3M tokens each (harder tasks may use the full 900 s), plus worst-case
# reservations of four positions in flight (Haiku $1.08 at the 32,000 cap, Luna $0.306 per request).
LIMITS=dict(budget_usd=20.,max_requests=3600,max_tokens=80_000_000)
WORK_SECONDS=10800
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110308
WORKERS=4
STAGGER_SECONDS=40
VM_CPUS=6
VM_GIB=6
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
# Both historical unknowns keep their full risk; their slots were released by the user.
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
RESOURCE_ACCEPTANCE=ROOT/'opus_git_static_v6_20261103/CAPACITY_REVIEW.json'
# Same four-position runtime and cap client: static7 (Git receiver) and stagger1 (git-multibranch ran here).
PRECEDENTS=(BASE/'opus-git-static7/TERMINAL.json',BASE/'opus-git-stagger1/TERMINAL.json')

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def positions():
    # Frozen start order, task by task in rounds, so each task's four runs spread over the run.
    # At most WORKERS run at once; the next starts when one ends, at least STAGGER_SECONDS after the last start.
    return [dict(id=f'{t}-{r}',task=t,repeat=r,arm='N',
                 seed_label=int(hashlib.sha256(f'{SEED}/{t}/{r}'.encode()).hexdigest()[:8],16))
            for r in range(1,REPEATS+1) for t in TASKS]

def task(name):
    import tomllib
    folder=TASK_DIRS[name]
    meta=tomllib.loads((folder/'task.toml').read_text())
    if (meta['agent']['timeout_sec']!=900 or meta['environment']['memory']!='2G'
            or meta['environment'].get('cpus')!=1):
        raise ValueError('Original task envelope drift: '+name)
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=900)

def classify(scored,successes,interrupted):
    """One task's screening class from its four positions (fixed before the run)."""
    if scored+interrupted<REPEATS:
        return 'incomplete'
    if interrupted>=2:
        return 'unreliable'
    if successes==0:
        return 'too_hard'
    if successes==scored:
        return 'too_easy'
    return 'room'

def plan():
    return dict(schema='opus-luna-screen/1',run_id=RUN_ID,positions=positions(),
        question='Which tasks does the current setup (Luna Actor, Haiku Verifier, no notes) solve only some of the time, '
                 'so that shared notes have room to help?',
        tasks={t:dict(dir=str(TASK_DIRS[t]),image=task(t)['image']) for t in TASKS},
        selection=dict(
            eligible='Local Terminal-Bench 2 task folder with tests; not in the shared exclusion list; medium or hard; '
                     '900 s timeout, 2G memory, one CPU; expert estimate <= 480 min; no Luna result at the floor or '
                     'ceiling in the current setup; hf-model-inference left out (model loading, memory unknown at '
                     'four positions in 6 GiB); adaptive-rejection-sampler left out (no local tests)',
            signal_tasks=list(SIGNAL_TASKS),
            draw=dict(seed=DRAW_SEED,pool=list(DRAW_POOL),drawn=list(DRAWN),
                      code='random.Random(seed).sample(sorted(pool), 4)'),
            reserves=list(RESERVES),
            reserve_rule='A task whose pinned image is missing in the zero-model inventory is replaced by the next '
                         'reserve whose image is present (no image is pulled); the plan and freeze are then rewritten'),
        repeats=REPEATS,arm='No notes',
        layout=dict(positions=len(TASKS)*REPEATS,order='Frozen; task by task in rounds',
            concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,verifier_per_position=True),
        verifier_cap=dict(output_cap=VERIFIER_OUTPUT_CAP,resamples=CAP_RESAMPLES,same_as='opus-git-stagger1, opus-git-static7'),
        rule=dict(
            room='Some but not all of its scored positions succeed (1-3 of 4, or 1-2 of 3 when one ended unscored)',
            too_easy='Every scored position succeeds',
            too_hard='No scored position succeeds',
            unreliable='Two or more of its four positions end unscored',
            incomplete='The run stopped before all four of its positions ended; reported, not classed',
            interrupted='A position cut off by the verifier cap ends unscored with known tokens and counts here, '
                        'never as a task failure'),
        descriptive=['tokens (Actor, Verifier), Actor wall time, verifier rounds and HTTP per position and task',
                     'how failures end (Actor declared done, time limit, cap truncation), from public records only'],
        next_step='Tasks classed room feed a separate notes-vs-no-notes design (new approval). With fewer than two, '
                  'screen the reserves (new approval). The public records of this run may serve as same-task notes later.',
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),container_memory_limit_mib=2048,
        resource_acceptance=dict(path=str(RESOURCE_ACCEPTANCE),note='Same 6 GiB / four-position runtime as opus-git-static6/7'),
        precedents=[str(x) for x in PRECEDENTS],
        historical_unknowns=dict(ids=HISTORICAL_UNKNOWN_IDS,state='unknown_released',risk_retained=True),
        limitations=['Four runs per task only separate clear cases; a 4/4 task can still fail sometimes',
                     'Tasks with a 900 s timeout only; Luna results from other setups are not pooled'],
        predecessor=dict(run_id='opus-luna-screen1',package='opus_luna_screen_v1_20261103',
            stopped='Technical gate: the real Haiku check needed a fifth generation (it tried python3, absent in the image) '
                    'and hit the approved four-generation cap; zero positions started, every request known',
            change='Run identity only; tasks, positions, rules and limits unchanged; the inventory of 23:05 still holds'),
        no_notes=True,no_automatic_additions=True,no_scientific_replay=True,provider_seed_sent=False,
        authorization='User 2026-11-03: prepare the no-note screen ("准备筛选") and launch it ("批准开跑"); '
                      'retried under a new identity after a technical-gate stop, by the minimal-fix-then-retry rule')

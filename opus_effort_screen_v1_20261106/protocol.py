"""Luna at low and medium effort on the tasks that Luna at high nearly always passes: four no-note tries per task and effort.

The question is the screen's only one: is there a task whose native pass rate lands in 25-75% at a lower effort? The rule is
in LOCK.json, committed before the first model request. Everything else follows opus-corewars-confirm1's setup (stop refused
before half the task's limit, Haiku at high as checker, native score decides).

New run output goes to OUT_ROOT, never under terminal-bench-v1: that tree is read-only for this run (only its lock file is
flocked, the VM's Docker context lives there, and task folders are read).
"""
from pathlib import Path
import hashlib
import json
import os
import re
import tomllib

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
OUT_ROOT=Path('/Volumes/Apple/ResearchRuntime/effort-screen-v1')
ATTEMPT=int(os.environ.get('EFFORT_ATTEMPT','1'))
RUN_ID=f'opus-effort-screen{ATTEMPT}'
OUTPUT=OUT_ROOT/RUN_ID
ADMISSION_ROOT=OUT_ROOT/(RUN_ID+'-admission')
EFFORTS=('low','medium')
REPEATS=4
# Task -> its local folder. Only task.toml and instruction.md are read here; the native grader takes the tests from these folders.
# Named by the user: the six of opus-luna-screen2, the scheduler, sparql and qemu-alpine-ssh.
NAMED={
    'git-multibranch':'continuous-memory-v1/tasks/git-multibranch',
    'nginx-request-logging':'continuous-memory-v2-1-2/tasks/nginx-request-logging',
    'log-summary-date-ranges':'continuous-memory-v2-1-2/tasks/log-summary-date-ranges',
    'multi-source-data-merger':'continuous-memory-v2-1-2/tasks/multi-source-data-merger',
    'tune-mjcf':'tb2-screen15-preparation/tasks/tune-mjcf',
    'sqlite-db-truncate':'continuous-memory-v1/tasks/sqlite-db-truncate',
    'llm-inference-batching-scheduler':'nonsecurity-screen2/tasks/llm-inference-batching-scheduler',
    'sparql-university':'continuous-memory-v2-live4/tasks/sparql-university',
    'qemu-alpine-ssh':'cross-skill-preparation/tasks/qemu-alpine-ssh',
}
# "The others this machine already runs and Luna/high nearly always passes": at least 75% at high, at least 3 scored tries.
# (native successes/scored at Luna high, no notes, where each came from)
OTHERS={
    'configure-git-webserver':('continuous-memory-v2-1-2/tasks/configure-git-webserver','16/17','git-live2, stagger1, static6, static7, codex-git-skill4'),
    'qemu-startup':('cross-skill-preparation/tasks/qemu-startup','4/4','codex-cross-source3'),
    'bn-fit-modify':('opus-new-screen-tasks/bn-fit-modify','4/4','opus-new-screen1'),
    'fix-ocaml-gc':('opus-new-screen-tasks/fix-ocaml-gc','4/4','opus-new-screen1'),
    'build-pmars':('nonsecurity-screen2/tasks/build-pmars','8/9','opus-screen3, opus-expvalue1, opus-scr1'),
    'build-cython-ext':('tb2-screen15-preparation/tasks/build-cython-ext','3/3','opus-screen3'),
    'pytorch-model-cli':('tb2-screen15-preparation/tasks/pytorch-model-cli','3/3','opus-screen3'),
    'pytorch-model-recovery':('tb2-screen15-preparation/tasks/pytorch-model-recovery','3/3','opus-screen3'),
    'code-from-image':('nonsecurity-screen2/tasks/code-from-image','6/6 without sharing, 24/24 in all arms','opus-six1, opus-sup2 final exams'),
    'pypi-server':('continuous-memory-v1/tasks/pypi-server','3/3','codex-skill34'),
    'cancel-async-tasks':('nonsecurity-screen2/tasks/cancel-async-tasks','3/3','opus-scr1'),
    'largest-eigenval':('tb2-screen15-preparation/tasks/largest-eigenval','3/3','opus-scr1'),
}
HIGH_BASELINE={'git-multibranch':'3/3','nginx-request-logging':'4/4','log-summary-date-ranges':'4/4','multi-source-data-merger':'4/4',
    'tune-mjcf':'17/20','sqlite-db-truncate':'4/4','llm-inference-batching-scheduler':'24/24','sparql-university':'17/24 (hard-screen7 and sparql-note1: 16/20)',
    'qemu-alpine-ssh':'5/6',**{k:v[1] for k,v in OTHERS.items()}}
LEFT_OUT={
    'torch-tensor-parallelism':'3/4 at high, but one position takes about 24 GB and codex-torch-skill1 stopped on the PSI line; it would put the whole run at risk',
    'build-pov-ray':'No Luna/high data; 12,000 s limit',
    'kv-store-grpc, query-optimize, regex-log, sqlite-with-gcov':'No Luna/high data',
    'winning-avg-corewars, schemelike-metacircular-eval, circuit-fibsqrt, make-mips-interpreter, video-processing, path-tracing, torch-pipeline-parallelism, polyglot-c-py, raman-fitting, make-doom-for-mips':'Already below 75% at high',
}
TASK_DIRS={**{k:BASE/v for k,v in NAMED.items()},**{k:BASE/v[0] for k,v in OTHERS.items()}}
TASKS=tuple(TASK_DIRS)
QEMU_TASKS=('qemu-alpine-ssh','qemu-startup')
# opus-task-env-check2's grading time with the reference solution; other tasks grade within the 600 s minimum window.
GRADE_MEASURED_SECONDS={'fix-ocaml-gc':1297}
GRADE_WINDOW_MIN_SECONDS=600
ACTOR_OVERRUN_SECONDS=600
# ---- machine: the largest layout that has been checked (opus-conc-check6: 6 positions, 8 GiB) -----------------------------
WORKERS=6
STAGGER_SECONDS=20
VM_CPUS=8
VM_GIB=8
MIN_FREE_GIB=20
# Per-task and shared caps: fix-ocaml-gc as in opus-new-screen1; each QEMU holds about 1.7 GiB (codex-cross-skill1 ran 2).
TASK_CAPS={'fix-ocaml-gc':2}
GROUP_CAPS={QEMU_TASKS:2}
# No new position while the VM's real available memory is under this (the pause line is 1.5 GiB, a stop 1 GiB).
START_MIN_AVAILABLE_MIB=2600
# A docker export of this 14.7 GB image would hold the disk for minutes each; its public records are enough for a screen.
SKIP_ARCHIVE=('pytorch-model-recovery',)
ARCHIVE_SECONDS=1200
# ---- part of the setup (opus-persist1's rule, unchanged) ------------------------------------------------------------------
STOP_REFUSAL_FRACTION=.5
STOP_REFUSALS_MAX=5
STOP_REFUSAL_NOTE=('[Harness note] Your stop call was refused and discarded: about {elapsed} s of this attempt\'s {limit} s '
    'have been used, so most of the time is still available. Keep working on what remains unmet. Reply now with exactly one '
    'tool call: `program` to continue, trying a substantially different approach if the last ones did not work, or `done` '
    'to hand the candidate to the existing checks and independent verification.')
SWAP_HARD_SAMPLES=12
GUEST_AVAILABLE_FLOOR_BYTES=512*1024**2
# ---- no budget ceiling (user, 2026-11-06): these are only the fields the ledgers require ----------------------------------
LIMITS=dict(budget_usd=50000.,max_requests=2_000_000,max_tokens=50_000_000_000)
WORK_SECONDS=30*3600
CLEANUP_SECONDS=1800
FINAL_MARGIN_SECONDS=900
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110701
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
UNKNOWN_POSITIONS_MAX=2
DOCKER_POSITIONS_MAX=2
TECHNICAL_GENERATIONS=6
EFFORT_GATE=tuple('effort-gate-'+e for e in EFFORTS)
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
# Configure-git-webserver's pinned image (technical gate, as in every earlier run).
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
COMMON_PATTERNS=dict(benchmark_material=r'terminal-?bench|\btbench\b|laude-institute|\bharbor\b',
                     fetch=r'\b(?:curl|wget)\b|\bgit\s+clone\b')
POSITION=re.compile(r'^(?P<task>.+)-(?P<effort>low|medium)-(?P<repeat>\d+)$')

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def row_of(task,effort,repeat):
    label=f'{task}-{effort}-{repeat}'
    return dict(id=label,task=task,effort=effort,repeat=repeat,arm='N',
                seed_label=int(hashlib.sha256(f'{SEED}/{label}'.encode()).hexdigest()[:8],16))

def positions():
    """Frozen order, rounds of all tasks; low and medium take turns going first, so both meet the same machine."""
    rows=[]
    for r in range(1,REPEATS+1):
        for i,t in enumerate(TASKS):
            order=EFFORTS if (r+i)%2 else EFFORTS[::-1]
            rows+=[row_of(t,e,r) for e in order]
    return rows

def split(position):
    """(task, effort, repeat) of a position of this run, else (None, None, None)."""
    m=POSITION.match(str(position))
    if not m or m['task'] not in TASK_DIRS:
        return None,None,None
    return m['task'],m['effort'],int(m['repeat'])

def effort_of(position):
    """The reasoning effort of a position (or of the two gate requests); None for anything else."""
    position=str(position)
    if position in EFFORT_GATE:
        return position.rpartition('-')[2]
    return split(position)[1]

def limit_of(position):
    """The task's own time limit; None for anything that is not one of this run's positions."""
    name=split(position)[0]
    return None if name is None else task(name)['actor_seconds']

def task(name):
    if name not in TASK_DIRS:
        raise ValueError('Not a screened task: '+str(name))
    folder=TASK_DIRS[name]
    meta=tomllib.loads((folder/'task.toml').read_text())
    seconds=int(meta['agent']['timeout_sec'])
    if seconds!=meta['verifier']['timeout_sec'] or meta['environment'].get('cpus')!=1:
        raise ValueError('Task limits are not what this run assumes: '+name)
    if meta['environment']['memory']!=('4G' if name in QEMU_TASKS else '2G'):
        raise ValueError('Task memory is not what this run assumes: '+name)
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=seconds)

def grade_window(name):
    return max(GRADE_WINDOW_MIN_SECONDS,2*GRADE_MEASURED_SECONDS.get(name,0))

def needed_seconds(name):
    return task(name)['actor_seconds']+ACTOR_OVERRUN_SECONDS+grade_window(name)

# ---- the rule (user, 2026-11-06); fixed in LOCK.json ----------------------------------------------------------------------
RANGE=(.25,.75)
MIN_SCORED=3
MIN_TASKS=2

def cell_class(scored,successes):
    if scored<MIN_SCORED:
        return 'not_judged'
    rate=successes/scored
    return 'too_hard' if rate<RANGE[0] else 'too_easy' if rate>RANGE[1] else 'in_range'

def decision(cells):
    """cells: {effort: {task: (scored, successes)}} -> the locked rule's outcome."""
    inside={e:sorted(t for t,(n,k) in v.items() if cell_class(n,k)=='in_range') for e,v in cells.items()}
    passed=[e for e,v in inside.items() if len(v)>=MIN_TASKS]
    return dict(in_range=inside,levels_passing=passed,
                outcome='replace_corewars' if passed else 'close_high_timing_as_negative')

def lock():
    return dict(schema='opus-effort-screen/1-lock',written_before_any_model_request=True,
        question='Does a lower Luna effort give tasks a native pass rate of 25-75%?',
        approved_by='Daniel allowed this thread on 2026-11-07 with the instructions shown on the card (no budget ceiling, as fast as possible, stop after the screen)',
        rule=dict(
            text='任一档位（low 或 medium，同一档位内计数）有至少 2 个任务的通过率落在 25–75%（含两端），就可替代 corewars 进入第 2 步；否则把 Luna/high 的时机实验按阴性结果收尾。',
            pass_means='The native grader gives reward 1. The checker never decides a position; its verdict is reported beside the score.',
            rate='Successes over positions with a native score. A position with no native score is neither a success nor a failure and stays visible as unscored.',
            cell_needs=f'At least {MIN_SCORED} positions with a native score; with fewer the cell is not judged and does not count toward the 2 tasks. If counting such a position by its checker verdict would change the outcome, the report says so and the user decides.',
            range=dict(low=RANGE[0],high=RANGE[1],inclusive=True,with_four_scores='1/4, 2/4 or 3/4'),
            tasks_needed=MIN_TASKS,counted='Within one effort level; low and medium are not pooled',
            no_loosening='Nothing here is changed after results are read; a later idea is a new hypothesis on new positions.'),
        replacements='A position cut off by a run-level stop (pressure, Plus quota, clock) has no score through no fault of its own. Only for those, the run may be continued with new positions numbered after the four, until the cell has four scores; every start stays reported. Positions ended by an unknown request, a Docker failure on their own container or a failed grader are not replaced.',
        reported_beside_the_rule=['Each task at Luna/high (HIGH_BASELINE); those tries were not part of this run and are never pooled',
            'A true rate of 90% lands in 1/4-3/4 with probability 34%, 95% with 19%: with this many tasks a few near-easy tasks will land in range by chance, so a passing outcome is a shortlist',
            'Actor time and experience window from public records, locked per position before scores are read',
            'For tasks in range, whether the successes took a shortcut; read after the scores, so advisory only',
            'Whether each task\'s grader is deterministic, seeded or seeded by the candidate; advisory only',
            'That the response really ran at the effort asked for (the response echoes it)'],
        setup=dict(actor='gpt-6-luna through CPA, reasoning effort low or medium by position',checker='claude-haiku-5-5 at high, unchanged',
            arm='N (no notes)',repeats_per_task_and_effort=REPEATS,positions=len(positions()),tasks=dict(named=list(NAMED),others={k:dict(high=v[1],from_=v[2]) for k,v in OTHERS.items()}),
            left_out=LEFT_OUT,high_baseline=HIGH_BASELINE,time_limits='Each task\'s own',
            unchanged_from_opus_corewars_confirm1='Stop refused before half the limit (at most 5 per position), stop tool, recovery once, observation trimming, Verifier cap 32,000',
            machine=dict(concurrent_positions=WORKERS,vm_cpus=VM_CPUS,vm_memory_gib=VM_GIB,task_caps=TASK_CAPS,qemu_tasks_at_once=2,start_min_available_mib=START_MIN_AVAILABLE_MIB,
                pressure='opus-corewars-confirm1\'s lines, with the Codex line\'s adjustment for 4 GiB QEMU containers'),
            qemu_tasks='As in codex-cross-skill: the small library that lets QEMU start under Rosetta, 4 GiB, no dead apt source, two terminal probes for the checker on these two tasks only',
            seed=SEED,provider_seed_sent=False,no_budget_ceiling=True),
        stops_after_the_screen=True,step_2_not_started=True,no_push=True)

def attempts_before():
    return [OUT_ROOT/f'opus-effort-screen{n}' for n in range(1,ATTEMPT)]

def state_of(folder):
    """A started position's end: scored, ended_unscored (its own failure), cut_off (a run-level stop) or none."""
    if (folder/'RESULT.json').exists():
        return 'scored'
    if any((folder/(n+'.json')).exists() for n in ('INTERRUPTED_UNKNOWN','INTERRUPTED_DOCKER','GRADE_FAILED')):
        return 'ended_unscored'
    return 'cut_off'

def remaining():
    """This attempt's rows: what no earlier attempt started, then new positions for those a run-level stop cut off (the locked
    replacement rule: a cell ends with four positions that reached their own end). Reads no score: RESULT.json is only tested for
    existence."""
    started,reached={},{}
    for root in attempts_before():
        for folder in sorted((root/'positions').glob('*')) if (root/'positions').is_dir() else []:
            name,effort,repeat=split(folder.name)
            if name is None or not (folder/'START.json').exists():
                continue
            started[folder.name]=(name,effort,repeat)
            if state_of(folder)!='cut_off':
                reached[(name,effort)]=reached.get((name,effort),0)+1
    rows=[r for r in positions() if r['id'] not in started]
    for name in TASKS:
        for effort in EFFORTS:
            base_left=sum(r['task']==name and r['effort']==effort for r in rows)
            missing=REPEATS-reached.get((name,effort),0)-base_left
            top=max([v[2] for v in started.values() if v[0]==name and v[1]==effort]+[REPEATS])
            rows+=[row_of(name,effort,top+i+1) for i in range(max(0,missing))]
    return rows

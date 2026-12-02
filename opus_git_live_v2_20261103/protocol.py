from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-git-live2'
OUTPUT=BASE/RUN_ID
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
TASKS=BASE/'continuous-memory-v1/tasks'
SOURCE_TASK='git-multibranch'
TASK='configure-git-webserver'
SOURCE_IMAGE_REF='alexgshaw/git-multibranch:20251031'
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
# Actual use plus worst-case reservations of four positions and one writer in flight.
LIMITS=dict(budget_usd=9.,max_requests=700,max_tokens=16_000_000)
WORK_SECONDS=10800
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110308
WORKERS=4
STAGGER_SECONDS=20
VM_CPUS=6
VM_GIB=6
WRITER_MAX_CALLS=8
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
PROBE_ACCEPTANCE=ROOT/'opus_git_probe_validation_20261102/INDEPENDENT_ACCEPTANCE.json'
RESOURCE_ACCEPTANCE=ROOT/'opus_git_static_v6_20261103/CAPACITY_REVIEW.json'
SCIENTIFIC_PRECEDENT=BASE/'opus-git-static6/TERMINAL.json'
PREDECESSOR=BASE/'opus-git-live1/TERMINAL.json'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def positions():
    rows=[dict(id='source-1',arm='source',task=SOURCE_TASK),dict(id='L1',arm='L',task=TASK),
          dict(id='N1',arm='N',task=TASK),dict(id='L2',arm='L',task=TASK)]
    for r in rows:r['seed_label']=int(hashlib.sha256(f'{SEED}/{r["id"]}'.encode()).hexdigest()[:8],16)
    return rows

def task(name=TASK):
    import tomllib
    folder=TASKS/name
    meta=tomllib.loads((folder/'task.toml').read_text())
    if meta['agent']['timeout_sec']!=900 or meta['environment']['memory']!='2G':
        raise ValueError('Original task envelope drift')
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=900)

def plan():
    return dict(schema='opus-git-live/1',run_id=RUN_ID,positions=positions(),
        question='Can a lesson from a concurrently running source reach a receiver while it is still working, '
                 'and does the receiver keep working after delivery?',
        kind='mechanism calibration; L/N outcomes are descriptive only',
        source_task=SOURCE_TASK,receiver_task=TASK,source_scored=False,
        start='All four start together in frozen order, 20 s apart; at most four positions at once',
        writer=dict(model='gpt-6-luna',max_calls=WRITER_MAX_CALLS,one_in_flight=True,asynchronous=True,
            trigger='A successful public observation after one or more failed ones (fault then fix); '
                    'plus one final call when the source ends. Failure = nonzero exit or a generic error marker.',
            input='Source public programs and traces only, prior notes, source instruction',
            note_piece_chars=600,note_total_chars=2000,empty_note_allowed=True),
        delivery='L receives every note published since its previous request, appended after the native action '
                 'contract; N and the source receive nothing',
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),container_memory_limit_mib=2048,
        gates=dict(
            M1_timely_delivery='At least one fault-then-fix note is published before the source ends and reaches an L '
                               'receiver that then sends at least one more Actor request and runs at least one more program',
            M2_clean_run='All four positions end without infrastructure failure, no unknown request, cleanup passes',
            M3_consistent_verdicts='No receiver that ended done has native score 0'),
        descriptive=['L vs N native success, receiver tokens, actor wall time, verifier rounds',
                     'note texts, publish times, delivery request ordinals and remaining receiver time',
                     'public adoption review written before any receiver score is read'],
        no_effect_claim=True,no_live_effect_gate=True,no_automatic_additions=True,
        resource_acceptance=dict(path=str(RESOURCE_ACCEPTANCE),note='Same 6 GiB / four-position runtime as opus-git-static6'),
        probe_acceptance=dict(path=str(PROBE_ACCEPTANCE),sha256=sha(PROBE_ACCEPTANCE)),
        historical_unknowns=dict(ids=HISTORICAL_UNKNOWN_IDS,state='unknown_released',risk_retained=True),
        predecessor=dict(run_id='opus-git-live1',state='interrupted',cause='Source verifier asked for the receiver-only Git probe; '
            'the probe path raised instead of refusing, which stopped all four positions. Kept as is; not replayed.',
            fix='Refuse that probe for any non-receiver task as a failed command (exit 126); nothing else changed'),
        authorization='User 2026-11-03: turn to live testing; minimal fix and retry under the standing rule')

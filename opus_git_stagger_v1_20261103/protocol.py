from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-git-stagger1'
OUTPUT=BASE/RUN_ID
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
TASKS=BASE/'continuous-memory-v1/tasks'
SOURCE_TASK='git-multibranch'
TASK='configure-git-webserver'
SOURCE_IMAGE_REF='alexgshaw/git-multibranch:20251031'
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
# Actual use of three opus-git-live2-sized blocks with headroom, plus worst-case reservations
# of four positions and one writer in flight (4 x (Haiku $1.08 + Luna $0.306) + $0.306).
LIMITS=dict(budget_usd=15.,max_requests=1500,max_tokens=40_000_000)
WORK_SECONDS=10800
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110309
BLOCKS=3
WORKERS=4
RECEIVER_OFFSET_SECONDS=240
RECEIVER_STAGGER_SECONDS=20
# Each arm takes each start slot once across the three blocks.
ARM_ORDER=(('L','O','N'),('O','N','L'),('N','L','O'))
VM_CPUS=6
VM_GIB=6
WRITER_MAX_CALLS=8
# Longest known Haiku verifier reply on this line: 7,763 output tokens (370 calls through 11/03).
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
PROBE_ACCEPTANCE=ROOT/'opus_git_probe_validation_20261102/INDEPENDENT_ACCEPTANCE.json'
RESOURCE_ACCEPTANCE=ROOT/'opus_git_static_v6_20261103/CAPACITY_REVIEW.json'
SCIENTIFIC_PRECEDENT=BASE/'opus-git-live2/TERMINAL.json'
CAP_PRECEDENT=BASE/'codex-git-skill2/TERMINAL.json'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def blocks():
    out=[]
    for b,order in enumerate(ARM_ORDER,1):
        rows=[dict(id=f'b{b}-source',arm='source',task=SOURCE_TASK,block=f'b{b}',slot=0,start_after=0)]
        rows+=[dict(id=f'b{b}-{arm}',arm=arm,task=TASK,block=f'b{b}',slot=k,
                    start_after=RECEIVER_OFFSET_SECONDS+(k-1)*RECEIVER_STAGGER_SECONDS)
               for k,arm in enumerate(order,1)]
        for r in rows:r['seed_label']=int(hashlib.sha256(f'{SEED}/{r["id"]}'.encode()).hexdigest()[:8],16)
        out.append(dict(id=f'b{b}',rows=rows))
    return out

def positions():
    return [r for b in blocks() for r in b['rows']]

def task(name=TASK):
    import tomllib
    folder=TASKS/name
    meta=tomllib.loads((folder/'task.toml').read_text())
    if meta['agent']['timeout_sec']!=900 or meta['environment']['memory']!='2G':
        raise ValueError('Original task envelope drift')
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=900)

def plan():
    return dict(schema='opus-git-stagger/1',run_id=RUN_ID,blocks=blocks(),
        question='When receivers start after a running source has begun publishing lessons, does sharing them as '
                 'they appear (L) use fewer receiver tokens than sharing only when the source finishes (O), '
                 'without lowering success?',
        source_task=SOURCE_TASK,receiver_task=TASK,source_scored=False,
        layout=dict(blocks=BLOCKS,run='one block at a time; each block is its own source plus one L, one O and one N',
            source_start=0,receiver_starts_after_source_seconds=[RECEIVER_OFFSET_SECONDS+i*RECEIVER_STAGGER_SECONDS for i in range(3)],
            arm_order=ARM_ORDER,arm_order_rule='Latin square: each arm takes each start slot once',
            concurrent_positions=WORKERS),
        arms=dict(L='Every note published before its start arrives with its first Actor request; later notes arrive with the next request',
                  O='Nothing while the source runs; every note arrives with the first Actor request after the source ends',
                  N='No notes'),
        writer=dict(model='gpt-6-luna',per_block=True,max_calls=WRITER_MAX_CALLS,one_in_flight=True,asynchronous=True,
            trigger='A successful public source observation after one or more failed ones; plus one final call when the source ends',
            input='That block\'s source public programs and traces, prior notes of that block, source instruction',
            note_piece_chars=600,note_total_chars=2000,empty_note_allowed=True),
        verifier_cap=dict(output_cap=VERIFIER_OUTPUT_CAP,resamples=CAP_RESAMPLES,
            rule='A Haiku reply the provider ends at the output cap (message_delta max_tokens with final usage and '
                 'message_stop, the last block left open) is booked known from its usage. Nothing in it is executed '
                 'or kept; the identical request is sent again, at most twice. If every attempt is cut off, only that '
                 'position ends, unscored, and stays in the denominator; the other positions continue. Any other '
                 'incomplete stream stays unknown and stops the run.',
            reason='codex-git-skill2 stopped on such a reply (input 32,782, output 128,000, no content after 6 minutes)'),
        primary=dict(comparison='L vs O',
            rule='All nine receivers scored; L successes >= O successes; sum over blocks of (L tokens + that block\'s '
                 'writer tokens) <= 90% of the sum of O tokens; and L plus writer below O in at least two of three blocks',
            tokens='All Luna and Haiku tokens attributed to the position (Actor and its Verifier)'),
        secondary=['L vs N under the same rule','O vs N descriptive (O is expected to see no note before finishing)',
                   'success, receiver wall time, verifier rounds per arm',
                   'notes published before each receiver start; delivery ordinal and remaining receiver time',
                   'public adoption review written before any receiver score is read'],
        flags=['A block whose source ends before its first receiver starts is reported, never dropped'],
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),container_memory_limit_mib=2048,
        resource_acceptance=dict(path=str(RESOURCE_ACCEPTANCE),note='Same 6 GiB / four-position runtime as opus-git-static6 and opus-git-live2'),
        probe_acceptance=dict(path=str(PROBE_ACCEPTANCE),sha256=sha(PROBE_ACCEPTANCE)),
        historical_unknowns=dict(ids=HISTORICAL_UNKNOWN_IDS,state='unknown_released',risk_retained=True),
        precedent=dict(run_id='opus-git-live2',note='Same source, receiver, writer, delivery and runtime; ran clean'),
        no_automatic_additions=True,
        authorization='User 2026-11-03: prepare the staggered live comparison with the verifier cap relaxation ("做吧")')

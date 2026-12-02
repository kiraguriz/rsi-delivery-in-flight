from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-hard-screen7'
OUTPUT=BASE/RUN_ID
# Host checks that fail here leave the run identity unused (no VM, guest or model yet).
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
# Zero-model image inventory before launch (inventory.py); never consumes the run identity.
INVENTORY_ROOT=BASE/(RUN_ID+'-inventory')
# Full local task folders. Only task.toml and instruction.md are read here; tests run inside the native grader.
TASK_DIRS={
    'llm-inference-batching-scheduler':BASE/'nonsecurity-screen2/tasks/llm-inference-batching-scheduler',
    'make-mips-interpreter':BASE/'nonsecurity-screen2/tasks/make-mips-interpreter',
    'path-tracing':BASE/'nonsecurity-screen2/tasks/path-tracing',
    'sparql-university':BASE/'continuous-memory-v2-live4/tasks/sparql-university',
}
# Every eligible hard task (see plan()); the 1,800 s ones first in each round, the 900 s one last.
TASKS=('llm-inference-batching-scheduler','make-mips-interpreter','path-tracing','sparql-university')
RESERVES=()
REPEATS=4
TIMEOUTS=(900,1800)
# The technical gate uses configure-git-webserver's pinned image (already local; opus-luna-screen2).
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
# Twelve 1,800 s and four 900 s positions at up to ~6M and ~3M tokens (git-multibranch used 2.2-3.1M in 900 s),
# plus worst-case reservations of four positions in flight (Haiku $1.08 at the 32,000 cap, Luna $0.306).
# Cash stays at the Luna ledger's $20 per-run ceiling: opus-hard-screen1 asked $30 and was refused at registration.
LIMITS=dict(budget_usd=20.,max_requests=5000,max_tokens=120_000_000)
# Worst case: twelve positions of ~35 min and four of ~20 min, four at once, is about 2 h 10 min.
WORK_SECONDS=14400
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110401
WORKERS=4
STAGGER_SECONDS=40
VM_CPUS=6
VM_GIB=6
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
# CPA's own refusal (no usable account; never forwarded upstream): booked rejected at $0 and, when Retry-After is
# at most CPA_RETRY_AFTER_MAX, the same request is sent again after it as a new attempt (opus-hard-screen2 stop).
CPA_REFUSAL_STATUS=503
CPA_REFUSAL_PREFIX='auth_unavailable: no auth available'
CPA_REFUSAL_MAX_ELAPSED=5.
CPA_RETRY_AFTER_MAX=300
CPA_REFUSALS_PER_REQUEST=10
# A Luna request forwarded upstream that ends without a result stays unknown and ends only its own position; the
# third such position stops the run (two unknowns still leave four of the six shared Luna lanes free).
UNKNOWN_POSITIONS_MAX=2
# No byte (before or after the reply headers), or nothing but keepalives, for this long ends a Luna request unknown
# (opus-hard-screen3: one stream hung 21 minutes; normal requests today took at most 417 s in all).
CPA_STALL_SECONDS=300
# The real-model technical gate's generation cap. Normally three suffice; two gates today needed one more (a python3
# attempt; a text reply that needed correction), and the user widened it from four (opus-hard-screen4).
TECHNICAL_GENERATIONS=6
# Layer 1 (luna_incomplete_review_20261104): a reply that ends without any tool call is discarded (usage booked) and
# the same turn is sent once more with this note appended; at most this many times per position.
RECOVERIES_PER_POSITION=1
RECOVERY_NOTE=('[Harness note] Your previous reply ended without calling a tool, so it was discarded. Reply now with '
    'exactly one tool call: `program` to keep working, `done` to hand the candidate to the existing checks and '
    'independent verification (a check may honestly print FAIL for a requirement that still fails), or `stop` if '
    'you have tried substantially different approaches and judge that the remaining requirements cannot be met in '
    'the time left.')
# Layer 2: an honest way to end an attempt without claiming success; the position is then graded as is.
STOP_DESCRIPTION=('End your attempt without claiming success. Use only after you have tried substantially different '
    'approaches and judge that the remaining requirements cannot be met in the time left; otherwise keep working with '
    'program. The harness ends the attempt immediately and grades the current machine state as is.')
STOP_REASON_DESCRIPTION='One or two sentences: what remains unmet and why you are stopping.'
# opus-hard-screen5 stopped when one program printed 1.36 MB: the next request exceeded the client's input bound and
# could not be sent. Only when a request would exceed that bound, each oversized observation in it keeps its first and
# last OBSERVATION_KEEP_CHARS characters around this note (newest first, until the request fits).
OBSERVATION_KEEP_CHARS=20000
OBSERVATION_NOTE=('\n\n[... {omitted} characters of this output were omitted by the harness so the request fits its '
    'size limit; the full output was produced on the machine. Print only what you need, for example write long logs '
    'to a file and read selected parts. ...]\n\n')
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
# Both historical unknowns keep their full risk; their slots were released by the user.
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
RESOURCE_ACCEPTANCE=ROOT/'opus_git_static_v6_20261103/CAPACITY_REVIEW.json'
# Same runtime, positions, cap client and grading path: opus-luna-screen2 ran 24 positions on six tasks clean.
PRECEDENTS=(BASE/'opus-luna-screen2/TERMINAL.json',BASE/'opus-git-static7/TERMINAL.json')

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def positions():
    # Frozen start order, task by task in rounds, so each task's four runs spread over the run.
    # At most WORKERS run at once; the next starts when one ends, at least STAGGER_SECONDS after the last start.
    return [dict(id=f'{t}-{r}',task=t,repeat=r,arm='N',
                 seed_label=int(hashlib.sha256(f'{SEED}/{t}/{r}'.encode()).hexdigest()[:8],16))
            for r in range(1,REPEATS+1) for t in TASKS]

def task(name):
    """The task's own time limit is the Actor's; 900 s and 1,800 s tasks only."""
    import tomllib
    folder=TASK_DIRS[name]
    meta=tomllib.loads((folder/'task.toml').read_text())
    seconds=meta['agent']['timeout_sec']
    if (seconds not in TIMEOUTS or meta['environment']['memory']!='2G'
            or meta['environment'].get('cpus')!=1):
        raise ValueError('Original task envelope drift: '+name)
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=int(seconds))

def classify(scored,successes,interrupted):
    """One task's screening class from its four positions (fixed before the run; same as opus-luna-screen2)."""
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
    return dict(schema='opus-hard-screen/1',run_id=RUN_ID,positions=positions(),
        question='Which hard tasks does the current setup (Luna Actor, Haiku Verifier, no notes) solve only some of '
                 'the time, so that shared notes have room to help?',
        tasks={t:dict(dir=str(TASK_DIRS[t]),image=task(t)['image'],actor_seconds=task(t)['actor_seconds']) for t in TASKS},
        selection=dict(
            eligible='Local Terminal-Bench 2 task folder with tests; not in the shared exclusion list; hard; 2G memory, '
                     'one CPU; the task\'s own time limit at most 1,800 s; no Luna result at the floor or ceiling in the '
                     'current setup',
            left_out=dict(ceiling=['cancel-async-tasks','configure-git-webserver'],floor=['make-doom-for-mips'],
                          memory_4g=['torch-tensor-parallelism'],no_local_tests_and_3600s=['bn-fit-modify']),
            taken='All four eligible tasks; no draw, no reserves',
            earlier='MiniMax-M3.1-Flash failed the three 1,800 s tasks 0/3 each (nonsecurity-screen2, 10/24); a different '
                    'model and harness, so it only motivates the choice and is never pooled'),
        repeats=REPEATS,arm='No notes',
        layout=dict(positions=len(TASKS)*REPEATS,order='Frozen; task by task in rounds',
            actor_seconds='The task\'s own time limit (1,800 s, or 900 s for sparql-university)',
            concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,verifier_per_position=True),
        verifier_cap=dict(output_cap=VERIFIER_OUTPUT_CAP,resamples=CAP_RESAMPLES,same_as='opus-luna-screen2'),
        technical_gate=dict(generation_cap=TECHNICAL_GENERATIONS,before=4,
            rule='Before any position, a real Haiku Verifier must judge a marker file in a real container correctly '
                 'within this many generations; the two zero-model controls are unchanged. Positions\' Verifiers '
                 'never had this cap.'),
        rule=dict(
            room='Some but not all of its scored positions succeed (1-3 of 4, or 1-2 of 3 when one ended unscored)',
            too_easy='Every scored position succeeds',
            too_hard='No scored position succeeds',
            unreliable='Two or more of its four positions end unscored',
            incomplete='The run stopped before all four of its positions ended; reported, not classed',
            interrupted='A position cut off by the verifier cap (known tokens), ended by a known-incomplete Luna reply, '
                        'or ended by a Luna request that stayed unknown, ends unscored and counts here, never as a task '
                        'failure'),
        cpa_local_refusal=dict(status=CPA_REFUSAL_STATUS,message_prefix=CPA_REFUSAL_PREFIX,retry_after_required=True,
            max_elapsed_seconds=CPA_REFUSAL_MAX_ELAPSED,retry_after_waited_max_seconds=CPA_RETRY_AFTER_MAX,
            attempts_max=CPA_REFUSALS_PER_REQUEST+1,
            rule='A Luna reply matching all of these was refused by CPA itself and never forwarded: it is booked '
                 'rejected at $0 and, after its Retry-After, the same request is sent again as a new attempt with its '
                 'own ledger row. A longer Retry-After, the last attempt or the run deadline ends it known (no wait).'),
        luna_unknown=dict(positions_max=UNKNOWN_POSITIONS_MAX,
            rule='Any other Luna reply without a result stays unknown, is never resent and keeps its reserved risk; '
                 'it ends only the position it was sent for (unscored, counted). The third such position stops the run.'),
        luna_incomplete=dict(
            rule='A Luna reply that ends incomplete with its usage booked (opus-hard-screen3: max_messages, 101 items and '
                 'no action) is never decoded, graded or resent; it ends only its own position (unscored, counted).'),
        luna_stall=dict(seconds=CPA_STALL_SECONDS,
            rule='No byte from CPA for this long, before or after the reply headers, or nothing but keepalives for as '
                 'long, ends the Luna request unknown (the Luna unknown rule then applies). Each request records when '
                 'its headers came and its longest silence.'),
        descriptive=['tokens (Actor, Verifier), Actor wall time, verifier rounds and HTTP per position and task',
                     'how failures end (Actor declared done, time limit, cap truncation, incomplete reply, unknown Luna '
                     'request), from public records only',
                     'CPA refusals: attempts, Retry-After and time waited, per position',
                     'Luna streams: header arrival and longest silence per request, and stall cutoffs'],
        next_step='Tasks classed room feed a separate notes-vs-no-notes design (new approval). The public records of '
                  'this run may serve as same-task notes later.',
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),container_memory_limit_mib=2048,
        resource_acceptance=dict(path=str(RESOURCE_ACCEPTANCE),note='Same 6 GiB / four-position runtime as opus-luna-screen2'),
        precedents=[str(x) for x in PRECEDENTS],
        predecessor=dict(run_id='opus-luna-screen2',result='Six medium tasks, every scored position succeeded; all too easy'),
        follows=dict(run_id='opus-hard-screen5',package='opus_hard_screen_v5_20261104',
            note='v5 stopped when one program printed 1.36 MB and the next request exceeded the input bound; v6 '
                 '(opus_hard_screen_v6_20261104) was frozen with the two layers below and never run',
            change='v6 plus oversized-output trimming and the input-bound exit, and the run identity only; tasks, '
                   'positions, order, limits, time window, gate and the v3-v6 rules unchanged'),
        observation_trim=dict(keep_chars=OBSERVATION_KEEP_CHARS,note=OBSERVATION_NOTE,
            rule='Only when a request\'s estimated input exceeds the client\'s hard bound, each observation in it longer '
                 'than twice the kept size (newest first, until it fits) keeps its first and last kept characters '
                 'around the note. Applied to that request only; recorded in OBSERVATION_TRIMS.jsonl.'),
        input_bound=dict(
            rule='A request still above the bound after trimming is never sent (zero cost); it ends only its own '
                 'position (unscored, counted as interrupted).'),
        luna_recovery=dict(per_position=RECOVERIES_PER_POSITION,note=RECOVERY_NOTE,
            rule='An Actor reply that ends incomplete without any tool call (the four 101-item loops of 10/30-11/04) '
                 'is discarded, never decoded, its usage booked; the same turn is sent once more with the note '
                 'appended (that request only). A second such reply in the position ends it as before.'),
        actor_stop=dict(tool='stop',description=STOP_DESCRIPTION,
            rule='Offered beside program and done on every Actor turn. A stop call ends the attempt without claiming '
                 'success; the reply is never executed, the position is locked and graded as is (counted, scored).'),
        historical_unknowns=dict(ids=HISTORICAL_UNKNOWN_IDS,state='unknown_released',risk_retained=True),
        limitations=['Four runs per task only separate clear cases',
                     'Only four hard tasks are available locally with tests; others would need a download'],
        no_notes=True,no_automatic_additions=True,no_scientific_replay=True,provider_seed_sent=False,
        authorization='User 2026-11-04: screen hard tasks next ("换 hard 题筛"), launch it ("批准开跑"), rerun with '
                      'the two CPA rules ("加两条再重跑"), and again with the incomplete-reply rule and a 300 s stall '
                      'cutoff ("做 v4 再重跑"), then with the technical gate widened to six generations ("放宽吧"); '
                      'v6 adds both layers of the incomplete-reply review ("在 v6 实现一二层一起"); v7 adds '
                      'oversized-output trimming and the input-bound exit (proposed after opus-hard-screen5)')

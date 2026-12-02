from pathlib import Path
import hashlib
import json
import math

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUN_ID='opus-sparql-note1'
OUTPUT=BASE/RUN_ID
# Host checks that fail here leave the run identity unused (no VM, guest or model yet).
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
# Built from opus-sched-note2's package (it ran on 2026-11-04; its files stay unchanged).
PREDECESSOR=ROOT/'opus_sched_note_v2_20261104'
TASK='sparql-university'
# opus-hard-screen7's local task folder. Only task.toml and instruction.md are read here; tests run inside the grader.
TASK_DIR=BASE/'continuous-memory-v2-live4/tasks'/TASK
TASKS=(TASK,)
ACTOR_SECONDS=900
# The technical gate uses configure-git-webserver's pinned image (already local; opus-hard-screen7, opus-sched-note2).
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
SCREENS=('opus-hard-screen2','opus-hard-screen3','opus-hard-screen5','opus-hard-screen7')

# ---- the note's source: one earlier attempt at this same task, chosen by public records only ---------------------
# Every earlier attempt whose public result is "done" (its Actor declared done and its Verifier accepted), with its
# total tokens (Actor and Verifier) from the shared ledgers. The rule (opus-sched-note2's, unchanged) takes the fewest.
# No score is used by the rule. screen5's third position never got there: that run stopped after its fifth step.
SOURCE_CANDIDATES=(
    ('opus-hard-screen2','sparql-university-1',242481),
    ('opus-hard-screen3','sparql-university-1',268272),
    ('opus-hard-screen5','sparql-university-1',263562),
    ('opus-hard-screen5','sparql-university-2',193606),
    ('opus-hard-screen7','sparql-university-1',185629),
    ('opus-hard-screen7','sparql-university-2',683050),
    ('opus-hard-screen7','sparql-university-3',282433),
    ('opus-hard-screen7','sparql-university-4',230751))
SOURCE_RUN,SOURCE_POSITION,SOURCE_TOKENS=min(SOURCE_CANDIDATES,key=lambda c:c[2])
SOURCE_ROOT=BASE/SOURCE_RUN/'positions'/SOURCE_POSITION
# What a done attempt costs on average (293,723): the full cost is also reported with this as the source's cost.
SOURCE_MEAN_TOKENS=round(sum(c[2] for c in SOURCE_CANDIDATES)/len(SOURCE_CANDIDATES))
# Every other earlier attempt (the seven other done ones and screen5's third): their public programs are the no-note
# baseline that filters the adoption markers.
UNFINISHED=(('opus-hard-screen5','sparql-university-3'),)
BASELINE=tuple((r,q) for r,q,_ in SOURCE_CANDIDATES if (r,q)!=(SOURCE_RUN,SOURCE_POSITION))+UNFINISHED
# opus_transfer_live's allowlist of public files: the source's programs and their outputs. Its sixth and eighth steps
# hold only the done checks, which are not read.
SOURCE_FILES=('program.sh','program.py','trace.txt','trace_meta.json')
PROGRAM_FILES=('program.sh','program.py')
WRITER_SOURCE_CHARS=60000
# The source's saved query: the heredoc its fourth step wrote to /app/solution.sparql (the writer sees that program).
# Used only to count, descriptively, how much of it the note repeats word for word.
SOURCE_QUERY_PROGRAM='actor/iter_04/program.sh'
QUERY_TARGET='/app/solution.sparql'
QUERY_LINE_MIN=12
QUERY_KEYWORDS=('SELECT','WHERE','FILTER','EXISTS','OPTIONAL','BOUND','HAVING','GROUP BY','STRSTARTS','COUNT')
# One writer reply, as in opus-sched-note2.
NOTE_CAP=1500
WRITER_ATTEMPTS=3
DELIVERY_HEADER=('PEER NOTE (another agent wrote this from the public record of its own earlier attempt at this same '
                 'task; verify before relying on it):')

# ---- adoption markers, extracted from the note and locked before the first position (opus-sched-note2's) ----------
MARKERS_MAX=12
INTEGER_RUN_MIN=3
# A marker is effective when at most this many of the eight baseline attempts' programs contain it.
BASELINE_PRESENT_MAX=1
# Adopted: some effective marker in at least ADOPTED_M_SHARE of the started M positions and at most ADOPTED_N_SHARE of
# the started N positions (10 of 16 and 2 of 16). Not adopted: at least NOT_ADOPTED_MARKERS_MIN effective markers,
# each in at most ADOPTED_N_SHARE of the started M positions. No effective marker: cannot tell. Anything else: unclear.
ADOPTED_M_SHARE=.6
ADOPTED_N_SHARE=.15
NOT_ADOPTED_MARKERS_MIN=2

# ---- run --------------------------------------------------------------------------------------------------------
# Thirty-two positions of at most ~1.5M tokens (the eight done attempts used 0.19-0.68M; about $0.18 each at most),
# plus worst-case reservations of four positions in flight (Haiku $1.08 at the 32,000 cap, Luna $0.306). Every Luna
# reservation is also checked against the shared $20 Luna ceiling of both lines.
LIMITS=dict(budget_usd=12.,max_requests=4800,max_tokens=60_000_000)
# Worst case: thirty-two positions of 900 s plus checks and grading, four at once, is about 2 h 40 min.
WORK_SECONDS=14400
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110501
PAIRS=16
WORKERS=4
STAGGER_SECONDS=40
VM_CPUS=6
VM_GIB=6
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
# opus-hard-screen7's rules: the third position ending with an unknown Luna request stops the run.
UNKNOWN_POSITIONS_MAX=2
TECHNICAL_GENERATIONS=6
# ---- the pre-registered judgment, on the pairs whose two positions both have a native score -----------------------
PAIRS_MIN=12
ALPHA=.05
# With fewer N failures than this among the pairs taking part the rule cannot pass (it needs at least five pairs where
# M succeeded and N failed): reported as too little room to judge, never as a failure.
N_FAILURES_MIN=5
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
# Both historical unknowns keep their full risk; their slots were released by the user.
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
RESOURCE_ACCEPTANCE=ROOT/'opus_git_static_v6_20261103/CAPACITY_REVIEW.json'
# Same runtime, rules and position loop as opus-hard-screen7 (which ran this task) and opus-sched-note2 (same N/M code).
PRECEDENTS=(BASE/'opus-hard-screen7/TERMINAL.json',BASE/'opus-sched-note2/TERMINAL.json')

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def baseline_roots():return [BASE/r/'positions'/q for r,q in BASELINE]

def sign_p(better,worse):
    """One-sided exact sign test: the chance of at least `better` of the better+worse disagreeing pairs going one way
    when each way is equally likely."""
    d=better+worse
    if d==0:return 1.
    return sum(math.comb(d,k) for k in range(better,d+1))/2**d

def threshold(disagreeing):
    """The fewest pairs where M succeeded and N failed that pass, given this many disagreeing pairs (None: never)."""
    return next((b for b in range(disagreeing+1) if sign_p(b,disagreeing-b)<=ALPHA+1e-12),None)

def positions():
    # Frozen start order; pairs alternate which arm starts first. At most WORKERS run at once and the next starts
    # when one ends, at least STAGGER_SECONDS after the previous start.
    return [dict(id=f'p{i}-{a}',pair=i,arm=a,task=TASK,
                 seed_label=int(hashlib.sha256(f'{SEED}/{i}/{a}'.encode()).hexdigest()[:8],16))
            for i in range(1,PAIRS+1) for a in (('N','M') if i%2 else ('M','N'))]

def task(name=TASK):
    """The task's own 900 s limit is the Actor's."""
    import tomllib
    if name!=TASK:
        raise ValueError('One task only: '+str(name))
    meta=tomllib.loads((TASK_DIR/'task.toml').read_text())
    if (meta['agent']['timeout_sec']!=ACTOR_SECONDS or meta['environment']['memory']!='2G'
            or meta['environment'].get('cpus')!=1):
        raise ValueError('Original task envelope drift')
    return dict(task=TASK,dir=str(TASK_DIR),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(TASK_DIR/'instruction.md').read_text(),actor_seconds=ACTOR_SECONDS)

def plan():
    from opus_hard_screen_v7_20261104 import protocol as rules
    from .writer import WRITER_SYSTEM,source_record,baseline_programs,source_query
    _,manifest,chars=source_record()
    _,baseline=baseline_programs()
    share=lambda x:f'{x:.0%}'
    return dict(schema='opus-sparql-note/1',run_id=RUN_ID,positions=positions(),
        question='On a task the setup solves only some of the time, does an Actor that starts with a note written from '
                 'the public record of the cheapest earlier attempt its Verifier accepted succeed more often than one '
                 'without notes?',
        task=dict(name=TASK,dir=str(TASK_DIR),image=task()['image'],actor_seconds=ACTOR_SECONDS),
        why_this_task=dict(
            screen='opus-hard-screen7 classed it "room" (3 of 4 scored attempts succeeded); across opus-hard-screen2, 3, '
                   '5 and 7, 4 of 8 scored attempts succeeded (opus_hard_screen_v7_20261104/FINAL_REPORT)',
            cost='About 3 minutes and 0.19-0.68M tokens per done attempt, so sixteen pairs fit in about an hour',
            earlier_notes='opus-git-static7 and opus-sched-note2 measured savings on tasks solved every time and found '
                          'none; here the question is success, on a task with room for it',
            verifier='Its Verifier accepted all eight earlier done attempts, and four of them scored wrong: the '
                     'Actor-Verifier loop alone does not find these failures',
            user='Proposed after opus-sched-note2 and the side-by-side with the Codex line; the user chose it '
                 '("按这个准备")'),
        source=dict(run=SOURCE_RUN,position=SOURCE_POSITION,tokens=SOURCE_TOKENS,mean_attempt_tokens=SOURCE_MEAN_TOKENS,
            root=str(SOURCE_ROOT),
            rule='Among earlier attempts at this task whose public result is done (Actor declared done, Verifier '
                 'accepted), the one with the fewest total tokens; the rule never uses a score (opus-sched-note2\'s rule, '
                 'unchanged).',
            known_before='The opus-hard-screen7 report, read before this design, shows this attempt scored correct. The '
                         'rule was not chosen for that, but the result is read knowing it: this run measures a note from '
                         'an attempt that was in fact correct.',
            candidates=[dict(run=r,position=q,tokens=t) for r,q,t in SOURCE_CANDIDATES],
            public_files=manifest,record_chars=chars,files_allowlist=list(SOURCE_FILES),
            not_read=['transcript.json','result.json','turn.txt','checks.json','verify2.json','verifier_agent/',
                      'grading/','RESULT.json','any model reasoning'],
            saved_query=dict(program=SOURCE_QUERY_PROGRAM,target=QUERY_TARGET,lines=len(source_query()))),
        baseline=dict(attempts=[dict(run=r,position=q) for r,q in BASELINE],program_files=baseline,
            use='No-note baseline for the adoption markers only (their public programs); never shown to any model'),
        writer=dict(model='gpt-6-luna',effort='high',system=WRITER_SYSTEM,
            system_rule='opus_transfer_live_20261102 WRITER_SYSTEM unchanged except "at most 600 characters" -> '
                        f'"at most {NOTE_CAP} characters" (as in opus-sched-note2)',
            input='JSON with the source\'s public files (step order, last {} characters) and the public task '
                  'text'.format(WRITER_SOURCE_CHARS),
            note_cap=NOTE_CAP,attempts_max=WRITER_ATTEMPTS,
            rule='A reply that is not JSON {"note": ...}, is over the cap, or names a path the harness forbids is '
                 'recorded and asked again with the specific reason (what was wrong, the actual length, or the matched '
                 'text); at most this many replies. An empty note, no valid note, or any other writer failure (an '
                 'unknown request is never resent) ends the run before any position starts.',
            when='After the technical gate, before any position; the note, its query overlap and its markers are '
                 'locked first (NOTE_LOCK.json)'),
        note_content=dict(
            reading='On this task the useful content of a same-task note is how to read the task (who is a full '
                    'professor, who is currently enrolled, which countries were EU members on the reference date), '
                    'which is close to the answer itself. A pass is therefore read only as same-task reuse (one '
                    'attempt\'s way of solving this task helping later attempts at it), never as transfer to other tasks.',
            query_overlap=f'Descriptive only, locked with the note: how many of the source query\'s own lines (whitespace '
                          f'removed, prefixes and the task\'s SELECT line left out, at least {QUERY_LINE_MIN} characters) '
                          'the note repeats, and which SPARQL keywords it contains'),
        delivery=dict(header=DELIVERY_HEADER,
            rule='M: the whole note after the header, appended to the first Actor request only; it then stays in that '
                 'Actor\'s conversation as sent. N: nothing. Verifiers never get it, nor do the framework\'s memory '
                 'summaries (the injection hook serves Actor turns only).',
            client_summary='When an Actor\'s conversation reaches the client summary threshold, the summary request '
                           'reads the whole public conversation, the note included; afterwards the conversation keeps '
                           'the original task (without the note), the summary and the latest step. Each position\'s '
                           'summaries are reported.'),
        arms=dict(M='Note from the start',N='No notes'),
        layout=dict(pairs=PAIRS,positions=2*PAIRS,order='Frozen; odd pairs start N first, even pairs M first',
            actor_seconds=ACTOR_SECONDS,concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,
            verifier_per_position=True),
        counted=dict(
            graded_as_is='Every position that ends with known results gets its native score: the Actor declared '
                         'done, called stop, reached the time limit, or was ended by a Verifier step cut off at the cap, '
                         'a known-incomplete Luna reply, or a request too large to send (user rule 2026-11-04: the '
                         'native score decides; a position without a Verifier verdict is still graded)',
            pair='A pair takes part when both its positions have a native score. A position that ended with an unknown '
                 'Luna request (never graded, never resent) or never started leaves its pair out.'),
        primary=dict(comparison='M vs N, success (native score)',
            rule=f'At least {PAIRS_MIN} of {PAIRS} pairs take part. Only the pairs whose two scores differ decide: M '
                 f'succeeded and N failed (b) against N succeeded and M failed (c). Pass when the one-sided exact sign '
                 f'test gives p <= {ALPHA} (b of b+c disagreeing pairs; for example 5:0, 7:1, 9:2, 10:3, 12:4).',
            thresholds={str(d):threshold(d) for d in range(1,PAIRS+1)},
            no_room=f'If N failed fewer than {N_FAILURES_MIN} times in the pairs taking part, the rule cannot pass; '
                    'reported as too little room to judge, not as a failure',
            why='A note can only show its use where attempts without it fail; disagreeing pairs carry all the evidence, '
                'and with no true effect this rule passes at most 5% of the time'),
        descriptive=['success per arm and pair; Actor, Verifier and total tokens; position seconds, Actor seconds '
                     'without Verifier sessions, and seconds to the first Verifier check; verifier rounds, programs, '
                     'client summaries, Luna/Haiku HTTP (Haiku replies apart from counting requests); tokens per '
                     'success; how positions end',
                     f'full cost with the writer and the source attempt counted once ({SOURCE_TOKENS} tokens), and '
                     f'again with an average done attempt ({SOURCE_MEAN_TOKENS} tokens) as the source\'s cost',
                     'whether M was significantly worse (the same test the other way), CPA refusals, Luna stream timing'],
        adoption=dict(markers_max=MARKERS_MAX,integer_run_min=INTEGER_RUN_MIN,
            extraction='Integer markers first: each run of at least '
                       f'{INTEGER_RUN_MIN} integers in the note, matched as a set of standalone integers in one program; '
                       'then text markers: code spans and absolute paths of the note, matched with all whitespace '
                       f'removed and double quotes read as single; at most {MARKERS_MAX} in all. A marker the public task '
                       'text already contains is dropped.',
            effective=f'A marker is effective when at most {BASELINE_PRESENT_MAX} of the eight baseline attempts\' '
                      'public programs contain it (computed and locked when the note is accepted)',
            table=dict(adopted=f'Some effective marker in >= {share(ADOPTED_M_SHARE)} of the started M positions and '
                               f'<= {share(ADOPTED_N_SHARE)} of the started N positions',
                       not_adopted=f'At least {NOT_ADOPTED_MARKERS_MIN} effective markers, each in '
                                   f'<= {share(ADOPTED_N_SHARE)} of the started M positions',
                       cannot_tell='No effective marker',
                       unclear='Anything else'),
            caveat='Earlier attempts without notes already wrote most of the same query (graduation dates, distinct '
                   'student counts, the reference date), so few markers may be effective',
            when='Counted in public Actor programs only, after the run and before any score is read; the reviewer\'s '
                 'own comment is quoted beside the rule\'s result in the locked review'),
        interpretation=dict(
            passed='This same-task note made attempts at this task succeed more often (same-task reuse)',
            worse='The note made attempts at this task fail more often (the same test the other way, p <= 0.05); '
                  'this wording comes before every other but incomplete',
            no_room='N failed too seldom to judge',
            fail_adopted='Followed the note, but success did not rise clearly',
            fail_not_adopted='Did not follow the note',
            fail_unclear='Success did not rise clearly; cannot say whether the note was followed',
            incomplete='Too few pairs took part'),
        harness=dict(same_as='opus-hard-screen7 (opus_hard_screen_v7_20261104/cpa_refusal.py, imported unchanged)',
            change='Known interruptions are graded as is instead of ending unscored (user rule 2026-11-04)',
            verifier_cap=dict(output_cap=VERIFIER_OUTPUT_CAP,resamples=CAP_RESAMPLES),
            cpa_local_refusal=dict(status=rules.CPA_REFUSAL_STATUS,message_prefix=rules.CPA_REFUSAL_PREFIX,
                retry_after_waited_max_seconds=rules.CPA_RETRY_AFTER_MAX,attempts_max=rules.CPA_REFUSALS_PER_REQUEST+1),
            luna_unknown=dict(positions_max=UNKNOWN_POSITIONS_MAX,
                rule='Ends only its own position, unscored (risk retained, never resent); the third such position '
                     'stops the run'),
            luna_incomplete='A known-incomplete reply ends its own position (usage booked, never resent); graded as is',
            luna_stall_seconds=rules.CPA_STALL_SECONDS,
            luna_recovery=dict(per_position=rules.RECOVERIES_PER_POSITION,note=rules.RECOVERY_NOTE),
            actor_stop=dict(tool='stop',description=rules.STOP_DESCRIPTION,rule='Graded as is'),
            observation_trim=dict(keep_chars=rules.OBSERVATION_KEEP_CHARS,note=rules.OBSERVATION_NOTE),
            input_bound='A request still too large after trimming is never sent; it ends its own position, graded as is',
            account_quota='A 429 (an exhausted account) is booked rejected and stops the run, as before; the user '
                          'checks the CPA Plus quota before launch',
            technical_gate=dict(generation_cap=TECHNICAL_GENERATIONS,image=IMAGE)),
        limits=LIMITS,work_seconds=WORK_SECONDS,cleanup_seconds=CLEANUP_SECONDS,
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),container_memory_limit_mib=2048,
        resource_acceptance=dict(path=str(RESOURCE_ACCEPTANCE),note='Same 6 GiB / four-position runtime as opus-hard-screen7'),
        precedents=[str(x) for x in PRECEDENTS],
        historical_unknowns=dict(ids=HISTORICAL_UNKNOWN_IDS,state='unknown_released',risk_retained=True),
        follows=dict(package=PREDECESSOR.name,run_id='opus-sched-note2',
            changes=['Task sparql-university at its own 900 s limit; sixteen pairs instead of eight',
                     'Primary judgment on success (sign test on disagreeing pairs) with a no-room rule; tokens and '
                     'time only described',
                     'Known interruptions graded as is (user rule 2026-11-04)',
                     'Source from eight done attempts at this task by the unchanged rule; eight-attempt baseline',
                     'The scheduler parameter check replaced by a descriptive count of the source query\'s lines in the '
                     'note; seconds to the first Verifier check reported',
                     'No token or time judgment and no robustness check (nothing ends unscored except unknowns)',
                     'New run identity and seed']),
        limitations=['One task, one source attempt, one note; no generalization to other tasks',
                     'The note is same-task and close to the answer; a pass is same-task reuse',
                     'The task and source were chosen knowing earlier results (the source scored correct); the source '
                     'rule itself uses public records only',
                     'In real parallel practice the Verifier also accepted wrong attempts, so a shared note could be '
                     'wrong; here it comes from one that scored correct',
                     'If N succeeds about 3 times in 4 as in opus-hard-screen7, N fails about 4 times in 16 and the '
                     'rule may report too little room',
                     'Earlier screen results are reported beside this run, never pooled'],
        no_live=True,no_automatic_additions=True,no_scientific_replay=True,provider_seed_sent=False,
        authorization='User 2026-11-05: prepare the proposed next round, sparql-university notes vs no notes on success '
                      '("按这个准备"); offline preparation only, launch needs a separate approval')

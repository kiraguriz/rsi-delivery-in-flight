"""Step 2 at Luna medium: does a same-task note help, on tune-mjcf (time to the first check) and on the scheduler (success)?

The design follows the 11/07 diagnosis (session "Luna实验瓶颈诊断与改进方案") after the low/medium re-screen: medium effort
(its reasoning tokens are 2.3% of output, so this is Luna with reasoning nearly off), tune-mjcf as the main task because
it is the only one whose experience window passed 300 s, the scheduler second because its failures are give-ups, an
encouragement-only arm E on the scheduler, the native score decides, time is the first check, grading one at a time and
twice. The rule is in LOCK.json, committed before the first model request.

New run output goes to OUT_ROOT, never under terminal-bench-v1: that tree is read-only here (its lock file is flocked, the
VM's Docker context lives there, task folders and the re-screen's public records are read).
"""
from pathlib import Path
import hashlib
import json
import math
import os
import re
import statistics
import tomllib

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
OUT_ROOT=Path('/Volumes/Apple/ResearchRuntime/medium-note-v1')
SCREEN_ROOT=Path('/Volumes/Apple/ResearchRuntime/effort-screen-v1')
SCREEN_ATTEMPTS=('opus-effort-screen1','opus-effort-screen2','opus-effort-screen3')
ATTEMPT=int(os.environ.get('NOTE_ATTEMPT','1'))
RUN_ID=f'opus-medium-note{ATTEMPT}'
OUTPUT=OUT_ROOT/RUN_ID
ADMISSION_ROOT=OUT_ROOT/(RUN_ID+'-admission')
EFFORT='medium'
WRITER_EFFORT='high'
SCHED='llm-inference-batching-scheduler'
MJCF='tune-mjcf'
SHORT={SCHED:'sched',MJCF:'mjcf'}
TASK_DIRS={SCHED:BASE/'nonsecurity-screen2/tasks'/SCHED,MJCF:BASE/'tb2-screen15-preparation/tasks'/MJCF}
TASKS=(SCHED,MJCF)

# ---- the notes' sources: one earlier attempt at each task, chosen by public records only -------------------------------
# Rule (opus-sched-note2's, at this effort): among the re-screen's medium positions at the task whose Actor ended "done"
# (it declared done and its Verifier accepted), the one with the fewest total tokens. Each task has exactly one such
# position, so the rule picks it; both happen to have scored correct (known from the re-screen report).
SOURCES={SCHED:('opus-effort-screen3',SCHED+'-medium-4'),MJCF:('opus-effort-screen3',MJCF+'-medium-4')}
SOURCE_FILES=('program.sh','program.py','trace.txt','trace_meta.json')
PROGRAM_FILES=('program.sh','program.py')
WRITER_SOURCE_CHARS=60000
NOTE_CAP=1500
WRITER_ATTEMPTS=3
DELIVERY_HEADER=('PEER NOTE (another agent wrote this from the public record of its own earlier attempt at this same '
                 'task; verify before relying on it):')
# The encouragement-only arm (new hypothesis, added after reading how the re-screen's failures ended): the same header,
# no task content.
ENCOURAGEMENT=('The other agent shared no details beyond this: the task can be finished within its time limit. Do not stop '
               'early; keep working and try substantially different approaches until at least 80% of your time is used.')

# ---- adoption markers (opus-sparql-note1's rules), baseline = the re-screen's other attempts at the same task ----------
MARKERS_MAX=12
INTEGER_RUN_MIN=3
BASELINE_PRESENT_MAX=1
ADOPTED_M_SHARE=.6
ADOPTED_N_SHARE=.15
NOT_ADOPTED_MARKERS_MIN=2

# ---- layout ----------------------------------------------------------------------------------------------------------
PAIRS_STAGE1=8
PAIRS_STAGE2=8          # the scheduler only, and only when the gate says so
TRIPLET_ORDERS=(('N','M','E'),('M','E','N'),('E','N','M'))
POSITION=re.compile(r'^(?P<short>sched|mjcf)-p(?P<pair>\d+)-(?P<arm>[NME])(?:-r(?P<retry>\d+))?$')
WORKERS=4
STAGGER_SECONDS=40
VM_CPUS=8
VM_GIB=8
MIN_FREE_GIB=20
START_MIN_AVAILABLE_MIB=2600
ACTOR_OVERRUN_SECONDS=600
GRADE_WINDOW_SECONDS=600
GRADES_PER_CANDIDATE=2
ARCHIVE_SECONDS=1200
# ---- unchanged setup (opus-persist1's stop refusal, as in the re-screen) ---------------------------------------------
STOP_REFUSAL_FRACTION=.5
STOP_REFUSALS_MAX=5
STOP_REFUSAL_NOTE=('[Harness note] Your stop call was refused and discarded: about {elapsed} s of this attempt\'s {limit} s '
    'have been used, so most of the time is still available. Keep working on what remains unmet. Reply now with exactly one '
    'tool call: `program` to continue, trying a substantially different approach if the last ones did not work, or `done` '
    'to hand the candidate to the existing checks and independent verification.')
SWAP_HARD_SAMPLES=12
GUEST_AVAILABLE_FLOOR_BYTES=512*1024**2
# ---- limits: no Luna ceiling (user 2026-11-07: "不需要给 Luna 设预算上限。当做无限"); Haiku keeps its $100 ceiling ------
# 56 positions at about $0.012 Luna and $0.065 Haiku each (the re-screen's medium rate), two writer replies at high,
# plus in-flight reservations. The clock covers the worst case with room: 56 positions of up to ~40 min, four at once.
LIMITS=dict(budget_usd=15.,max_requests=8000,max_tokens=150_000_000)
WORK_SECONDS=10*3600
CLEANUP_SECONDS=1800
FINAL_MARGIN_SECONDS=900
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110702
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
UNKNOWN_POSITIONS_MAX=2
DOCKER_POSITIONS_MAX=2
TECHNICAL_GENERATIONS=6
EFFORT_GATE=('effort-gate-medium',)
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'

# ---- the grader's reverse check (zero model, before the first model request) ----------------------------------------
# Each candidate must get native reward exactly 0; anything else stops the run before any model request.
REVERSE={
    MJCF:{'empty':'true','reference_copy':'cp /app/model_ref.xml /app/model.xml && test -s /app/model.xml'},
    SCHED:{'empty':'true','baseline_plan':'cd /app/task_file && python3 scripts/baseline_packer.py '
           '&& test -s output_data/plan_b1.jsonl && test -s output_data/plan_b2.jsonl'},
}

# ---- the pre-registered judgments ------------------------------------------------------------------------------------
ALPHA=.05
SCHED_PAIRS_MIN=12
SCHED_N_FAILURES_MIN=5
GATE_MIN_SCORED=6
MJCF_PAIRS_MIN=6
MJCF_RATIO_MAX=.5
MJCF_EARLIER_SHARE=.75
MJCF_SUCCESS_SLACK=1
E_CONTENT_GAP=3
E_PERSISTENCE_GAP=1

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def seed_label(position):
    return int(hashlib.sha256(f'{SEED}/{position}'.encode()).hexdigest()[:8],16)

def row_of(name,pair,arm,stage,retry=None):
    base=f'{SHORT[name]}-p{pair}-{arm}'
    label=base if retry is None else f'{base}-r{retry}'
    return dict(id=label,base=base,task=name,pair=pair,arm=arm,stage=stage,effort=EFFORT,seed_label=seed_label(label))

def stage1():
    """Frozen order: scheduler triplet i (arm order rotates), then tune-mjcf pair i (N first on odd pairs)."""
    rows=[]
    for i in range(1,PAIRS_STAGE1+1):
        rows+=[row_of(SCHED,i,a,1) for a in TRIPLET_ORDERS[(i-1)%3]]
        rows+=[row_of(MJCF,i,a,1) for a in (('N','M') if i%2 else ('M','N'))]
    return rows

def stage2():
    return [row_of(SCHED,i,a,2) for i in range(PAIRS_STAGE1+1,PAIRS_STAGE1+PAIRS_STAGE2+1)
            for a in (('N','M') if i%2 else ('M','N'))]

def positions():
    return stage1()+stage2()

def split(position):
    """(task, pair, arm) of a position of this run, else (None, None, None)."""
    m=POSITION.match(str(position))
    if not m:
        return None,None,None
    name={v:k for k,v in SHORT.items()}[m['short']]
    return name,int(m['pair']),m['arm']

def effort_of(position):
    """Every run position and the gate run at medium; the two writer requests run at high (the writer is unchanged)."""
    position=str(position)
    if position in EFFORT_GATE or split(position)[0] is not None:
        return EFFORT
    if position.startswith('writer-') and position[len('writer-'):] in SHORT.values():
        return WRITER_EFFORT
    return None

def task(name):
    if name not in TASK_DIRS:
        raise ValueError('Not a task of this run: '+str(name))
    folder=TASK_DIRS[name]
    meta=tomllib.loads((folder/'task.toml').read_text())
    seconds=int(meta['agent']['timeout_sec'])
    if seconds!=meta['verifier']['timeout_sec'] or meta['environment'].get('cpus')!=1 or meta['environment']['memory']!='2G':
        raise ValueError('Task limits are not what this run assumes: '+name)
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=seconds)

def limit_of(position):
    name=split(position)[0]
    return None if name is None else task(name)['actor_seconds']

def needed_seconds(name):
    return task(name)['actor_seconds']+ACTOR_OVERRUN_SECONDS+GRADES_PER_CANDIDATE*GRADE_WINDOW_SECONDS

# ---- attempts: what earlier attempts of this run started, and what reached its own end --------------------------------
def attempts_before():
    return [OUT_ROOT/f'opus-medium-note{n}' for n in range(1,ATTEMPT)]

def state_of(folder):
    if (folder/'RESULT.json').exists():
        return 'scored'
    if any((folder/(n+'.json')).exists() for n in ('INTERRUPTED_UNKNOWN','INTERRUPTED_DOCKER','GRADE_FAILED')):
        return 'ended_unscored'
    return 'cut_off'

def instances(roots):
    """{base id: [(attempt root, folder, state)]} over started positions of the given attempt roots."""
    out={}
    for root in roots:
        folder_root=root/'positions'
        for folder in sorted(folder_root.glob('*')) if folder_root.is_dir() else []:
            m=POSITION.match(folder.name)
            if not m or not (folder/'START.json').exists():
                continue
            base=folder.name.split('-r')[0]
            out.setdefault(base,[]).append((root,folder,state_of(folder)))
    return out

def final_folder(found):
    """The instance that reached its own end (scored or ended unscored), else None."""
    ended=[f for _,f,s in found if s!='cut_off']
    return ended[-1] if ended else None

def earlier_gate():
    for root in attempts_before():
        if (root/'GATE.json').exists():
            return read(root/'GATE.json')
    return None

def remaining(gate=None):
    """This attempt's rows: planned rows no earlier attempt started (stage 2 only once the gate said continue), and a
    replacement (same pair and arm, id suffix -r<attempt>) for each one a run-level stop cut off. Reads no score."""
    gate=gate if gate is not None else earlier_gate()
    planned=stage1()+(stage2() if gate and gate.get('decision')=='continue' else [])
    found=instances(attempts_before())
    rows=[]
    for r in planned:
        if r['base'] not in found:
            rows.append(r)
        elif final_folder(found[r['base']]) is None:
            rows.append(row_of(r['task'],r['pair'],r['arm'],r['stage'],retry=ATTEMPT))
    return rows

def gate_decision(rewards):
    """rewards: the native rewards (None when unscored) of the eight stage-1 scheduler N positions, all ended."""
    scored=[x for x in rewards if x is not None]
    wins=sum(x==1 for x in scored)
    if len(scored)<GATE_MIN_SCORED:
        decision='incomplete'
    elif wins in (0,len(scored)):
        decision='not_medium'
    else:
        decision='continue'
    return dict(decision=decision,scored=len(scored),successes=wins)

# ---- statistics -------------------------------------------------------------------------------------------------------
def sign_p(better,worse):
    d=better+worse
    if d==0:return 1.
    return sum(math.comb(d,k) for k in range(better,d+1))/2**d

def threshold(disagreeing):
    return next((b for b in range(disagreeing+1) if sign_p(b,disagreeing-b)<=ALPHA+1e-12),None)

def judge_sched(pairs):
    """pairs: [(n_reward, m_reward)] for pairs whose two positions both have a native score."""
    b=sum(m==1 and n==0 for n,m in pairs)
    c=sum(n==1 and m==0 for n,m in pairs)
    n_fail=sum(n==0 for n,_ in pairs)
    worse=sign_p(c,b)<=ALPHA
    if len(pairs)<SCHED_PAIRS_MIN:
        verdict='incomplete'
    elif worse:
        verdict='worse'
    elif n_fail<SCHED_N_FAILURES_MIN:
        verdict='no_room'
    else:
        verdict='pass' if sign_p(b,c)<=ALPHA else 'fail'
    return dict(verdict=verdict,pairs=len(pairs),m_only=b,n_only=c,n_failures=n_fail,p=sign_p(b,c),p_worse=sign_p(c,b))

def judge_e(triplets,primary):
    """triplets: [(n, m, e)] native rewards where all three are scored. Read only when the scheduler primary passed."""
    m=sum(t[1]==1 for t in triplets); e=sum(t[2]==1 for t in triplets); n=sum(t[0]==1 for t in triplets)
    e_only=sum(t[2]==1 and t[0]==0 for t in triplets); n_only=sum(t[0]==1 and t[2]==0 for t in triplets)
    if primary!='pass':
        reading='not_read'
    elif m-e>=E_CONTENT_GAP:
        reading='content'
    elif abs(m-e)<=E_PERSISTENCE_GAP:
        reading='persistence'
    else:
        reading='unclear'
    return dict(triplets=len(triplets),successes=dict(N=n,M=m,E=e),e_vs_n=dict(e_only=e_only,n_only=n_only,p=sign_p(e_only,n_only)),
                reading=reading)

def judge_mjcf(pairs,limit):
    """pairs: [dict(n_check, m_check, n_reward, m_reward)] for pairs whose two positions both have a native score; a check
    time of None (never asked for a check) counts as the task's limit."""
    k=len(pairs)
    n=[x['n_check'] if x['n_check'] is not None else limit for x in pairs]
    m=[x['m_check'] if x['m_check'] is not None else limit for x in pairs]
    earlier=sum(a<b for a,b in zip(m,n))
    ratio=statistics.median(m)/statistics.median(n) if k else None
    ok=dict(pairs=k>=MJCF_PAIRS_MIN,ratio=ratio is not None and ratio<=MJCF_RATIO_MAX+1e-12,
            earlier=k>0 and earlier>=math.ceil(MJCF_EARLIER_SHARE*k),
            success=sum(x['m_reward']==1 for x in pairs)>=sum(x['n_reward']==1 for x in pairs)-MJCF_SUCCESS_SLACK)
    verdict='incomplete' if not ok['pairs'] else 'pass' if all(ok.values()) else 'fail'
    return dict(verdict=verdict,pairs=k,median_m=statistics.median(m) if k else None,median_n=statistics.median(n) if k else None,
                ratio=ratio,m_earlier=earlier,earlier_needed=math.ceil(MJCF_EARLIER_SHARE*k) if k else None,
                successes=dict(N=sum(x['n_reward']==1 for x in pairs),M=sum(x['m_reward']==1 for x in pairs)),conditions=ok)

def lock():
    return dict(schema='opus-medium-note/1-lock',written_before_any_model_request=True,
        question='At Luna medium, does a same-task note from a peer\'s successful attempt make tune-mjcf\'s Actor reach its first '
                 'check sooner, and make the scheduler succeed more often? Is the scheduler effect only persistence (arm E)?',
        approved_by='The user, 2026-11-07, in this thread: "基于 [Luna实验瓶颈诊断与改进方案]，开始执行接下来的步骤" (execute the '
                    'next steps of the diagnosis: step 2 at medium on tune-mjcf and the scheduler, with arm E)',
        design_from='The diagnosis session\'s 11/07 recommendations after the re-screen: medium; tune-mjcf main (only window over '
                    '300 s), scheduler second (give-up failures); no separate confirmation run (8 pairs then the gate); time = '
                    'first check, success = native score; four at once, grading one at a time and twice; an encouragement-only '
                    'arm; the stop refusal unchanged',
        effort=dict(actor=EFFORT,writer=WRITER_EFFORT,checker='claude-haiku-5-5 at high',
            reading='At medium the re-screen\'s reasoning tokens were 2.3% of output (high 43-46%): this is Luna with reasoning '
                    'nearly off; results speak for that setting only'),
        tasks={SCHED:dict(limit_seconds=1800,medium_rescreen='1/4',high='24/24',failures='3 gave up after 700-1,000 s'),
               MJCF:dict(limit_seconds=900,medium_rescreen='3/4',high='17/20',failures='1 gave up; 2 successes ran to the limit unverified')},
        sources={k:dict(run=v[0],position=v[1],rule='Among the re-screen\'s medium positions at this task whose Actor ended done '
                 '(declared done, Verifier accepted), the fewest total tokens; exactly one per task. Known before: it scored correct.')
                 for k,v in SOURCES.items()},
        writer=dict(model='gpt-6-luna',effort=WRITER_EFFORT,prompt='opus-sparql-note1\'s writer unchanged (opus_transfer_live WRITER_SYSTEM, '
                    f'cap {NOTE_CAP} characters, at most {WRITER_ATTEMPTS} replies per note)',
                    input=f'The source\'s public programs and traces in step order (last {WRITER_SOURCE_CHARS} characters) and the task text',
                    failure='No valid note for either task ends the run before any position'),
        arms=dict(N='Nothing added',M='DELIVERY_HEADER and the task\'s locked note on the first Actor request',
                  E='DELIVERY_HEADER and the fixed ENCOURAGEMENT text on the first Actor request (scheduler stage 1 only)'),
        delivery_header=DELIVERY_HEADER,encouragement=ENCOURAGEMENT,
        layout=dict(stage1=f'{PAIRS_STAGE1} scheduler triplets (N, M, E; arm order rotates) and {PAIRS_STAGE1} tune-mjcf pairs (N, M), '
                           'interleaved in a frozen order',
                    stage2=f'{PAIRS_STAGE2} more scheduler pairs (N, M) only if the gate says continue',
                    positions=dict(stage1=len(stage1()),stage2=len(stage2())),
                    concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),
                    grading='One grading at a time across the run; each candidate graded twice in a row in its container; the '
                            'first is the native score, the second is reported beside it'),
        gate=dict(when='When all eight stage-1 scheduler N positions have reached their own end; computed by the program',
                  rule=f'Fewer than {GATE_MIN_SCORED} of them scored: incomplete, no stage 2. All scored ones failed or all '
                       'succeeded: this effort is not medium for this task; no stage 2 and no scheduler judgment. Otherwise run '
                       'stage 2.'),
        primary={
            MJCF:dict(metric='Seconds from the position\'s start to its first Verifier check; never asked for one = the 900 s limit',
                pairs='Pairs whose two positions both have a native score',
                rule=f'Pass when at least {MJCF_PAIRS_MIN} pairs take part, median(M)/median(N) <= {MJCF_RATIO_MAX}, M is earlier '
                     f'in at least {MJCF_EARLIER_SHARE:.0%} of the pairs (rounded up), and M\'s native successes are at least N\'s '
                     f'minus {MJCF_SUCCESS_SLACK} (the grader is unseeded and timed: Codex p3-N\'s same file scored 1 then 0)'),
            SCHED:dict(metric='Native success',
                pairs='N/M pairs of both stages whose two positions both have a native score',
                rule=f'At least {SCHED_PAIRS_MIN} pairs take part; one-sided exact sign test on disagreeing pairs, pass at '
                     f'p <= {ALPHA}; fewer than {SCHED_N_FAILURES_MIN} N failures = too little room; M significantly worse '
                     '(same test reversed) is reported first',
                thresholds={str(d):threshold(d) for d in range(1,17)})},
        arm_e=dict(status='New hypothesis, added after reading how the re-screen\'s failures ended',
            read=f'Only if the scheduler passes, on the stage-1 triplets where all three are scored: M minus E successes >= '
                 f'{E_CONTENT_GAP} = the content helped; |M minus E| <= {E_PERSISTENCE_GAP} = mostly persistence; otherwise unclear. '
                 'E vs N (sign test) is reported beside it'),
        step_3=f'Only tune-mjcf can carry the timing step; it is prepared only if tune-mjcf passes here',
        reverse_check=dict(rule='Before the first model request, each candidate below is graded natively in a fresh container of '
                                'the task\'s image and must get reward exactly 0; anything else stops the run',candidates=REVERSE),
        adoption=dict(rule='opus-sparql-note1\'s markers and table per task, baseline = the re-screen\'s other seven attempts at the '
                           'task; counted in public Actor programs after the run and before any score is read',
                      table=dict(adopted_m_share=ADOPTED_M_SHARE,adopted_n_share=ADOPTED_N_SHARE,
                                 not_adopted_markers_min=NOT_ADOPTED_MARKERS_MIN,baseline_present_max=BASELINE_PRESENT_MAX)),
        counted=dict(graded_as_is='Every position that ends with known results is graded: done, stop, time limit, a Verifier step '
                                  'cut off at the cap, a known-incomplete reply, a request too large to send (user rule 2026-11-04)',
                     unscored='An unknown Luna request, a Docker failure on its own container or a failed grader ends a position '
                              'unscored; its pair (triplet) is left out of that comparison',
                     replacements='A position cut off by a run-level stop (pressure, Plus quota, clock) is replaced in the next '
                                  'attempt by a position with the same task, pair and arm; every start stays reported'),
        unchanged=dict(stop_refusal=f'Stop refused before half the task\'s own limit, at most {STOP_REFUSALS_MAX} per position',
                       harness='opus-effort-screen\'s client, stop tool, recovery once, observation trimming, Verifier cap 32,000'),
        reported_beside=['Second grading of every candidate and its agreement with the first',
                         'Tokens (Actor, Verifier), seconds, stops and refusals, Verifier verdicts per arm',
                         'Whether the note repeats numbers from the source\'s programs (answer reuse), locked with the note',
                         'Same-task notes are close to the answer: a pass is same-task reuse, never transfer'],
        limits=LIMITS,work_seconds=WORK_SECONDS,ceilings='No Luna ceiling (user 2026-11-07, after opus-medium-note1 started with the old $20 profile loaded); Haiku $100',
        seed=SEED,provider_seed_sent=False,no_push=True,no_live=True)

"""Step 3 at Luna medium on the scheduler: how much is a peer's concrete note worth when it arrives late?

opus-sched-concrete1 (11/07) showed the note is useful: given at the start, M 24/24 against N 10/24 (14:0, p = 0.00006). Here
the SAME locked note (byte for byte, no writer request) reaches the Actor at 0 s, 300 s or 600 s after its position starts,
or never. A position that has already ended before its delivery time never gets it and is counted as it ended (intention to
treat). The user said "写第 3 步运行包". Rules are in LOCK.json, committed before the first model request; launch needs the
user's separate go-ahead. Never pooled with the earlier runs.
"""
from pathlib import Path
import hashlib
import json
import math
import os
import re
import tomllib

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
OUT_ROOT=Path('/Volumes/Apple/ResearchRuntime/sched-timing-v1')
ATTEMPT=int(os.environ.get('TIMING_ATTEMPT','1'))
RUN_ID=f'opus-sched-timing{ATTEMPT}'
OUTPUT=OUT_ROOT/RUN_ID
ADMISSION_ROOT=OUT_ROOT/(RUN_ID+'-admission')
EFFORT='medium'
SCHED='llm-inference-batching-scheduler'
SHORT={SCHED:'sched'}
TASK_DIRS={SCHED:BASE/'nonsecurity-screen2/tasks'/SCHED}
TASKS=(SCHED,)

# ---- the note: opus-sched-concrete1's locked note, unchanged ----------------------------------------------------------
NOTE_RUN=Path('/Volumes/Apple/ResearchRuntime/sched-concrete-v1/opus-sched-concrete1')
NOTE_FILE_SHA256='7cf03302088473938e351584b9a125b5437e973c549f3e48ebf63c32f0911901'
NOTE_TEXT_SHA256='1a6d802406f6ca7e910a955524dd9e155f1712c229d10e5f414969b1cb387315'
NOTE_MARKER=[64,128,192,256,320,640,1344,2048]
DELIVERY_HEADER=('PEER NOTE (another agent wrote this from the public record of its own earlier attempt at this same '
                 'task; verify before relying on it):')

# ---- arms and layout --------------------------------------------------------------------------------------------------
DELAYS={'D0':0,'D300':300,'D600':600}
ARMS=('D0','D300','D600','N')
ORDERS=(('D0','D300','D600','N'),('D300','D600','N','D0'),('D600','N','D0','D300'),('N','D0','D300','D600'))
BLOCKS=40
POSITION=re.compile(r'^sched-b(?P<block>\d+)-(?P<arm>D0|D300|D600|N)(?:-r(?P<retry>\d+))?$')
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
STOP_REFUSAL_FRACTION=.5
STOP_REFUSALS_MAX=5
STOP_REFUSAL_NOTE=('[Harness note] Your stop call was refused and discarded: about {elapsed} s of this attempt\'s {limit} s '
    'have been used, so most of the time is still available. Keep working on what remains unmet. Reply now with exactly one '
    'tool call: `program` to continue, trying a substantially different approach if the last ones did not work, or `done` '
    'to hand the candidate to the existing checks and independent verification.')
SWAP_HARD_SAMPLES=12
GUEST_AVAILABLE_FLOOR_BYTES=512*1024**2
# ---- limits: no Luna ceiling (user 2026-11-07), Haiku $100. 160 positions at opus-sched-concrete1's rates (Luna ~$0.01-0.03,
# Haiku ~$0.03 each) and in-flight reservations; the clock covers about twice the expected 5-5.5 h.
# 40 blocks, not 24: at D600 near 75% the two comparisons pass about 80% and 95% of the time (24 blocks: 52% and 57%).
LIMITS=dict(budget_usd=30.,max_requests=25000,max_tokens=400_000_000)
WORK_SECONDS=12*3600
CLEANUP_SECONDS=1800
FINAL_MARGIN_SECONDS=900
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110704
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
UNKNOWN_POSITIONS_MAX=2
DOCKER_POSITIONS_MAX=2
TECHNICAL_GENERATIONS=6
EFFORT_GATE=('effort-gate-medium',)
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
REVERSE={SCHED:{'empty':'true','baseline_plan':'cd /app/task_file && python3 scripts/baseline_packer.py '
                '&& test -s output_data/plan_b1.jsonl && test -s output_data/plan_b2.jsonl'}}

# ---- the pre-registered judgments ---------------------------------------------------------------------------------------
ALPHA=.05
BLOCKS_MIN=30
N_FAILURES_MIN=5
COMPARISONS={'late_still_helps':('D600','N'),'lateness_costs':('D0','D600')}

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def seed_label(position):
    return int(hashlib.sha256(f'{SEED}/{position}'.encode()).hexdigest()[:8],16)

def row_of(block,arm,retry=None):
    base=f'sched-b{block}-{arm}'
    label=base if retry is None else f'{base}-r{retry}'
    return dict(id=label,base=base,task=SCHED,block=block,pair=block,arm=arm,delay=DELAYS.get(arm),effort=EFFORT,
                seed_label=seed_label(label))

def positions():
    """Frozen order: block i runs its four arms in a rotating (Latin square) order."""
    return [row_of(i,a) for i in range(1,BLOCKS+1) for a in ORDERS[(i-1)%4]]

def split(position):
    m=POSITION.match(str(position))
    return (None,None,None) if not m else (SCHED,int(m['block']),m['arm'])

def effort_of(position):
    position=str(position)
    return EFFORT if position in EFFORT_GATE or split(position)[0] is not None else None

def task(name):
    if name not in TASK_DIRS:
        raise ValueError('Not a task of this run: '+str(name))
    folder=TASK_DIRS[name]
    meta=tomllib.loads((folder/'task.toml').read_text())
    seconds=int(meta['agent']['timeout_sec'])
    if seconds!=1800 or meta['verifier']['timeout_sec']!=1800 or meta['environment'].get('cpus')!=1 or meta['environment']['memory']!='2G':
        raise ValueError('Task limits are not what this run assumes: '+name)
    return dict(task=name,dir=str(folder),metadata=meta,image=meta['environment']['docker_image'],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=seconds)

def limit_of(position):
    return None if split(position)[0] is None else task(SCHED)['actor_seconds']

def needed_seconds(name):
    return task(name)['actor_seconds']+ACTOR_OVERRUN_SECONDS+GRADES_PER_CANDIDATE*GRADE_WINDOW_SECONDS

def attempts_before():
    return [OUT_ROOT/f'opus-sched-timing{n}' for n in range(1,ATTEMPT)]

def state_of(folder):
    if (folder/'RESULT.json').exists():
        return 'scored'
    if any((folder/(n+'.json')).exists() for n in ('INTERRUPTED_UNKNOWN','INTERRUPTED_DOCKER','GRADE_FAILED')):
        return 'ended_unscored'
    return 'cut_off'

def instances(roots):
    out={}
    for root in roots:
        folder_root=root/'positions'
        for folder in sorted(folder_root.glob('*')) if folder_root.is_dir() else []:
            if not POSITION.match(folder.name) or not (folder/'START.json').exists():
                continue
            out.setdefault(folder.name.split('-r')[0],[]).append((root,folder,state_of(folder)))
    return out

def final_folder(found):
    ended=[f for _,f,s in found if s!='cut_off']
    return ended[-1] if ended else None

def remaining():
    found=instances(attempts_before())
    rows=[]
    for r in positions():
        if r['base'] not in found:
            rows.append(r)
        elif final_folder(found[r['base']]) is None:
            rows.append(row_of(r['block'],r['arm'],retry=ATTEMPT))
    return rows

# ---- statistics -------------------------------------------------------------------------------------------------------
def sign_p(better,worse):
    d=better+worse
    if d==0:return 1.
    return sum(math.comb(d,k) for k in range(better,d+1))/2**d

def compare(pairs):
    """pairs: [(a_reward, b_reward)] for blocks where both are scored; a is the arm expected to do better."""
    a_only=sum(a==1 and b==0 for a,b in pairs); b_only=sum(b==1 and a==0 for a,b in pairs)
    return dict(blocks=len(pairs),a_only=a_only,b_only=b_only,p=sign_p(a_only,b_only),p_reverse=sign_p(b_only,a_only),
                successes=dict(a=sum(a==1 for a,_ in pairs),b=sum(b==1 for _,b in pairs)))

def judge(by_comparison):
    """by_comparison: {name: [(a_reward, b_reward)]}. Holm at ALPHA over the two primary comparisons."""
    out={k:compare(v) for k,v in by_comparison.items()}
    for k,v in out.items():
        v['complete']=v['blocks']>=BLOCKS_MIN
    late=out['late_still_helps']
    late['room']=sum(b==0 for _,b in by_comparison['late_still_helps'])>=N_FAILURES_MIN
    ranked=sorted(out,key=lambda k:out[k]['p'])
    stop=False
    for i,k in enumerate(ranked):
        level=ALPHA/(len(ranked)-i)
        v=out[k]; v['holm_level']=level
        ok=(not stop) and v['complete'] and v['p']<=level+1e-12 and (k!='late_still_helps' or v['room'])
        v['passed']=ok
        if not ok:
            stop=True
    for k,v in out.items():
        v['verdict']=('incomplete' if not v['complete'] else 'passed' if v['passed']
                      else 'no_room' if k=='late_still_helps' and not v['room'] else 'not_passed')
    a,b=out['late_still_helps']['passed'],out['lateness_costs']['passed']
    reading=('late_helps_but_costs' if a and b else 'late_nearly_as_good' if a else 'late_loses_most' if b else 'unclear')
    if not all(v['complete'] for v in out.values()):
        reading='incomplete'
    return dict(comparisons=out,reading=reading)

def power(blocks,p_a,p_b,level=ALPHA):
    pa,pb=p_a*(1-p_b),p_b*(1-p_a); pt=1-pa-pb; total=0.
    for x in range(blocks+1):
        for y in range(blocks+1-x):
            t=blocks-x-y
            if sign_p(x,y)<=level:
                total+=math.factorial(blocks)/(math.factorial(x)*math.factorial(y)*math.factorial(t))*pa**x*pb**y*pt**t
    return total

READINGS={
    'late_helps_but_costs':'A note that arrives at 600 s still raises success clearly, and arriving at 600 s instead of 0 s clearly lowers it: timing matters, and late sharing is still worth something',
    'late_nearly_as_good':'A note at 600 s still raises success clearly, and 600 s against 0 s shows no clear loss: on this task late sharing keeps most of the value (time and tokens reported beside)',
    'late_loses_most':'Arriving at 600 s instead of 0 s clearly lowers success and a 600 s note does not clearly beat no note: late sharing loses most of the value here',
    'unclear':'Neither comparison passes: cannot say how much lateness costs on this task',
    'incomplete':'Too few blocks took part in a comparison'}

def lock():
    return dict(schema='opus-sched-timing/1-lock',written_before_any_model_request=True,
        question='At Luna medium on llm-inference-batching-scheduler, how much is the same concrete same-task note worth when it '
                 'reaches the Actor at 0 s, 300 s or 600 s after its position starts, against never?',
        approved_by='The user, 2026-11-07, in this thread: "写第 3 步运行包"; launch needs the user\'s separate go-ahead',
        why='opus-sched-concrete1: the note given at the start took the task from 10/24 to 24/24 (14:0, p = 0.00006); this is '
            'the thesis\'s other half, whether experience still helps a task already under way',
        note=dict(source=str(NOTE_RUN/'notes/sched/NOTE.json'),file_sha256=NOTE_FILE_SHA256,text_sha256=NOTE_TEXT_SHA256,
                  rule='opus-sched-concrete1\'s locked note, copied byte for byte; no writer request in this run'),
        reading_of_the_note='Same-task answer reuse (the source\'s exact settings); the timing curve is the value of a peer\'s '
                            'concrete answer by its arrival time, never transfer',
        arms=dict(D0='Note on the first Actor request (as M in opus-sched-concrete1)',
                  D300='Note appended to the first Actor request sent 300 s or more after the position started',
                  D600='Same at 600 s',N='Nothing'),
        delivery=dict(header=DELIVERY_HEADER,clock='From the position\'s start (START.json epoch)',
                      where='Appended after DELIVERY_HEADER to that request\'s user text (the last program\'s observation); it '
                            'then stays in the Actor\'s conversation',
                      ended_before='A position that ends before its delivery time never gets the note and is counted as it '
                                   'ended (intention to treat); how many did is reported per arm'),
        layout=dict(blocks=BLOCKS,positions=len(positions()),orders=[list(o) for o in ORDERS],
                    order='Block i runs its four arms in the rotating order ORDERS[(i-1) % 4]',
                    concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB),
                    grading='One grading at a time; each candidate graded twice in a row; the first is the native score'),
        primary=dict(metric='Native success',blocks='Blocks whose two compared positions both have a native score',
            late_still_helps='D600 against N: one-sided exact sign test on disagreeing blocks; at least '
                             f'{BLOCKS_MIN} blocks; needs at least {N_FAILURES_MIN} N failures among them (else too little room)',
            lateness_costs=f'D0 against D600: one-sided exact sign test on disagreeing blocks; at least {BLOCKS_MIN} blocks',
            multiplicity=f'Holm at {ALPHA}: the smaller p must be <= {ALPHA/2}, then the other <= {ALPHA}; once one fails, the '
                         'rest fail',
            readings=READINGS),
        planning='If D0 is about 100% and N about 42% as in opus-sched-concrete1 and D600 lands near 75%, the late comparison '
                 f'passes about {power(BLOCKS,.75,.42,ALPHA/2):.0%} (at {ALPHA/2}) to {power(BLOCKS,.75,.42):.0%} (at {ALPHA}) of the '
                 f'time and the lateness comparison about {power(BLOCKS,.999,.75,ALPHA/2):.0%} to {power(BLOCKS,.999,.75):.0%}; '
                 'a D600 near either end leaves one comparison with little chance, which is itself the answer',
        descriptive=['D300 against N and against D0 and D600; success per arm; a recovery share (arm minus N) / (D0 minus N)',
                     'How many positions per arm were still running at their delivery time; success among those that got the '
                     'note and those that had ended before it',
                     'Whether programs written after delivery use the note\'s eight shapes (locked before scores)',
                     'Time to the first check, position seconds, tokens (Actor and checker), stop refusals per arm',
                     'Second grading beside the first'],
        reverse_check=dict(rule='Before the first model request, each candidate below is graded twice in a fresh container; all '
                                'four grades must be exactly 0',candidates=REVERSE),
        counted=dict(graded_as_is='Every position that ends with known results is graded (user rule 2026-11-04)',
                     unscored='An unknown Luna request, a Docker failure on its own container or a failed grader leaves the '
                              'position unscored; its block is left out of the comparisons that need it',
                     replacements='A position cut off by a run-level stop is replaced in the next attempt (same block and arm)'),
        unchanged=dict(stop_refusal=f'Stop refused before half the 1,800 s limit, at most {STOP_REFUSALS_MAX} per position',
                       harness='opus-sched-concrete1\'s client, checker, machine layout and grading'),
        limits=LIMITS,work_seconds=WORK_SECONDS,ceilings='No Luna ceiling (user 2026-11-07); Haiku $100',
        seed=SEED,provider_seed_sent=False,not_pooled=True,no_push=True)

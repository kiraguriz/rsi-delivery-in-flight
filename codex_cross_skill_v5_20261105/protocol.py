"""Codex line: does a skill packaged on one task shorten the first submission on a different task?

Same-task skills are settled as far as they go (codex-mjcf-skill4): they are the answer, and every earlier cross-task
attempt ended with receivers reading the skill and not running it. So this round picks the one pair in Terminal-Bench 2
where a skill can run unchanged on the other task and covers part of its work (codex_cross_skill_design_20261105):
qemu-startup -> qemu-alpine-ssh. Their images have identical layers, and the receiving task contains every step of the
source task (start /app/alpine.iso in QEMU, wait for the login prompt) and then needs SSH. It is the best case for
cross-task sharing; a result here does not carry over to tasks that overlap less.

Stage 1 (BUILD_RUN_ID): zero-model preflight with native-score controls, four source positions on qemu-startup with
nothing added, then a writer that sees only their public records and that task's instruction, and writes a reusable
tool, self-tested in a fresh qemu-startup container. The writer is never told about the receiving task. No native score
reaches the writer. Stage 2 (RUN_ID): eight N/S pairs on qemu-alpine-ssh, as codex-mjcf-skill4.

What this machine forces (codex-qemu-probe1, codex-qemu-probe2):
1. QEMU exits at once under Rosetta (signalfd, syscall 282). Every container of the two task images gets a small library
   in /etc/ld.so.preload that fails only that call. This changes the task's environment, in both arms alike.
2. A boot takes about 150-200 s and each container holds about 1.7 GiB at the login prompt, still growing. So at most
   two positions run at once, in an 8 GiB VM, with the task's own 4 GiB container limit. In the validated 6 GiB VM the
   unchanged pressure rules would stop the whole run once each QEMU passed about 1.9 GiB for two minutes.
3. The running QEMU is the candidate, and a process cannot be restored from a file. So the native score of the candidate
   at the first submission (v4's first guard) is dropped: success is the final native score only. The time to the first
   submission is measured as in v4.
4. The verifier cannot see the running VM from its file snapshot, so it gets two fixed probes in both arms: read the
   prompt behind a telnet port, and try one password login over SSH.
5. The native grader has never run on these tasks here. Before any model request, a fixed harness script brings each
   task to its target state, two at once, and the native grader must give 1 within the time and memory limits below.
6. codex-cross-source1 stopped there, before any model request, for two reasons. Debian 11's security repository no longer
   serves its files, so the grader's own apt-get install curl failed in these bullseye images and every candidate would
   score 0: each container of the two images now has that one source removed from /etc/apt/sources.list, in both arms
   alike, which brings apt back to how it worked when the task was written. And the control script waited for a prompt at
   the very end of the output, while Alpine's shell sends a terminal query after it: the script now matches the prompt itself.
7. codex-cross-source2 passed the controls and stopped at the technical gate: on its text-only first turn Haiku wrote up to
   the 32,000 cap, the provider closed the block normally, and a reply without a complete tool call cannot be decoded. The
   rule for a reply ended at the cap (the identical request again, at most twice) now covers that form too, in the gate and
   in every position's verifier, where it would otherwise have stopped the whole run instead of one position.
8. codex-cross-skill1 stopped at 16:59 after 55 minutes on the host rule for swap above 32 MiB/s in three samples in a row (15 s):
   a burst of 408, 40 and 81 MiB/s while the VM had 2.2 GiB available and no memory pressure. Pairs 1-3 were scored; pair 4 was
   cut and stays unscored and out of the comparison; nothing is added or replaced. This run is the same round: it starts the
   eight positions that never started (pairs 5-8), with the same seeds, skill, rules and VM. Only that line changes: swap above
   32 MiB/s must last 60 s (twelve samples). The line for swap above 8 MiB/s for 120 s, and every other line, stay. The decision
   to continue was made without reading any result of the first run.
9. codex-cross-skill2 stopped at 17:24, 7 minutes after its positions started, on the rule for an out-of-memory kill: p5-N's verifier
   wrote a raw copy of the task's sparse disk into its own /tmp (tmpfs) and reached its 2 GiB container limit, and the kernel killed
   that program inside that container. Nothing else was touched and the VM had 3 GiB available again 5 s later. The rule reads such a
   kill as local only with at least 1.5 GiB available, and the verifier's own 2 GiB was what brought the sample to 1.06 GiB. Pair 5
   was cut and stays unscored and out of the comparison; nothing is added or replaced. This run starts the six positions that never
   started (pairs 6-8). Only this changes: when the pressure rules read the VM's available memory, what this run's verifier snapshots
   hold (their programs and tmpfs, each under a fixed limit, gone when the snapshot closes) is added back; the real figure below
   512 MiB still stops the run. The decision to continue was made without reading any result of the earlier runs. Six counted pairs
   are the minimum, so any further pair left out fails the gate.
"""
from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
LINE='codex'
RUN_ID='codex-cross-skill3'
STOPPED_RUN_ID='codex-cross-skill1'  # pairs 1-3 scored, pair 4 cut by the host stop; read-only here
SECOND_STOPPED_RUN_ID='codex-cross-skill2'  # pair 5 cut by the out-of-memory rule; read-only here
BUILD_RUN_ID='codex-cross-source3'
PREDECESSOR_RUN=SECOND_STOPPED_RUN_ID
OUTPUT=BASE/RUN_ID
STOPPED_OUTPUT=BASE/STOPPED_RUN_ID
SECOND_STOPPED_OUTPUT=BASE/SECOND_STOPPED_RUN_ID
BUILD_OUTPUT=BASE/BUILD_RUN_ID
# Host checks that fail here leave the run identity unused (no VM, guest or model yet).
ADMISSION_ROOT=BASE/(RUN_ID+'-admission')
BUILD_ADMISSION_ROOT=BASE/(BUILD_RUN_ID+'-admission')
PREPARATION=BASE/'cross-skill-preparation'
TASK_MANIFEST=PREPARATION/'TASK_MANIFEST.json'
SOURCE_TASK='qemu-startup'
TASK='qemu-alpine-ssh'
TASK_DIRS={SOURCE_TASK:PREPARATION/'tasks'/SOURCE_TASK,TASK:PREPARATION/'tasks'/TASK}
TASK_DIR=TASK_DIRS[TASK]
IMAGE_REFS={SOURCE_TASK:'alexgshaw/qemu-startup:20251031',TASK:'alexgshaw/qemu-alpine-ssh:20251031'}
# As pulled by codex-qemu-probe2; no automatic pull or substitute.
IMAGES={SOURCE_TASK:'sha256:1a666e049db553c5e713830b1f5de1953210ab7c99212d006bb4e46cbc6b6d04',
        TASK:'sha256:541e8214a8c4faa7b556531b899d45da21048fa2ca6dd328d8cb6c4cffa8e964'}
SOURCE_IMAGE=IMAGES[SOURCE_TASK]
TASK_IMAGE=IMAGES[TASK]
TASK_IMAGE_REF=IMAGE_REFS[TASK]
ACTOR_SECONDS=900  # both tasks' own agent limit
PUBLIC_FILES=('/app/alpine.iso',)  # the file both public instructions name
FRAMEWORK_MEMORY_BYTES=2147483648
CONTAINER_MEMORY_BYTES=4*1024**3  # both task.toml files: memory = "4G"
LIBRARY=HERE/'nosignalfd.so'  # built by codex-qemu-probe2 from nosignalfd.c
LIBRARY_SOURCE=HERE/'nosignalfd.c'
LIBRARY_SHA256='0ec9a478a60e9a844702510aea2c551fbd134d78b6fdca6881fb9d80f22c7972'
LIBRARY_PATH='/usr/local/lib/nosignalfd.so'
PROBE_EVIDENCE=BASE/'codex-qemu-probe2/ANALYSIS.json'
# The technical gate checks a marker file in configure-git-webserver's local image, as in opus-luna-screen2.
TECH_IMAGE='sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c'
TECHNICAL_GENERATIONS=6
SKILL_DIR='/opt/peer-skill'
SKILL_FILES=('README.md','run.sh','selftest.sh')
SKILL_FILE_CAP=12000
SKILL_PASS_MARKER='SELFTEST_PASS'
SKILL_MATERIAL=ROOT/'codex_cross_skill_v3_20261105/SKILL_MATERIAL.json'  # bound to codex-cross-source3's passed result
WRITER_ATTEMPTS=3
SELFTEST_SECONDS=600
SELFTEST_TAIL_CHARS=12000
SOURCE_POSITIONS_COUNT=4
# The last characters of each source position's public records the writer sees. Four full ones and a retry that carries
# three full files and a traced tail stay under the client's input bound (258,400) even when quote-heavy (244,604).
SOURCE_CHARS=20000
PAIRS=8
PAIRS_MIN=6
# Fixed-script controls before the first model request: both tasks at once, as two positions will run.
CONTROL_LOGIN_MAX_SECONDS=300  # the login prompt on qemu-startup
CONTROL_SSH_MAX_SECONDS=600  # boot plus SSH on qemu-alpine-ssh; a slower one leaves too little of the 900 s
CONTROL_MEMORY_MAX_BYTES=int(2.9*1024**3)  # two of these keep the VM above the 1.5 GiB pause line
CONTROL_AVAILABLE_MIN_BYTES=int(1.5*1024**3)
CONTROL_PASSWORD='password123'  # from the public instruction
# CPA's own refusal, from its 11/04 error logs: 503, Retry-After, this message, answered in milliseconds
# with no upstream request. A forwarded request cut upstream answers 503 without Retry-After.
CPA_REFUSAL_STATUS=503
CPA_REFUSAL_PREFIX='auth_unavailable: no auth available'
CPA_REFUSAL_MAX_ELAPSED=5.
CPA_RETRY_AFTER_MAX=300  # the longest Retry-After that is waited out
CPA_REFUSALS_PER_REQUEST=10
# Two unknowns still leave four of the six shared Luna lanes free; the third position with one stops the run.
UNKNOWN_POSITIONS_MAX=2
# Caps include worst-case in-flight reservations (Luna $0.306/1.178M tokens per request; Haiku $1.08/1.032M tokens at
# the 32,000 cap; two positions at once). codex-mjcf-skill4 used 460 HTTP and 3.99M tokens for sixteen positions;
# opus-luna-screen2's git-multibranch, with a verifier that could never confirm, used up to 3.1M tokens per position.
# Every Luna reservation is also checked against the shared $20 Luna ceiling of both lines ($8.64 left on 2026-11-05,
# unknown risk included).
BUILD_LIMITS=dict(budget_usd=5.,max_requests=800,max_tokens=20_000_000)
# codex-cross-skill1 used 290 HTTP, 4.43M tokens and $0.37, codex-cross-skill2 41 HTTP, 0.35M tokens and $0.02 of the round's
# $8 / 1,600 / 40M; this run has what is left.
LIMITS=dict(budget_usd=7.6,max_requests=1250,max_tokens=35_000_000)
# Stage 1: controls about 15 min, four positions two at once about 50 min, the writer with self-tests about 10-40 min.
BUILD_WORK_SECONDS=10800
BUILD_CLEANUP_SECONDS=1800
# Three rounds of two positions, each about 25 min with its export and native score: about 1.5 h. Less than what is left of the
# round's 6 h, because another run waits for this machine. The framework stops new operations 900 s before this clock ends.
WORK_SECONDS=10800
CLEANUP_SECONDS=1800
HOST_ADMISSION_MAX_WAIT=600
SEED=2026110511
WORKERS=2
STAGGER_SECONDS=40
VM_CPUS=6
VM_GIB=8
VERIFIER_OUTPUT_CAP=32000
CAP_RESAMPLES=2
LEDGERS={k:BASE.parent/f'{v}-platform-v1/usage.sqlite3' for k,v in [('luna','cpa'),('haiku','claude')]}
# Both historical unknowns keep their full risk; their slots were released by the user.
HISTORICAL_UNKNOWN_IDS={'luna':'c795b8215e1f4662b19160de4fae62c7','haiku':'f41e94e3412b481282d7df6ce225f212'}
EXCLUSIONS=ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json'
SKILL_RAN_FRACTION=.5
# 0.5 in v4. A boot here takes 150-200 s and SSH follows it for every arm, so even a perfect S has a floor of minutes that
# no skill removes. Set after the probes and before any data on the receiving task.
TIME_RATIO_MAX=.7
BOOTSTRAP_RESAMPLES=2000
SWAP_HARD_SAMPLES=12  # samples are 5 s apart, so 60 s above 32 MiB/s; three samples (15 s) before codex-cross-skill2
GUEST_AVAILABLE_FLOOR_BYTES=512*1024**2  # the real VM figure; the unchanged 1 GiB line reads it with the verifiers' memory added back
FIRST_RUN_PAIRS=(1,2,3)  # scored in codex-cross-skill1
HOST_STOPPED_PAIRS=(4,5)  # cut there by a whole-run stop (the host swap rule; the out-of-memory rule): never scored, never replaced
STOPPED_RUNS=((STOPPED_RUN_ID,(1,2,3,4)),(SECOND_STOPPED_RUN_ID,(5,)))

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())

def _seed(label):return int(hashlib.sha256(f'{SEED}/{label}'.encode()).hexdigest()[:8],16)

def positions():
    # Frozen start order; odd pairs start N first, even pairs S first.
    return [dict(id=f'p{i}-{a}',pair=i,arm=a,task=TASK,seed_label=_seed(f'{i}/{a}'))
            for i in range(1,PAIRS+1) for a in (('N','S') if i%2 else ('S','N'))]

def remaining_positions():
    """The positions this run starts: those of the frozen order that neither stopped run started."""
    return [r for r in positions() if r['pair'] not in FIRST_RUN_PAIRS+HOST_STOPPED_PAIRS]

def source_positions():
    return [dict(id=f'source-{i}',pair=i,arm='N',task=SOURCE_TASK,seed_label=_seed(f'source/{i}'))
            for i in range(1,SOURCE_POSITIONS_COUNT+1)]

def task(name=TASK):
    import tomllib
    if name not in TASK_DIRS:raise ValueError('Two tasks in this round')
    folder=TASK_DIRS[name]
    meta=tomllib.loads((folder/'task.toml').read_text())
    if (meta['agent']['timeout_sec']!=ACTOR_SECONDS or meta['environment']['memory']!='4G'
            or meta['environment'].get('cpus')!=1 or meta['environment']['docker_image']!=IMAGE_REFS[name]):
        raise ValueError('Original task envelope drift')
    return dict(task=name,dir=str(folder),metadata=meta,image=IMAGE_REFS[name],
                instruction=(folder/'instruction.md').read_text(),actor_seconds=ACTOR_SECONDS)

def plan():
    return dict(schema='codex-cross-skill/1',run_id=RUN_ID,stopped_run_id=STOPPED_RUN_ID,
        second_stopped_run_id=SECOND_STOPPED_RUN_ID,build_run_id=BUILD_RUN_ID,line=LINE,
        continuation=dict(remaining=[r['id'] for r in remaining_positions()],first_run_pairs=list(FIRST_RUN_PAIRS),
            host_stopped_pairs=list(HOST_STOPPED_PAIRS),
            why='codex-cross-skill1 stopped on the host swap rule after 55 minutes, a burst while the VM was healthy; codex-cross-skill2 '
                'stopped on the out-of-memory rule after 7 minutes, a verifier that filled its own 2 GiB limit with a tmpfs file',
            rule='The same round: the positions that never started, with the same seeds, skill and rules. The cut pairs stay '
                 'unscored and out of the comparison; nothing is added or replaced; the decision to continue did not read any result',
            swap_hard_samples=SWAP_HARD_SAMPLES,guest_available_floor_bytes=GUEST_AVAILABLE_FLOOR_BYTES),
        question='Does a peer skill packaged from public attempts at a different task, where it can run unchanged and '
                 'covers part of the work, shorten the time to the first submission to the verifier, without fewer '
                 'native successes at the end?',
        positions=positions(),source_positions=source_positions(),source_task=SOURCE_TASK,task=TASK,
        images=dict(refs=IMAGE_REFS,ids=IMAGES),actor_seconds=ACTOR_SECONDS,
        task_choice=dict(exclusions=str(EXCLUSIONS),excluded=False,
            design=str(ROOT/'codex_cross_skill_design_20261105/DESIGN.zh-CN.md'),
            why='The only pair of the 8 groups read where a skill can run unchanged on the other task: identical image '
                'layers, and the receiving task contains every step of the source task',
            direction='Source to receiver only; the other way the skill would solve the whole task, as in v4',
            caveat='A receiving task that contains the source task is rare in Terminal-Bench 2; this is the best case'),
        environment_changes=dict(
            library=dict(source=str(LIBRARY_SOURCE),sha256=LIBRARY_SHA256,installed_at=LIBRARY_PATH,
                listed_in='/etc/ld.so.preload',why='codex-qemu-probe1: QEMU exits with rosetta error: Unimplemented '
                'syscall number 282; the library fails only that call',containers='Every container of the two task images'),
            apt_source=dict(removed='debian-security lines of /etc/apt/sources.list',containers='Every container of the two task images',
                why='codex-cross-source1: the source lists packages its pool no longer serves (404), so the native grader cannot install curl'),
            container_memory_bytes=CONTAINER_MEMORY_BYTES,vm_gib=VM_GIB,workers=WORKERS,
            vm_why='In 6 GiB the unchanged pressure rules stop the whole run once each QEMU passes about 1.9 GiB for 120 s; '
                   'codex-qemu-probe2 measured about 1.7 GiB at the login prompt, still growing'),
        arms=dict(N='nothing added',S='the peer skill installed at '+SKILL_DIR+' before the first request and one '
                  'neutral line naming it as from a related task; use is optional'),
        stage1=dict(
            preflight='Pinned images present and clean, then the two controls at once',
            controls=dict(
                rule='Fixed harness scripts bring each task to its target state in a fresh container, at the same time; the '
                     'native grader must give 1. No model sees the scripts or their records.',
                login_max_seconds=CONTROL_LOGIN_MAX_SECONDS,ssh_max_seconds=CONTROL_SSH_MAX_SECONDS,
                memory_max_bytes=CONTROL_MEMORY_MAX_BYTES,vm_available_min_bytes=CONTROL_AVAILABLE_MIN_BYTES,
                failed='The run stops before its first model request'),
            source_positions=f'{SOURCE_POSITIONS_COUNT} positions on {SOURCE_TASK}, nothing added, two at once; locked and '
                             'natively scored like receivers; their scores are descriptive and never reach the writer',
            writer=dict(model='gpt-6-luna',attempts_max=WRITER_ATTEMPTS,one_at_a_time=True,
                sees=f'{SOURCE_TASK}\'s public instruction and the allowlisted public files of all source positions '
                     f'(program.sh/py, trace.txt, trace_meta.json; the last {SOURCE_CHARS:,} characters of each), whatever '
                     'their outcome',
                never='The receiving task, any native score, any transcript or private reasoning',
                asked='A reusable tool for this task or another that needs part of its procedure, with the values such a '
                      'task may change as options',
                selftest=f'Fresh {SOURCE_TASK} container, zero models, at most {SELFTEST_SECONDS} s; must print '
                         +SKILL_PASS_MARKER,
                feedback=f'Previous files plus the last {SELFTEST_TAIL_CHARS} characters of the traced output, or the format problem',
                failed='Stage 2 does not start')),
        limits=dict(build=BUILD_LIMITS,main=LIMITS),
        work_seconds=dict(build=BUILD_WORK_SECONDS,main=WORK_SECONDS),
        cleanup_seconds=dict(build=BUILD_CLEANUP_SECONDS,main=CLEANUP_SECONDS),
        first_submission=dict(
            moment='The framework\'s first call of the verifier for the position (core.loop.verify_independent, wrapped in '
                   'this process only); a done bounced by the framework before any verifier call is not a submission',
            never_submitted='First-submission time is ACTOR_SECONDS',
            no_archive='Not archived or scored: the candidate is a running process'),
        verifier_probes=dict(
            telnet='{"op":"telnet","port":N}: connect to 127.0.0.1:N in the Actor container, press Return once, show what comes back',
            ssh='{"op":"ssh","port":N,"password":"..."}: one password login as root to localhost:N that runs one fixed command',
            arms='Both arms and both stages alike; ordinary verifier programs still run in the read-only file snapshot'),
        verifier_cap=dict(output_cap=VERIFIER_OUTPUT_CAP,resamples=CAP_RESAMPLES,
            rule='A verifier reply the provider ends at the output cap, with its last block open or closed, is booked known, '
                 'never executed or kept, and the identical request is sent again at most twice; if all three are cut off '
                 'the position ends with known tokens and its candidate is natively scored as it is'),
        cpa_local_refusal=dict(status=CPA_REFUSAL_STATUS,message_prefix=CPA_REFUSAL_PREFIX,
            retry_after_required=True,retry_after_waited_max_seconds=CPA_RETRY_AFTER_MAX,
            max_elapsed_seconds=CPA_REFUSAL_MAX_ELAPSED,attempts_max=CPA_REFUSALS_PER_REQUEST+1,
            rule='As codex-mjcf-skill4: rejected at $0, sent again after Retry-After when that is at most the waited '
                 'maximum; otherwise the round stops with no unknown'),
        luna_unknown=dict(positions_max=UNKNOWN_POSITIONS_MAX,
            rule='Any other Luna reply without a result stays unknown, is never resent and keeps its reserved risk; it ends '
                 'only its position, which stays unscored, and its pair leaves the comparison. The third such position '
                 'stops the run.'),
        luna_incomplete=dict(rule='A Luna reply that ends incomplete with its usage booked ends only its own position, '
                                  'whose candidate is natively scored as it is.'),
        input_bound=dict(rule='A Luna request above the client\'s local input bound is never sent (no ledger row); it ends '
                              'only its own position, whose candidate is natively scored as it is.'),
        native_score_rule='User 2026-11-04: when the verifier and the native score disagree, the native score decides; a '
                          'position that ends without a verifier conclusion is still scored',
        technical_gate=dict(generations_max=TECHNICAL_GENERATIONS,stages='Both',
            rule='The marker-file gate of opus-luna-screen2; a generation ended at the output cap is sent again at most twice, '
                 'as in the positions'),
        actor_model='gpt-6-luna',verifier_model='claude-haiku-5-5',effort='high',
        concurrent_positions=WORKERS,start_stagger_seconds=STAGGER_SECONDS,verifier_per_position=True,
        execution='Frozen start order, at most two positions at once; each position is locked and scored after its own '
                  'requests settle; no score changes later materials or order',
        vm=dict(cpus=VM_CPUS,memory_gib=VM_GIB,system_reserve_mib=2048),
        host_admission=dict(baseline_seconds=120,max_wait_seconds=HOST_ADMISSION_MAX_WAIT,swap_max_mibps=8,
            before_run_identity=True),
        pressure_rules='Lines unchanged from opus-git-static6, except that swap above 32 MiB/s must last 60 s instead of 15 s before a '
                       'hard stop (the line for swap above 8 MiB/s for 120 s stays), and that the rules read the VM\'s available memory with '
                       'what this run\'s verifier snapshots hold (programs and tmpfs) added back, while the real figure below 512 MiB stops the '
                       'run. One addition: an out-of-memory kill inside a container of this run, at that container\'s own limit and with the '
                       'VM healthy, counts as that position\'s event, under the existing rule written for 2 GiB Opus containers; every other '
                       'OOM still stops the run',
        public_lock='Each candidate, its first-submission moment and its skill use are locked from public records before '
                    'its native score',
        gate=dict(all_sixteen_accounted=True,host_stopped_positions='Accounted, unscored, their pair out of the comparison',
            complete_pairs_min=PAIRS_MIN,
            S_ran_skill_min_fraction_of_complete_pairs=SKILL_RAN_FRACTION,
            S_final_success_at_least_N=True,
            S_median_first_submission_seconds_at_most_fraction_of_N=TIME_RATIO_MAX,
            pairs='A pair counts when neither of its positions ended by an unknown Luna request; every check uses only '
                  'counted pairs',
            successes='Native scores only, on the live candidate at the end of the position',
            first_submission_seconds='Position start (START.json) to the first verifier call (FIRST_SUBMISSION.json); '
                                     'ACTOR_SECONDS when there is none; read before any score',
            threshold_why='0.5 in v4; here a boot of 150-200 s and the SSH setup stay in every arm. Set after the probes, '
                          'before any data on the receiving task'),
        second_judgment=dict(question='Does the whole method save time and tokens?',
            total_time='Median total position time of S lower than N\'s',
            tokens='Total tokens of S plus the writer lower than total tokens of N',
            rule='Both must hold; reported beside the gate and never changing it; a version with the tokens of the source '
                 'positions added to S is reported too'),
        descriptive=['first-submission seconds per position, and how many positions never submitted',
                     'Actor time (total minus verifier sessions) and its S/N median ratio',
                     'pair-resampled 95% intervals of the S/N median ratios (first submission, Actor, total)',
                     'verifier rounds, verifier time and verifier conclusions per arm',
                     'tokens per arm (total, median; actor-only and verifier-only)',
                     'programs and time-limit endings per arm',
                     'skill reads, copies and runs from public programs',
                     'source positions: native scores, first-submission seconds, tokens',
                     'cap truncations and resamples','positions ended by an unknown, incomplete or too-large Luna request, '
                     'and the pairs left out','CPA refusals and wait seconds per arm',
                     'peak memory per container and lowest VM available memory',
                     'Luna reply-header seconds and longest silences of known requests'],
        limitations=['One pair of tasks, eight pairs of positions; no significance or generalization claim',
                     'The receiving task contains the source task; most tasks overlap far less',
                     'The library in /etc/ld.so.preload changes the environment; native x86 machines do not need it',
                     'On native x86 a boot is far shorter, so the time shares differ there',
                     'Success is the final native score only; the first-submission candidate is not scored',
                     'Running the skill is read from public programs; it does not prove the skill caused the outcome',
                     'The verifier snapshot of S also contains '+SKILL_DIR,
                     'Pairs left out by unknown requests shrink the sample; positions are never added or replaced'],
        predecessors=dict(
            skill2=dict(run=SECOND_STOPPED_RUN_ID,result='Pair 5 cut, pairs 6-8 never started; merged in this round\'s analysis; '
                        '41 HTTP, 0.35M tokens, $0.02, 0 unknown'),
            skill1=dict(run=STOPPED_RUN_ID,result='Pairs 1-3 scored, pair 4 cut, pairs 5-8 never started; merged in this round\'s '
                        'analysis; 290 HTTP, 4.43M tokens, $0.37, 0 unknown'),
            source2=dict(run='codex-cross-source2',result='Controls passed (login 140 s, SSH 157 s, both native scores 1); stopped at the '
                         'technical gate after one Haiku reply ended at the cap (36,486 tokens, $0.016); no position started'),
            source1=dict(run='codex-cross-source1',result='Stopped by the native-score controls before any model request: the grader could '
                         'not install curl (dead apt source), and the target control script missed the shell prompt'),
            v4=dict(run='codex-mjcf-skill4',result='Same-task skill: first submission 0.28 of N, gate passed; not merged'),
            probes=dict(runs=['codex-qemu-probe1','codex-qemu-probe2'],result='QEMU needs the library; boot 153 s alone, 200 s '
                        'three at once; 1.68-1.73 GiB per container; three at once in 6 GiB hit the hard stop')),
        no_live=True,no_automatic_additions=True,no_scientific_replay=True,provider_seed_sent=False,
        authorization='User 2026-11-05: write the run package under the adjusted conditions ("写运行包"), approved its launch ("批准"); '
                      'this continues that round after codex-cross-skill1 stopped on a host swap burst and codex-cross-skill2 on a verifier\'s own '
                      'out-of-memory kill, each with the smallest fix, under the same approval and what is left of its limits')

def main():
    path=HERE/'PLAN.json'
    with path.open('x') as out:json.dump(plan(),out,ensure_ascii=False,indent=1)
    print(json.dumps(dict(plan_sha256=sha(path))))

if __name__=='__main__':main()

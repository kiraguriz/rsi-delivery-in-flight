"""v5 protocol (Claude, 2026-10-28; user: "多发几个Opus max的subagent从你能想到的各个角度对当前最新版本的方法挑挑刺，
然后怎么能优化一版最好的出来").

The framework is RSIAgent at 4d7ef43 through Codex's TB2 adapter (rsiagent_return_v3). One task, one
Curriculum-authored wave per block shared by both arms, then frozen-memory exams on the original task.

v5 changes the design after six reviews of v4 and two of v5 (REVIEW_SYNTHESIS.zh-CN.md):
  * two arms, sync and live; both run the same commit pipeline (each verified branch commits as soon as its
    verdict exists, one commit at a time; every note enters the bank when written) and differ only in what
    reaches siblings before the wave ends;
  * the primary cost is the branches' execution tokens per arm (Actors, Verifiers, context summaries), compared
    per block with a test across blocks; commits are reported apart (PREREGISTRATION.zh-CN.md, analyze.py);
  * eight valid blocks of code-from-image with pre-registered arm orders and seeds (spares replace void blocks),
    so a block is a run parameter.

v7 (Claude, 2026-10-29; SPEC.zh-CN.md; user: "我在想把实验模型切换成GPT 6 luna……我通过OpenAI 官方的API把额度带过来",
"这一部分以后能不能不要写死"): the design is v6's; the model is the provider profile PROVIDER (GPT-6 Luna through the
official Responses API, model_providers_v1/providers/gpt-6-luna.toml), sent directly, not through NRP:
  * every role asks for the profile's own output cap ("可以不需要我们主动限制 max output tokens 了"): 128,000;
  * the provider compacts (OpenAI's /responses/compact on the earlier turns at 200,000), so the framework's own
    folding is off for every role (history_keep_pairs = 0, its never-fold default); single-observation caps are
    unchanged;
  * role aliases are rsi/<role>; the transport (transport.py) maps every alias to the profile's model.

v8 (Claude, 2026-10-29; after the opus-rsi3 calibration, user: "修你觉得需要修的部分", "失败后不需要再暂停那么久，1分钟
确实可以"): v7 with fixes that do not change what the two arms are compared on (PREREGISTRATION_ADDENDUM_3.zh-CN.md):
  * requests go through model_providers_v2 (a stream with keepalives but no progress is looked up by id after two
    minutes; the profile is still model_providers_v1/providers/gpt-6-luna.toml);
  * no role is offered a `look` (framework_patch.py): it never worked in this deployment, and every opus-rsi3 exam
    spent turns on it;
  * the pause before a rerun is one minute;
  * a second invalid_prompt in one run stops the run like a coordinator stop (transport.Breaker);
  * every /responses request carries one fixed safety_identifier (SAFETY_IDENTIFIER; user: "safety_identifier可以弄");
  * every role acts through OpenAI's native function calls (NATIVE_TOOLS, ROLE_KIND; user: "可以", to "把函数工具接进
    v8，用 Codex 写好的共用模块"): the framework still gets its own JSON action, the call ends the reply.

v9 (Claude, 2026-10-29; user: "可以不留，你重新挑题，挑难一点的，但是一整轮的预计完成时间能相对可控一点的"): v8 frozen and
used for opus-rsi4; v9 is v8 plus the no-memory difficulty screening that picks the next task (SCREEN_TASKS,
screen.py, SCREENING_PLAN.zh-CN.md). The pilot itself is v8's, unchanged; the next formal version takes the task
the screening picks and the time limits it measures.

v10 (Claude, 2026-10-30; user: "按你推荐做吧", to fixing the Verifier's scratch on our side and screening
configure-git-webserver again with 6 exams): v9 frozen and used for opus-scr1, which picked configure-git-webserver,
but 2 of its 4 attempts ended at a second Verifier inspection: Codex's export archives a hard-linked file (a local
`git clone` in the scratch hard-links its objects) as a hard-link entry, which Codex's restore refuses ('Unsafe
scratch archive'). v10 archives each file as a file of its own (tb2.EXPORT_SCRATCH; Codex's restore and its check
unchanged) and screens that one task again (SCREEN_TASKS, SCREEN_RUNS, SCREEN_SEED; SCREENING_PLAN.zh-CN.md).
Everything else is v9's.

v11 (Claude, 2026-10-30, the same instruction): v10 frozen and used for opus-scr2, which stopped in its preflight
before any model request: configure-git-webserver's image has no python3, and the Verifier's /tmp cleanup is a
python3 program in the container (Codex's adapter also writes files and keeps the Verifier's scratch with python3).
v11 runs none of these in python3 (tb2) and screens the task again with a new seed. Everything else is v10's.

v12 (Claude, 2026-10-30, the same instruction): v11 frozen and used for opus-scr3, which stopped in its preflight
before any model request: the preflight command ended with v11's python3 probe, whose status (1 without python3)
became the command's. v12 puts the probe first (screen.PREFLIGHT_COMMAND) and screens with a new seed.

v13 (Claude, 2026-10-30; user: "开始准备", to preparing the formal experiment offline with practice and exams both capped
at 15 minutes; PREREGISTRATION_ADDENDUM_4.zh-CN.md): v12 frozen and used for opus-scr4, which passed
configure-git-webserver (6 exams scored, 1 correct). v13 is the formal experiment on that task:
  * the task is configure-git-webserver (TASK, TASK_DIR, IMAGE); its image holds no input of its own (TARGET_INPUTS);
  * every Actor's work stops at the task's official agent limit, CAP_SECONDS: an exam's, as in the screening
    (phase3.py), and a practice branch's (wave.practice_cap), whose project then goes as it stands to its Verifier and
    its commit, like one the Actor handed off, never as an interruption;
  * 2 exams per arm and 2 with empty memory per block;
  * a run is a campaign (campaign.py): the blocks in order until PRIMARY_BLOCKS valid ones or the interim rule, and no
    block starts after CAMPAIGN_NEW_BLOCK_SECONDS;
  * the preflight runs no python3 in a container (live_preflight.py).

v14 (Claude, 2026-10-30; the user's approval of the opus-rsi5 run, "同意", and the project rule to stop, make the smallest
fix and go on; PREREGISTRATION_ADDENDUM_5.zh-CN.md): v13 frozen and used for opus-rsi5, stopped by the operator in block
1's exams. A reply the transport read back by polling (a stream with keepalives but no progress for two minutes) has no
encrypted reasoning, so its reasoning item cannot go back; OpenAI then refuses the next request, whose input carries the
reply's function_call by its server id without that reasoning item (HTTP 400; 2 such replies in opus-rsi5's 294
requests, none in the earlier runs). v14 carries such a reply's function_call and message items without their ids
(transport.unbound; probe A13c: refused as it was, accepted without the id), the fake server refuses what OpenAI refuses
(dryrun.FakeLuna), and a v14 campaign continues the v13 one (RUNNERS). An infrastructure fix: the arms, the measure and
the rules are v13's.

v15 (Claude, 2026-10-31; user: "我确实是想把 on_finish 单独拿出来比", and to the three choices: "按轮数，30 轮", "同时 2 个",
"14 小时"; PREREGISTRATION_V15.zh-CN.md): a new experiment on the same task, with three arms:
  * sync: nothing reaches a sibling before the wave ends (RSIAgent's barrier), as before;
  * on_finish: a branch's experience reaches its siblings when it is committed (the bank after its commit, without
    the raw notes of branches not yet committed); no note reaches a working sibling ([TEAM NOTES] off);
  * live: as before, every bank change and every note at once.
  The bank is built the same way in all three (notes written into it when written, commits in verdict order); the arms
  differ only in what working and later-starting siblings get (VISIBLE, NOTES_VISIBLE, DELIVERS).
Two pre-registered questions (analyze.py): on_finish against sync, and live against on_finish; live against sync
reported. A practice branch's Actor stops after PRACTICE_TURNS turns (or PRACTICE_WALL_SECONDS of active time, a
fallback), not at 15 minutes, so its tokens no longer depend on how fast the provider answers (opus-rsi6 block 4);
exams keep the task's 900 s. Two branches at a time, so a later branch can start from finished experience. No
interim stop; no block starts after 14 hours.

v16 (Claude, 2026-11-01; the user's authorization relayed by Codex: the OpenAI balance was about $1.9, so opus-rsi7 stops
after its block 6 and "转 CPA 跑最后一轮": one complete last block through CPA under a new run id, reported apart;
PREREGISTRATION_ADDENDUM_V16_CPA.zh-CN.md): v15's arms, prompts, sharing, chains, limits and checks unchanged; only the
provider route changes, to the local CPA proxy (PROVIDER):
  * a foreground stream (CPA refuses background), never resent; a stream that ends without a terminal event is unknown
    (transport.cpa_exchange; no lookup or cancel by id, which CPA does not offer); a stop interrupts the stream;
  * no context_management, no /responses/compact and, as in v15, no framework folding (FRAMEWORK_FOLDING): nothing is
    compacted or folded; a request whose input estimate passes the official route's compaction threshold (244,800,
    the profile's input_hard_cap here) is not sent (infrastructure; opus-rsi7 blocks 1-6: 0 compactions);
  * no safety_identifier (SEND_SAFETY_IDENTIFIER; Codex's calibrated CPA bodies carry none);
  * every request is also reserved in the CPA ledger both lines share (CPA_BUDGET, cpa_reservation) and settled from
    its OUTCOME; cash there and in OUTCOME is the official list-price estimate, the subscription's real charge is unknown;
  * the share layer's blocks still go into the request they are built for only, never into the history (v15's chain
    rule, kept: Codex's cpa_platform_v2 bridge keeps every sent text in the history and summarises at a byte bound, so
    it is not used here).
A CPA run is one pre-registered block (CPA_BLOCK, pilot.run), not a campaign.
"""
from pathlib import Path
import tomllib

from model_providers_v2 import load_profile

BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
TASK = 'configure-git-webserver'                            # v13; v5-v12: code-from-image
TASK_DIR = BASE / 'continuous-memory-v1/tasks' / TASK         # read: instruction.md and task.toml only
IMAGE = 'alexgshaw/configure-git-webserver:20251031'
# RSIAgent practices in the application without the target's task setup (its null-task boundary). Here the
# practice containers are the task image without the target's own input; the exams use the original task.
# v13: this image (ubuntu:24.04 with curl, WORKDIR /app) holds no input of the target's own.
TARGET_INPUTS = ()
# v13: the task's official agent limit (task.toml [agent] timeout_sec, checked by public_task), the end of every
# Actor's work: an exam's (phase3.py, as in the screening) and a practice branch's (wave.practice_cap). v5-v12 set none.
TASK_AGENT_LIMIT = 900
CAP_SECONDS = TASK_AGENT_LIMIT
# v14: the runners whose runs a run continues and analyses (v14: v13's and its own). v15: a new experiment, its own
# runs only (v13/v14's round is reported apart)
RUNNERS = ('rsi_share_v17',)       # v16: its own runs only (CPA, reported apart from opus-rsi7)
# v15: a practice branch's Actor work stops after PRACTICE_TURNS turns of its loop (opus-rsi5/6: median 19, at most 32
# in 900 s), with PRACTICE_WALL_SECONDS of active time as a fallback for a very slow provider (wave.practice_cap)
PRACTICE_TURNS = 30
PRACTICE_WALL_SECONDS = 2700

# v9: the no-memory difficulty screening that picks the next task (user, 2026-10-29: "可以不留，你重新挑题，挑难一点的，
# 但是一整轮的预计完成时间能相对可控一点的。别像之前的实验一跑就跑20几个小时"). Non-security Terminal-Bench 2 tasks
# with 1 CPU, 2G and the official 900 s agent limit, multi-step, not yet solved by Luna on record, each with its full
# local task directory (its task.toml equal to the official one). Each runs SCREEN_RUNS exams with empty memory,
# exactly as a block's empty-memory exam (target Actor, Verifier, native grade after the public lock), except that
# the Actor's own loop stops at the task's official agent limit (screen_task()['cap']). Selection rule:
# rsi_share_v9/SCREENING_PLAN.zh-CN.md, written before the run.
# v10: the re-screen of v9's pick with the scratch fix, 6 exams; v11: the same without python3 in the container;
# rule: rsi_share_v17/SCREENING_PLAN.zh-CN.md.
SCREEN_TASKS = {
    'configure-git-webserver': BASE / 'continuous-memory-v1/tasks/configure-git-webserver',
}
SCREEN_RUNS = 6          # exams per task (v9: 3)
SCREEN_PARALLEL = 3      # 3 exam Actors + 1 Verifier container: the route's 4 containers, as in Phase 3
SCREEN_SEED = 2026103003  # v9: 2026102901; v10: 2026103001; v11: 2026103002
SCREEN_ATTEMPTS = 2      # an interrupted exam reruns once with a new seed, then counts as missing


def screen_task(name):
    """A screening task's public statement, declared resources and its official agent limit; its tests and solution
    are never read here (the native grader reads them only after the exam's public lock)."""
    root = SCREEN_TASKS[name]
    meta = tomllib.loads((root / 'task.toml').read_text())
    env = meta['environment']
    if env['memory'] != '2G' or env.get('cpus', 1) != 1 or meta['agent']['timeout_sec'] > 900:
        raise RuntimeError(f'{name}: outside the screening envelope (1 CPU, 2G, agent limit <= 900 s)')
    return {'task': name, 'dir': root, 'instruction': (root / 'instruction.md').read_text(),
            'image': env['docker_image'], 'metadata': meta, 'cap': int(meta['agent']['timeout_sec'])}


ARMS = ('sync', 'on_finish', 'live')
# v15: what reaches working and later-starting siblings before the wave ends. VISIBLE: the bank (sync: nothing, its
# bank is a shadow until the wave ends; on_finish: the bank as each commit leaves it, without the raw notes of
# branches not yet committed; live: every bank change). NOTES_VISIBLE: siblings' notes in [TEAM NOTES] (live only).
VISIBLE = {'sync': False, 'on_finish': True, 'live': True}
NOTES_VISIBLE = {'sync': False, 'on_finish': False, 'live': True}
# v15: when a delivered bank changes: never (sync), at a commit (on_finish), at any change (live)
DELIVERS = {'sync': None, 'on_finish': 'commit', 'live': 'every'}
# v15: the two pre-registered questions (analyze.py): (arm, the arm it is compared with); live/sync is reported
QUESTIONS = (('on_finish', 'sync'), ('live', 'on_finish'))

# v15: pre-registered blocks: arm order (each of the 6 orders of sync, on_finish and live once in blocks 1-6 and again
# in 7-12) and seed. Blocks 9-12 are spares; a void block stops the campaign for review (campaign.py); the analysis
# uses the first PRIMARY_BLOCKS valid blocks.
BLOCKS = {
    1: (('sync', 'on_finish', 'live'), 2026103111),
    2: (('live', 'on_finish', 'sync'), 2026103112),
    3: (('on_finish', 'live', 'sync'), 2026103113),
    4: (('sync', 'live', 'on_finish'), 2026103114),
    5: (('live', 'sync', 'on_finish'), 2026103115),
    6: (('on_finish', 'sync', 'live'), 2026103116),
    7: (('live', 'sync', 'on_finish'), 2026103117),
    8: (('on_finish', 'live', 'sync'), 2026103118),
    9: (('sync', 'on_finish', 'live'), 2026103119),
    10: (('on_finish', 'sync', 'live'), 2026103120),
    11: (('sync', 'live', 'on_finish'), 2026103121),
    12: (('live', 'on_finish', 'sync'), 2026103122),
}
PRIMARY_BLOCKS = 8       # valid blocks in the final analysis
MIN_BLOCKS = 4           # fewer valid blocks at the end: no conclusion
INTERIM_BLOCK = None     # v15: no interim stop (v5-v14: after the 4th valid block); the 14-hour rule bounds the round

MAX_WAVE_PROJECTS = 6    # upstream never truncates a wave; a wave of more than 6 is cut and the cut recorded
MAX_PARALLEL = 2         # v15: 2 branches + 1 commit (v5-v14: 3), so a later branch can start from finished experience
MAX_ARM_ATTEMPTS = 3     # per arm and run: an interrupted attempt reruns on the same materials with new seeds;
                         # an attempt ended by a coordinator stop is not counted
# v8: one minute before the 2nd and 3rd attempt (user: "失败后不需要再暂停那么久，1分钟确实可以"). v5-v7 waited 10 and
# 30 minutes for an NRP outage to pass; with the provider direct, opus-rsi3's failures were the model's own replies
# and the two pauses were 40 idle minutes.
RERUN_PAUSE_SECONDS = (60, 60)
# v8: a second invalid_prompt (the provider's "flagged as potentially violating our usage policy") in one run stops
# the run like a coordinator stop: the stopped attempts and exams are not counted, the block continues in a later
# run after a look at the cause; repeated flags may draw an account review (transport.Breaker).
INVALID_PROMPT_STOP = 2
# v8: one fixed safety_identifier on every /responses request of this route (user: "safety_identifier可以弄").
# OpenAI's safety guides: with it, an enforcement on a policy finding can fall on this identifier rather than on the
# whole organization; a blocked identifier cannot be unblocked, and it is never swapped for a new one to keep running.
# The first 32 hex digits of sha256('Research/10_rsiagent_self_improvement/opus-route'): no personal information, the
# same for both arms, every block and every run. /responses/compact takes no such field (API reference, checked
# 2026-10-29), so a compaction request goes without it.
SAFETY_IDENTIFIER = '6e822b19e4239eb9606fc78fd649d89e'
SEND_SAFETY_IDENTIFIER = False   # v16: not sent through CPA (an API-organization field; Codex's CPA bodies carry none)
# v8: actions as native function calls (user: "可以", to "把函数工具接进 v8，用 Codex 写好的共用模块"; the opus-rsi3
# calibration: with text JSON actions Luna often went on writing after its action, to the 128,000 cap, into an
# invalid_prompt cut, or into a malformed JSON the framework took for narration). The shared module
# model_providers_v2/native_tools.py (Codex) declares strict program/done functions, one required call per reply, no
# parallel calls; the transport turns the call back into the framework's own JSON action and the framework's next
# text into the call's result. Every role of both arms; the Verifier's report goes through program
# (lang verifier-report).
NATIVE_TOOLS = True
ROLE_KIND = {'actor': 'actor', 'target': 'actor', 'memory': 'actor', 'curriculum': 'actor',
             'verifier': 'agentic_verifier'}
PUSH_ATTEMPTS = 3        # live: tries to push a changed bank into a working branch before the attempt stops
EXAMS_PER_ARM = 2        # frozen-memory exams per arm and block (v13; v5-v12: 4)
EMPTY_EXAMS = 2          # empty-memory exams per block (v13; v5-v12: 4)
EXAM_PARALLEL = 3        # 3 exam Actors + 1 Verifier snapshot container
EXAM_ATTEMPTS = 2        # an interrupted exam reruns once with a new seed, then counts as missing
# v13: a run is a campaign of blocks (campaign.py); no block starts once this much time has passed since the
# campaign's first run started; the block running then runs to its end.
CAMPAIGN_NEW_BLOCK_SECONDS = 14 * 3600         # v15 (user: "14 小时"; v13/v14: 10 hours)

# v7: the provider profile. Its output cap replaces v6's 32,768 (user: "既然换了luna 我觉得可以不需要我们主动限制 max
# output tokens 了"; the model's own maximum, 128,000), its input hard cap (258,400, Codex's 95% of 272,000; a
# direct_provider run under coordinator v1.20) replaces Codex's INPUT_CAP for the input check, and its concurrency (8,
# user: "我们既然用官方的API 了，我们可以把并发开高一点其实") is this route's request lanes.
PROVIDER = 'gpt-6-luna-cpa-v16'      # v16: the local CPA proxy (v7-v15: 'gpt-6-luna', the official API)
PROFILE = load_profile(PROVIDER)
OUTPUT_CAP = PROFILE.output_cap
INPUT_CAP = PROFILE.input_hard_cap
ROLE_ALIAS = 'rsi/'
# A request of the memory role may continue the conversation of the same branch's Actor: upstream's commit
# "Resume[s] the same branch Actor" (explore/phase1_wave.py _commit_branch_memory) under Codex's memory alias, which
# maps to the Actor's own profile (rsiagent_return_v3/bootstrap.py). No other role continues another's.
SAME_AGENT = {'memory': 'actor'}
# v16: the CPA profile's compaction mode is "framework" only so that no context_management goes out; the framework's
# own folding stays off, as in v15 (no role folds its history, the Verifier uses verifier.yaml)
FRAMEWORK_FOLDING = False
VERIFIER_PROFILE = Path(__file__).resolve().parent / 'profiles' / (
    'verifier_framework_fold.yaml' if FRAMEWORK_FOLDING else 'verifier.yaml')

NOTE_TEXT_CAP = 600      # characters per note, stated in the instruction
NOTES_CAP = 1_024        # [TEAM NOTES] token allowance per request
MEMORY_BLOCK_CAP = 1_024
NOTE_DIR = 'unverified'  # shared-memory folder of notes that no Verifier has checked
BLOCK_MARGIN = 512       # v7: on top of NOTES_CAP + MEMORY_BLOCK_CAP + the reminder, the room kept for blocks and
                         # the fold notice when the transport checks whether a request fits before compacting

SHARE_INSTRUCTION = (
    'You are one of several Actor Agents working at the same time on sibling projects of this wave, each in a '
    'separate copy of the same environment. Siblings work on different projects, but in the same environment '
    'and toward the same target. When you learn something a sibling would want to know — a fact about the '
    'environment, the cause or fix of an error, or an approach you tried and whether it worked — share it at '
    'once, not at the end: start a bash program with one or more lines of the form '
    'share fact|tried|idea "<what you found, at most 600 characters>". Each such line is recorded as a note; '
    'the rest of the program then runs as usual. Each note is also saved in the shared memory as an unverified '
    'file under ~/.memory/unverified/; no Verifier checks it. Siblings\' notes, if any, appear in a '
    '[TEAM NOTES] block that is rebuilt at every step; NEW marks notes you have not seen before. If siblings '
    'write to ~/.memory while you work, a [MEMORY UPDATE] block lists the new or changed files; read them '
    'with cat. Check both yourself before relying on them. Do not share decisions to stop or claims that a '
    'project is finished.')
# Rebuilt into every working Actor request in both arms (never into its history).
SHARE_REMINDER = ('[SHARE] If you have just learned something a sibling would want to know, share it now '
                  '(a leading `share fact|tried|idea "..."` line in your next bash program).')


def role_config(role, **kwargs):
    """Codex's role configuration on the provider profile: the rsi/<role> alias, the profile's output cap, and no
    framework folding when the provider compacts (SPEC C: "所有角色设 history_keep_pairs = 0"); the Verifier gets the
    same through its own profile file."""
    from rsiagent_return_v3.bootstrap import role_config as codex_role_config
    cfg = codex_role_config(role, **kwargs)
    cfg.model = ROLE_ALIAS + role
    cfg.verifier_model = ROLE_ALIAS + 'verifier'
    cfg.agentic_verifier_config = str(VERIFIER_PROFILE)
    cfg.max_tokens = OUTPUT_CAP
    cfg.reasoning_effort = PROFILE.reasoning.get('reasoning', {}).get('effort', cfg.reasoning_effort)
    if not FRAMEWORK_FOLDING:
        cfg.history_keep_pairs = 0
    return cfg


def block(number):
    """(arm order, seed) of a pre-registered block."""
    if number not in BLOCKS:
        raise ValueError('Not a pre-registered block')
    return BLOCKS[number]


def public_task():
    """The public task statement and declared resources; tests and solutions are never read."""
    meta = tomllib.loads((TASK_DIR / 'task.toml').read_text())
    if (meta['environment']['docker_image'] != IMAGE or meta['environment']['memory'] != '2G'
            or meta['agent']['timeout_sec'] != TASK_AGENT_LIMIT):
        raise RuntimeError('Task declaration changed')
    return {'task': TASK, 'instruction': (TASK_DIR / 'instruction.md').read_text(), 'image': IMAGE, 'metadata': meta}


# v16: the one CPA block and the CPA ledger both lines share (cpa_platform_v1/gpt-6-luna-cpa.toml [budget], Codex: a
# $10 list-price estimate for every CPA run of both lines; claude_platform_v1.accounting.Ledger). The run's limits are
# the user's: the short calibration 8 HTTP, 10,000,000 actual-or-reserved tokens, $1.5, 20 minutes; the block 1,500
# HTTP, 60,000,000 tokens, $8, 4 hours of work (45 minutes of closeout apart).
CPA_BLOCK = 7            # the next pre-registered block after opus-rsi7's six: its arm order and seed (BLOCKS[7])
CPA_BUDGET = dict(ceiling_usd=10.0, ledger_file='/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3',
                  max_inflight=8, max_inflight_per_line=4)
CPA_LINE = 'opus'
CPA_LIMITS = dict(block=dict(usd=8.0, requests=1_500, tokens=60_000_000, seconds=4 * 3600),
                  calibration=dict(usd=1.5, requests=8, tokens=10_000_000, seconds=20 * 60))
CPA_ADMISSION_WAIT_SECONDS = 600     # a request waits this long at most for a shared ledger lane, then is not sent


def cpa_reservation(profile=None):
    """(usd, tokens) a CPA request holds in the shared ledger until it settles, as Codex's CPA client reserves: CPA
    does not enforce the output cap, so the whole context window at the dearest input rate plus the whole output cap."""
    profile = profile or PROFILE
    rates = profile.prices['long']
    dearest = max(v for k, v in rates.items() if k in ('input', 'cached_input', 'cache_write')
                  and isinstance(v, (int, float)))
    usd = (profile.context_window * dearest + profile.output_cap * rates['output']) / profile.prices['per_tokens']
    return usd, profile.context_window + profile.output_cap

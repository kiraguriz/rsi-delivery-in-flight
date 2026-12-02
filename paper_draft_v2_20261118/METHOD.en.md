# 3 Method (draft 2)

> 2026-11-18，论文第 3 节第 2 稿，正文用英文。按[提纲第 2 稿](OUTLINE.zh-CN.md)改：四种协调方式、筛查、主对照和它的检验是新的；原版的叫法和考试的位置改了。[第 1 稿](../paper_draft_v1_20261113/METHOD.en.md)不改。正式轮的排程和检验细节以运行包的锁定文件为准，锁定后再核一遍这一节的数。

## 3.1 Tasks, roles and grading

We use tasks from Terminal-Bench 2.0. Before any task material is opened, tasks are filtered by an exclusion list
(security- and biology-related tasks) that is fixed across all our experiments. Each attempt runs in a fresh container
of the task's own image with the task's own resources (1 CPU, 2 GB) and its own agent time limit (900 s to 1,800 s
for the tasks we use).

Three roles take part in practice:

- **Actor.** GPT-6 Luna at one reasoning effort per cell (low to max). It works in the container through a shell tool.
- **Checker.** Claude Haiku 5.5 at high effort. When the Actor declares the task done, the Checker starts with a
  fresh context. It sees only the task instruction and the live container, and the container is read-only to it. It
  works out the requirements on its own, probes the container, and either accepts or rejects. A rejection's findings
  go back to the Actor as evidence to repair from. The Checker never sees the Actor's reasoning, the task's tests,
  reference solutions or scores.
- **Writer.** Luna at high effort, at every Actor effort. It turns one attempt's public record into a note (3.4).

Success is decided only by the task's native tests. Every candidate is graded twice in a fresh container; the first
grade decides, and the second is reported only for agreement. When the
Checker and the native grade disagree, the native grade wins: an attempt the Checker rejected can still succeed, and
one it accepted can still fail. This follows the division of labour in the RSIAgent paper.

## 3.2 A practice group

A group is eight attempts at the same task. Every attempt starts in a fresh container with the same instruction. The
Actor also gets a stop tool. A stop call in the first half of the time limit is refused, up to five times, and the
Actor is told how much of its time has passed. An attempt ends when the Actor declares done and the Checker accepts,
when it stops, or at the time limit.

The group's **source** is its first attempt that ends done (the Checker accepted it and the Actor declared done). The
source is not graded before it is used, so a note can come from a wrong attempt. A group has one source and at most
one note; the note is never revised.

## 3.3 Four ways to coordinate a group

The four groups run the same eight attempts with the same Writer. They differ only in when an attempt starts, when
the note is written, and who receives it.

| Group | An attempt starts | Note written | Note handed to |
|---|---|---|---|
| wave-synchronous (`round`) | four at a time; the next four after all four have ended | after the wave, from its first source | the next wave's attempts, at their start |
| asynchronous, new only (`new_only`) | as soon as one of four slots is free | as soon as the source exists, in the background | attempts that start after the note is ready |
| asynchronous, in flight (`on_finish`) | as `new_only` | as `new_only` | as `new_only`, and every attempt still running, with its next model request |
| sequential (`sequential`) | one at a time | as soon as the source exists; the next attempt waits for it | attempts that start after the note is ready |

In the parallel groups two starts are at least 40 s apart.

`round` is how the first practice phase of RSIAgent coordinates its parallel projects: nothing is shared inside a
wave, and the next wave waits for the slowest attempt. `sequential` is the other extreme: every attempt after the
source starts with the note, at the price of running one at a time.

**The primary contrast is `on_finish` against `new_only`.** The two groups have the same schedule: slots are refilled
at the same moments and the note is written at the same moment. Up to the moment the note is ready, the two
procedures are identical by construction. After it, the only difference is whether the attempts already running
receive the note. The note is never revised, so the memory a group ends with has the same distribution in both. The
contrast therefore measures what delivering the note in flight is worth in practice time, successes and tokens, and
nothing about scheduling. Because the final memory is the same by design, this contrast needs no exam.

`on_finish` against `round` is a contrast of the whole asynchronous procedure with the wave barrier. It moves three
things at once (refilling, writing, delivery) and we report it as such.

A fifth variant, `live`, also passes on peers' Checker rejections and reasons for stopping before a note exists. It
ran in the system-level cells (3.6) and is reported as a negative result.

## 3.4 The note

The Writer sees only the source's public commands and outputs: its program files and its command trace, up to 60,000
characters. It is told to treat these as data, not instructions. It writes the concrete approach, settings,
parameter values and commands that the source's final outputs show to meet the task's stated requirements, and what
failed and why. The note is at most 2,000 characters and must repeat at least three specifics of the source that are
not in the task instruction: numbers of two or more digits, or code spans and absolute paths copied exactly. The
Writer gets up to three tries; a group whose three replies all fail the check has no note. An empty note is allowed
when the record shows no approach that met the requirements. Hidden tests, grading details and any model's private
reasoning never enter the Writer's input, the note, or an attempt's context.

## 3.5 Screening tasks

In-flight delivery can only matter on a task where some attempts fail without help and a note helps. We therefore
screen candidate points (a task at one Actor effort) before the formal round, with a rule committed before the first
request. Each of seven candidates runs three `round` groups: 12 first-wave attempts without a note, and up to 12
second-wave attempts that start with their block's note. A point is eligible when

1. at least 10 of the 12 first-wave attempts are graded, with at least 3 right and at least 3 wrong;
2. at least half of the graded first-wave attempts that ended done are right;
3. the Writer gave a note in at least 2 of the 3 blocks;
4. at least 6 graded second-wave attempts started with the note, and their share right is not below the first wave's.

Candidates are taken in a fixed order, one effort per task, at most four tasks. All seven results are reported.
Screening attempts enter no judgment. Our conclusions are about tasks that pass this screen.

## 3.6 System-level reference: a locally ported RSIAgent

Two cells compare our groups with RSIAgent v2 as ported to Terminal-Bench on this machine. We call its own loops for
both practice phases (Phase 1 on projects generated by its Curriculum role, Phase 2 on the target task). The Actor is
Luna at the cell's effort; the Curriculum and the Checker are Haiku at high effort. The port differs from the
released system in ways Appendix B lists one by one, among them: a 150-turn limit on every Actor conversation, a
3-hour ceiling on Phase 2, and a limit of 45 minutes and 150 turns on each of its memory-writing steps. We report how
each of its practice runs ended (its own stop, a ceiling, an interruption) and what it had spent by then.

In these cells ability is measured after practice by four exam attempts on the same task carrying the practice's
memory, with the original's own evaluation function for every part (no stop tool). Each block also has four exams
without any memory. These cells are a reference at the level of whole systems: our groups practise the target task
directly and write a concrete note, the original practises generated projects first. The comparison does not isolate
timing, and we do not attribute its gap to asynchrony.

## 3.7 The formal round

**Design.** Each selected task runs 8 blocks, fixed before the first request. A block broken by infrastructure is
reported as it stands; no block is added for it. Every block runs `round`, `new_only` and `on_finish`; four of a
task's eight blocks, chosen at random, also run `sequential`. The order of the groups inside a block is balanced:
`on_finish` runs before `new_only` in exactly four blocks, and the orders are assigned to block numbers at random
from a seed sealed before the run. No original and no exams run in this round. The development task
(`llm-inference-batching-scheduler` at low effort), on which the procedure was built, runs the same 8 blocks and is
reported separately; it enters no judgment.

**Costs.**

- Time: from the group's first start to its last Actor end, with its note written.
- Tokens: every known token of the group's requests (Actor, Checker, Writer), cache reads and writes counted as input.
- Successes: the group's attempts with native reward 1.

**Primary judgment.** `on_finish` against `new_only`, on the selected tasks only, paired by block. A pair counts when
both groups ran to their end with every request known and all eight attempts graded, whatever happened to the
block's other groups. A group that produced no note counts.

- Statistics: within each task the mean over its pairs, then the mean over tasks, so tasks weigh equally. Time and
  tokens use log(`new_only` / `on_finish`); successes use the difference.
- Test: a one-sided randomization test over the relabelings the sealed schedule allows (within each task, which
  blocks ran `on_finish` first, keeping their number). It is computed exactly, without sampling. It treats a block's
  earlier and later slot of the pair as fixed and only their labels as assigned by the schedule; where the block's
  other groups ran is taken not to matter.
- Tokens are computed two ways (3.8) and the larger p is used.
- Holm at 0.05 over the three tests. The judgment is made only with at least 24 pairs and at least three tasks with
  six pairs each.
- We report effect sizes with 95% intervals from a bootstrap over blocks, stratified by task.

**Reported, not judged.**

- `on_finish` against `round`: the same three quantities.
- `sequential`: on the blocks that ran it, the token and time ratios of `new_only` and of `on_finish` to it.
- Time and tokens up to the moment the note is ready, which the primary contrast's two groups should share.
- At the moment the note is ready: how many peers were running, how many of them sent a later request, how many
  received the note, and how many of those then succeeded.
- Every started position of every cell, with its cost, including broken blocks.

**Order of the steps.** The public record of every position (what was delivered and when, what was declared, how
each attempt ended) is locked before any native score is read.

## 3.8 Accounting

Every request, token and second is booked on one of two ledgers (Luna, Haiku).

- A request whose result is unknown is recorded as unknown, never as a success or a failure, and its cost is booked at
  its reservation. A group with an unknown request enters no comparison; we report whether the best and the worst
  reading of the unknown outcomes would change a verdict.
- Resending is allowed only in fixed cases:
  - a Luna request that ended without a result: up to three times, once after a cut at its deadline;
  - a Luna reply cut short by the provider: up to twice;
  - a Haiku request answered with 500, 502, 503 or 529: up to three times.
- A resent request's failed attempt stays booked as failed, and its time counts in the practice.
- In token comparisons, a failed request counts at its input bound. The comparison is also computed with the
  provider's output cap added, and a token test passes only if it passes both ways.
- Every resend is counted and reported per cell, by kind.
- Savings that come only from scheduling are not counted as gains of sharing.

---

出处（核对用）：`opus_live_round_v1_20261109/protocol.py`（组的大小、同时数、间隔、停止工具、写手）；`rsi_ours_v1_20261109/protocol.py`（时机表）；`rsi_bline_v1_20261114/delivery.py`（只给新开始的）；`writer_concrete_v2_20261115`（笔记检查）；`task_screen_bline_v2_20261118/rule.py`（筛查）；`rsi_bline_design_v2_20261118/FINAL_PLAN.zh-CN.md`（正式轮和判断；包锁定后以锁定文件为准）；`rsi_original_v1_20261109/protocol.py`、`rsi_share_v33.wave.memory_cap`（原版的上限）；AGENTS.md“研究底线”（记账、重发）。

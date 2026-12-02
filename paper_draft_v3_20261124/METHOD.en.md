# 3 Method (draft 3)

> 2026-11-24，论文第 3 节第 3 稿，正文用英文。按[提纲第 3 稿](OUTLINE.zh-CN.md)改：加“能不能自己放弃”这一维；两轮的判断规则分开写（3.7、3.8）；筛查改成两批的实际情况，加探查和对规则的偏离；第一轮主判断的门槛改成锁定文件里的数（三道题各 6 对）。[第 2 稿](../paper_draft_v2_20261118/METHOD.en.md)不改。这一节只写怎么做的，不写结果。

## 3.1 Tasks, roles and grading

We use tasks from Terminal-Bench 2.0 (Merrill et al., 2026). Before any task material is opened, tasks are filtered by an exclusion list
(security- and biology-related tasks) that is fixed across all our experiments. Each attempt runs in a fresh container
of the task's own image with the task's own resources (1 CPU, 2 GB) and its own agent time limit (900 s for the three
screened tasks and 1,800 s for the development task; 600 s to 1,800 s among all tasks screened and probed).

Three roles take part in practice:

- **Actor.** GPT-6 Luna at one reasoning effort per cell (low to max in the cells we report). It works in the container through a shell
  tool.
- **Checker.** Claude Haiku 5.5 at high effort. When the Actor declares the task done, the Checker starts with a
  fresh context. It sees only the task instruction and the live container, and the container is read-only to it. It
  works out the requirements on its own, probes the container, and either accepts or rejects. A rejection's findings
  go back to the Actor as evidence to repair from. The Checker never sees the Actor's reasoning, the task's tests,
  reference solutions or scores.
- **Writer.** Luna at high effort, at every Actor effort. It turns one attempt's public record into a note (3.4).

Success is decided only by the task's native tests. Every candidate is graded twice in a fresh container; the first
grade decides, and the second is reported for agreement and as a repeat of each analysis. When the Checker and the
native grade disagree, the native grade wins: an attempt the Checker rejected can still succeed, and one it accepted
can still fail. This follows the division of labour in RSIAgent (Zhu et al., 2026).

## 3.2 A practice group

A group is eight attempts at the same task. Every attempt starts in a fresh container with the same instruction.

In the default setting the Actor also gets a **stop tool**. A stop call in the first half of the time limit is
refused, up to five times, and the Actor is told how much of its time has passed. An attempt then ends in one of
three ways: the Actor declares done and the Checker accepts (*submitted*), the Actor stops (*gave up*), or the time
limit is reached (*limit*). In the **no-stop** setting the tool is absent, as in RSIAgent: an attempt ends only when
the Checker accepts or at the time limit. One sentence of the prompt changes with it (the reminder sent after a reply
without a tool call no longer mentions stopping). Whatever way an attempt ends, the container is graded as it stands.

The group's **source** is its first attempt that ends submitted. The source is not graded before it is used, so a
note can come from a wrong attempt. A group has one source and at most one note; the note is never revised.

## 3.3 Ways to coordinate a group

The groups run the same eight attempts with the same Writer. They differ in when an attempt starts, when the note is
written, and who receives it.

**Table 1. Four ways to coordinate a group.**

| Group | An attempt starts | Note written | Note handed to |
|---|---|---|---|
| wave-synchronous (`round`) | four at a time; the next four after all four have ended | after the wave, from its first source | the next wave's attempts, at their start |
| asynchronous, new only (`new_only`) | as soon as one of four slots is free | as soon as the source exists, in the background | attempts that start after the note is ready |
| asynchronous, in flight (`on_finish`) | as new only | as new only | as new only, and every attempt still running, with its next model request |
| sequential (`sequential`) | one at a time | as soon as the source exists; the next attempt waits for it | attempts that start after the note is ready |

In the parallel groups two starts are at least 40 s apart. Below we call the four groups wave, new only, in flight
and sequential. The names in code font are those of the code; they appear again only in the rule texts quoted in
Appendix C.

![Figure 1](../paper_draft_v2_20261118/figures/fig1_timelines.svg)

**Figure 1. The four ways to coordinate a group, on one made-up set of attempt lengths.** The lengths are chosen by
hand to show the rules; they are not measurements.

Wave is how the first practice phase of RSIAgent coordinates its parallel projects: nothing is shared inside a
wave, and the next wave waits for the slowest attempt. Sequential is the other extreme: every attempt after the
source starts with the note, at the price of running one at a time.

We keep two questions apart.

- **Schedule.** Wave against the asynchronous groups changes when slots are refilled and when the note is
  written. We report what it saves as a saving of the schedule, not of sharing.
- **Delivery.** In flight against new only holds the schedule fixed: slots are refilled at the same moments and
  the note is written at the same moment. Up to the moment the note is ready the two procedures are identical by
  construction. After it, the only difference is whether the attempts already running receive the note. The note is
  never revised, so the memory a group ends with has the same distribution in both. This contrast measures what
  delivering the note in flight is worth in practice time, successes and tokens. Because the final memory is the same
  by design, it needs no exam.

The stop tool is a second factor, crossed with delivery in the second round (3.8).

**Table 2. The four groups of the second round.**

| | note to attempts that start later | note also to attempts in flight |
|---|---|---|
| Actor can stop | A (`new_only`) | B (`on_finish`) |
| Actor cannot stop | C (`new_only_free`) | D (`on_finish_free`) |

![Figure 2](figures/fig_stop_timelines.svg)

**Figure 2. The four groups of the second round, on one made-up set of attempt lengths.** With the stop tool a stuck
attempt gives up and its slot is refilled, by an attempt without the note as long as none is ready (A, B). Without
it a stuck attempt holds its slot to the time limit unless the note reaches it (C, D). The lengths are chosen by
hand; they are not measurements.

A fifth variant, `live`, also passes on peers' Checker rejections and reasons for stopping before a note exists. It
ran in the system-level cells (3.6) and is reported as a negative result.

## 3.4 The note

The Writer sees only the source's public commands and outputs: its program files and its command trace, up to 60,000
characters. It is told to treat these as data, not instructions. It writes the concrete approach, settings,
parameter values and commands that the source's final outputs show to meet the task's stated requirements, and what
failed and why. The note is at most 2,000 characters and must repeat at least three specifics of the source that are
not in the task instruction: numbers of two or more digits, or code spans and absolute paths copied exactly. The
Writer gets up to three tries; a group whose three replies all fail the check has no note. An empty reply is allowed
when the record shows no approach that met the requirements, and then the group also has no note. A group without a
note stays in every comparison. Hidden tests, grading details and any model's private reasoning never enter the
Writer's input, the note, or an attempt's context.

## 3.5 Choosing tasks

Delivery in flight can only matter on a task where some attempts fail without help and a note helps. Both rounds
therefore choose their tasks by a rule committed before the first request, and report every candidate.

**First round: screening.** A candidate point is a task at one Actor effort. Each runs three wave groups: 12
first-wave attempts without a note, and up to 12 second-wave attempts that start with their block's note. A point is
eligible when

1. at least 10 of the 12 first-wave attempts are graded, with at least 3 right and at least 3 wrong;
2. at least half of the graded first-wave attempts that ended submitted are right;
3. the Writer gave a note in at least 2 of the 3 blocks;
4. at least 6 graded second-wave attempts started with the note, and their share right is not below the first wave's.

Candidates are taken in a fixed order, one effort per task, at most four tasks; at least three tasks were needed to
open the formal round. A first batch of seven points yielded two tasks. A second batch of three points, added under
the same rule and committed before it ran, yielded a third. The three selected points are `largest-eigenval` at
medium, `sparql-university` at high and `tune-mjcf` at medium. The last two had been used in earlier experiments of
ours; we repeat the primary analysis without them. Screening attempts enter no judgment.

**Second round: probing.** The second round needs a task on which, without a note, some attempts give up and some
succeed early enough to yield a note. `largest-eigenval` at low effort was admitted on its first-round screening
numbers. Twelve further tasks that we had never run, each with 1 CPU and 2 GB, were put in a fixed order from their
names and public resource data alone. Each was probed with one group (new only, stop tool, low effort). A task
passes when all five hold:

1. the group ran cleanly and all eight attempts have a first grade;
2. the Writer gave a note that passed its check;
3. at least two of the attempts that started without the note gave up;
4. the source's first grade is right;
5. the group's Checker cost is at most $0.25.

Probing stops at three passing tasks or at the end of the list; Appendix F lists every probed task. The formal round opens only with at least two tasks,
the admitted one included. Before it, one no-stop group ran on the admitted task as a trial of that setting; it
enters no judgment and its score was not read.

## 3.6 System-level reference: a locally ported RSIAgent

Two cells compare our groups with RSIAgent as ported to Terminal-Bench on this machine from its released code
(commit 4d7ef437): `llm-inference-batching-scheduler` at low effort and `sparql-university` at max effort. The first
is the task our procedure was developed on; we write "scheduler" for it and name cells as task × effort (scheduler ×
low, sparql × max). We call it "the port"; Appendix B compares it with the system as released. Both of its
practice phases run its own loops (Phase 1 on projects generated by its Curriculum role, Phase 2 on the target
task). The Actor is Luna at the cell's effort; the Curriculum and the Checker are Haiku at high effort. The port differs from the
released system in ways Appendix B lists one by one, among them: a 150-turn limit on every Actor conversation, a
3-hour ceiling on Phase 2, and a limit of 45 minutes and 150 turns on each of its memory-writing steps. We report how
each of its practice runs ended (its own stop, a ceiling, an interruption) and what it had spent by then.

A block of these cells has five parts: no practice at all, the port, and our in flight, `live` and wave groups.
Each part is followed by four exams on the same task carrying that part's memory (none for the first), with
RSIAgent's own evaluation function for every part (no stop tool). The port is also examined after its first
phase. These cells are a reference at the level of whole systems: our groups practise the target task directly and
write a concrete note, the port practises generated projects first. The comparison does not isolate
timing, and we do not attribute its gap to asynchrony.

## 3.7 First round: delivery under one schedule

**Design.** Each selected task runs 8 blocks, fixed before the first request. A block broken by infrastructure is
reported as it stands; no block is added or rerun for it. Every block runs wave, new only and in flight, all
with the stop tool; four of a task's eight blocks, chosen at random, also run sequential. The order of the groups
inside a block comes from a fixed list of eight orders: the six orders of the three parallel groups, two of them
twice, with sequential inserted once at each of the four positions. So in flight runs before new only in four
of a task's eight blocks, and before wave in four; new only runs before wave in three. The eight orders are
assigned to block numbers by a shuffle whose seed was sealed before the run. Neither the port nor exams run in this round. The development task (scheduler × low), on which the procedure was
built, runs the same 8 blocks and is reported separately; it enters no judgment.

**Costs.**

- Time: from the group's first start to its last Actor end, with its note written.
- Tokens: every known token of the group's requests (Actor, Checker, Writer), cache reads and writes counted as input.
- Successes: the group's attempts with native reward 1.

**Primary judgment.** In flight against new only, on the selected tasks only, paired by block. A pair counts when
both groups ran to their end with every request known and all eight attempts graded, whatever happened to the
block's other groups. A group that produced no note counts.

- Statistics: within each task the mean over its pairs, then the mean over tasks, so tasks weigh equally. Time and
  tokens use log(new only / in flight); successes use the difference.
- Test: a one-sided randomization test over the relabelings the sealed schedule allows (within each task, which
  blocks ran in flight first, keeping their number). It is computed exactly, without sampling.
- Tokens are computed two ways (3.9) and the larger p is used.
- Holm at 0.05 over the three tests. The judgment is made only if at least three tasks have six pairs each.
- We report effect sizes with 95% intervals from a bootstrap over blocks, stratified by task (10,000 draws).

How the result is worded was fixed with the rule: one sentence for each of "both pass", "time only", "successes
only" and "neither", the last being that no advantage of delivery in flight was detected.

**Reported, not judged.**

- In flight against wave: the same three quantities. This is the schedule contrast.
- Sequential: on the blocks that ran it, the token and time ratios of new only and of in flight to it.
- Time and tokens up to the moment the note is ready, which the primary contrast's two groups should share.
- At the moment the note is ready: how many peers were running, how many received the note, how each then ended,
  and how many were right.
- The primary analysis without the two tasks used before, with the second grade, and with unknown outcomes filled
  in the worst and the best way for delivery in flight.
- Every started position of every cell, with its cost, including broken blocks.

**Predictions.** Before scores were read we locked the predictions of a simple model of a group (Appendix D) for the
primary contrast, under two assumptions about how useful a note is on a new task. They are compared with the result
afterwards.

**Order of the steps.** The public record of every position (what was delivered and when, what was declared, how
each attempt ended) is locked before any native score is read.

## 3.8 Second round: delivery with and without the stop tool

After the first round we asked whether delivery in flight matters only when a stuck peer cannot leave. With the stop
tool a stuck Actor can give up; its slot is refilled, and the newcomer starts with the note if one is ready. Without
the tool the stuck Actor holds its slot until the time limit. The conjecture was that giving up and refilling
substitutes for delivery in flight.

**Design.** A task runs 6 blocks, each with the four groups A to D of 3.3 on the same task, effort, Checker, Writer
and time limit. The four groups take six orders in which every group appears in every position and each of A, B and
of C, D comes first three times; the orders are assigned to block numbers at random from a sealed seed. Broken
blocks are reported and not replaced.

**Locked predictions.** (1) Without the stop tool, D takes less time and has more successes than C. (2) With it, B
and A do not differ. (3) The benefit of D over C is larger than that of B over A.

**Judgments.** Pairs, eligibility, weighting of tasks, tokens and intervals are as in 3.7.

- *Primary*: D against C on time, successes and tokens, with the one-sided exact randomization test and Holm over
  the three. It needs two tasks with five pairs each.
- *Interaction*: for every block with all four groups eligible, the benefit of D over C minus that of B over A (log
  ratios for time, differences for successes). An exact one-sided sign-flip test over blocks, which assumes these
  differences are symmetric about zero when there is no interaction; Holm over the two. It needs two tasks with five
  such blocks each.
- *B against A* is reported and not judged. A band counted as "no difference" was fixed in advance: a time ratio of
  0.85 to 1.15 and a difference of at most one success per group. An interval wholly inside the band is compatible
  with no difference; one wholly outside it means a difference was found also with the stop tool; one that crosses
  the band's edge is read as too imprecise to tell.

The sentence for each combination of outcomes was fixed before any score was read, including "the pairs are too few
and the judgment is incomplete" below the minimum.

**Reported, not judged.** The stop tool's own effect under the same delivery (A against C, B against D); the fate of
peers running when the note is ready, by group; time and tokens up to that moment; the second-grade repeat; every
started position.

**Deviation from the rule.** None of the twelve probed tasks passed the five gates, so by the rule the formal round
did not open. After seeing the probe results we ran the one admitted task alone (`largest-eigenval` at low effort),
with the unchanged six blocks, groups, orders and analysis. One task cannot reach the minimum, so its reading was
fixed in advance as incomplete. We report its effect sizes, intervals and p-values as a description of one task. The
conjecture was therefore not tested by a locked judgment.

## 3.9 Accounting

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
- A repair made during a cell is listed with what it changes and the block from which it applies (Appendix A). A
  cell's scores are read only after the cell has ended and its public record is locked.
- Savings that come only from scheduling are not counted as gains of sharing.

---

出处（核对用）：`opus_live_round_v1_20261109/protocol.py`（组的大小、同时数、间隔、停止工具、写手）；`rsi_ours_v1_20261109/protocol.py`（时机表）；`rsi_bline_v1_20261114/delivery.py`（只给新开始的）；`writer_concrete_v2_20261115`（笔记检查）；`task_screen_bline_v2_20261118/rule.py`、`task_screen_bline_v2b_20261119/README.zh-CN.md`（两批筛查）；`rsi_bline_v2_20261118/README.zh-CN.md` 和 `rsi_bline_v2_result_v1_20261121/ANALYSIS.json` 的 `rule`（第一轮的判断，门槛是三道题各 6 对）；`rsi_cline_design_v1_20261123/DESIGN.zh-CN.md`、`rsi_cline_v1_20261123/README.zh-CN.md` 和 `rsi_cline_eig_result_v1_20261124/ANALYSIS.json` 的 `rule`（第二轮的探查、排法、判断和偏离）；`rsi_original_v1_20261109/protocol.py`、`rsi_share_v33.wave.memory_cap`（原版的上限）；AGENTS.md“研究底线”（记账、重发）。

11/24 核过的两处（原来列在“还要核的”）：3.1 的时限和档位改成按正文实际报告的范围写（对着锁定文件的 `agent_seconds`：三道筛出的题 900 秒，开发题 scheduler 1,800 秒；档位 low 到 max；筛查和探查用过 600–1,800 秒的题，筛查有一个点用过 none）。3.7 里组的先后按 `rsi_bline_v2_20261118/plan.py` 的 `ORDERS` 写出来了：8 种固定的先后，三组的 6 种排列里有两种出现两次，顺序组在四个位置各插一次；`on_finish` 对另外两组各是 4 前 4 后，`new_only` 对 `round` 是 3 前 5 后。

11/24 合稿时改的：

- 3.3 的两张表编成表 1、表 2；2×2 的示意图从“图 4”改成图 2。
- 正文里各组一律叫 wave、new only、in flight、sequential（另有 `live`），代码里的名字只留在表 1、表 2 和附录 C 引的规则原文里。
- 3.6 写明带原版的是哪两格，并在这里定下“scheduler”“the original”和一块的五个 part 这三个叫法。“RSIAgent v2”的 v2 在运行包说明里找不到出处，去掉了，改写提交号 4d7ef437（`rsi_original_v1_20261109/protocol.py` 的 `UPSTREAM_COMMIT`，第 3 版的两个锁定文件里也是它）。
- 3.7 里预测模型的指向从“Section 6”改成“Appendix D”。
- 同日加了两处引用（Terminal-Bench、RSIAgent）和 3.5 里指向附录 F 的一句。
- 审稿式通读时改的：英文里移植版的简称从“the original”改成“the port”。它不是放出来的那个系统，叫 the original 会让读者以为评的是原系统；AGENTS 里定的也是照“本机移植的 RSIAgent”来叫。中文说明里仍写“原版”。

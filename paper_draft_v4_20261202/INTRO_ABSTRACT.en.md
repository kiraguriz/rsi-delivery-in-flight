# Abstract and 1 Introduction (draft 4)

> 2026-12-02，摘要和引言第 4 稿，正文用英文。主句是用户 12/02 定的窄句（[提纲第 4 稿](OUTLINE.zh-CN.md)）。数都来自已提交的总结、补充和分析文件，出处在文末；没有读新的分数，没有新的运行。[第 3 稿](../paper_draft_v3_20261124/INTRO_ABSTRACT.en.md)不改。

Title: **Should a Note Reach Attempts Still in Flight? Randomized Evidence from Parallel Practice of Self-Improving Agents**

## Abstract

Agents that improve themselves by practice keep what they learn as text, and running attempts in parallel is the
usual way to practise faster. When one of several parallel attempts at the same task succeeds, should its recipe
reach the attempts that are still working? Earlier comparisons of synchronous and asynchronous practice, ours
included, changed the schedule and the delivery together and measured whole groups, in which delivery touches only a
few attempts. We change one factor at a time within each comparison, commit each round's rules before its first
request (the exceptions are documented), and lock each public record before its scores are read. In Rounds 4 and 5 of seven, the
peers still working when a note became ready were split at random, inside their group, into those assigned to
receive the note with their next request and those that do not receive it in this attempt. On two configurations
chosen after earlier results had been seen (two tasks at low effort, with GPT-6 Luna as the Actor and Claude Haiku 5.5
as the Checker), without a stop tool, of 117 randomized peers those assigned to receive
the note were right 38 percentage points more often by the first native grade (96.0% against 58.2%, tasks weighted
equally; 95% interval 25–51; taken alone, the difference stands only on the development task), and under a procedure
with a Checker and a time limit they took 0.35 times as long from the note to the end of their attempt (geometric
mean over the two tasks of the ratio of mean times; 0.28–0.44). With a stop tool, on three configurations chosen the same way, the share right was 44 points higher
(34 among peers already partway through, computed after the fact), and a shorter time was not confirmed. On whole
groups of eight attempts, two rounds with tests fixed in advance detected no difference (a time ratio of 1.01 in the
first; 0.63 and 0.51 more successes per group, p = 0.24 in each, after Holm correction in the first). Whether the effect holds on
configurations chosen by a rule committed in advance could not be tested: the screen selected none of 14 new points.
A second screen, with Muse Ember as Actor and Writer and the Checker unchanged, selected one of 43; two were needed.
Against a local port of RSIAgent, our groups used 11–17% of the practice time and 29–38% of the tokens in two cells,
with no fewer exams right in one cell and, by the locked rule, fewer in the other, where exams were at their ceiling.
Most of that gap lies in the step from the port to our own wave-synchronous group, which changes what is practised,
what is written and other parts of the system at once; we do not attribute it to timing. Wherever a note is reused,
it is on the task it came from, with one Actor model.

## 1 Introduction

An agent can get better at a kind of task without any change to its weights, by practising and keeping what it
learned as text: reflections, insights, skills, or a recipe that worked. Practice costs time, and the obvious way
to buy time is to run several attempts in parallel. The two ideas meet in a simple question. When several agents
practise the same task side by side and one of them succeeds, when should the others learn of it?

RSIAgent, a recent system for recursive self-improvement (Zhu et al., 2026), answers "after the wave". In its first
practice phase, parallel projects start from the same memory, share nothing while they run, and write their
experience only when the whole wave has been judged. The natural alternative does not wait: a free slot is refilled
at once, the first success is written up at once, and the note goes to everyone, including attempts that are in the
middle of their work. Comparisons of the two, our own earlier ones among them, move three things together.
Refilling slots and writing the note early are a matter of schedule. Only the third, handing the note to attempts in
flight, is sharing in the sense that one agent's result changes what another is doing.

We first took the three apart and measured whole groups. A group is eight attempts at one Terminal-Bench 2.0 task
(Merrill et al., 2026), at most four at a time. A Checker accepts or rejects what an Actor declares done, and a
Writer turns the first accepted attempt into one concrete note that is never revised. In Round 1, not waiting for the
wave took 0.78 of the time of wave-synchronous practice; with the schedule held fixed, delivery alone changed the time
by a factor of 1.01 (0.92–1.12), so the saving we measured came with the change of schedule, though a small effect of
delivery on time is not excluded. Delivery in flight did not show a benefit on whole
groups in two rounds with tests fixed in advance (Rounds 1 and 3), and a round built to show that it helps only when a
stuck peer cannot leave (Round 2) did not support that condition (Table 1).

A whole group is a blunt instrument for this question. Delivery in flight can change only the attempts that are
running at the moment the note is ready, about three per group in our runs. The delivery rule treats the other
attempts alike under both procedures: the source and any attempt that ended before the note are untouched, and those
that start after the note begin with it under both. Their start times, load and outcomes can still shift with what
the peers do. The variation of whole groups is large by comparison:
on one round the paired differences in successes had a standard deviation of about 2.9 per group, so a difference of
half a success would need some 200 pairs. The tasks differed as well: the whole-group rounds pooled tasks on which
peers often succeeded on their own. Rounds 4 and 5 therefore measure the peers directly, on configurations where
earlier rounds had seen peers without the note fail often. At the moment the note is ready, the peers still working
are split by a sealed random number into two halves. One half is assigned to receive the note with its next model
request. The other half does not receive it in this attempt. Attempts that start later all begin with the note. Both
halves face the same note, at the same moment, from the same source.

Inside each round, the rules, the sentence for every outcome and the minimum numbers were committed before its first
request. Public records (what was delivered and when, what each attempt declared, how it ended) were locked before the
scores they cover were read: per cell, per probe batch, and per group in the screens of Rounds 6 and 7. Every started position is
reported. Section 3.10 lists the exceptions: Round 2 ran its first task alone against its own rule, and admitted its
second task after a change to the Writer's check made once the scores of five probes had been read; Round 4 added a
check after the public outcomes of its first point had been seen and before any score was read; in Round 6 an
environment defect found during the screen led us to skip one task's second pass; and in Round 7 three faults in our
own code were repaired during the screen, and each group they broke was replaced once. Table 1 lists the main judgments
fixed in advance in the seven rounds and in the two system-level cells, and how they came out.

**Table 1. Main judgments fixed in advance, and their outcomes.** Ratios below 1 mean the first-named arm used less.
Intervals are 95%; p-values are one-sided and raw unless marked Holm. Rounds 4 and 5 compare randomized peers; the
other rows compare whole groups or whole systems.

| Round | What is compared | Where | n | Result | Verdict |
|---|---|---|---|---|---|
| 1 | Whole groups: in flight against new only (stop tool) | 3 screened tasks | 24 pairs | time 1.01 (0.92–1.12); successes +0.63 per group (−0.13 to 1.38; Holm p 0.24); tokens 1.01 | not passed |
| 2 | Whole groups: stop tool × delivery, 2×2 | 2 tasks | 11 pairs | without the stop tool: time 0.83 (0.69–1.07), successes +1.5 (0.48 to 2.55; Holm p 0.09), tokens 0.75 (0.60–1.00); with it: successes +2.03 (1.03 to 2.95) | conjecture did not hold |
| 3 | Whole groups: in flight against new only, successes (stop tool) | 4 points | 26 pairs | +0.51 per group (−0.60 to 1.57; p 0.24) | not passed |
| 4 | Peers in flight, randomized in the group (stop tool) | 3 points | 133 peers | right 92.3% against 48.2%, +0.44 (0.32 to 0.57; p ≈ 9×10⁻⁹); time to end 0.71 (0.53–0.94; locked test p 0.109) | share right passed; time not |
| 5 | Peers in flight, randomized in the group (no stop tool) | 2 points | 117 peers | right 96.0% against 58.2%, +0.38 (0.25 to 0.51; p = 1.6×10⁻⁶); time to end 0.35 (0.28–0.44; p = 5×10⁻⁶) | both passed |
| 6 | Screen of new configurations, then a test like Round 5's | 9 tasks not run by Luna before | 14 points | 0 selected; 2 were needed | not tested |
| 7 | Same, with Muse Ember as Actor and Writer | 39 tasks not run by Muse as Actor | 43 points | 1 selected; 2 were needed | not tested |
| port | Our two variants against the ported RSIAgent | scheduler × low | 7 pairs | time 0.13, 0.11; tokens 0.38, 0.29; exams right 28/28, 25/28 against 19/28 | passed |
| port | Same | sparql × max | 6 and 3 blocks | time 0.14, 0.17; tokens 0.32, 0.35; exams right 23/24, 23/24 against 12/12 | costs passed; exams read as fewer |

Round 2's verdict is the reading of the first grade; by the second grade the interval of the stop-tool contrast
reaches the band counted as no difference, and the reading is "too imprecise"; neither grading supports the
conjecture. The table gives each round's main judgment; the others fixed in advance (Round 2's interaction and its
two judgments on new tasks only, Round 3's step 2, the port cells' ablation and paired readings) are reported in
Sections 5 and 7. In Round 4 the interval of time is a
bootstrap of the ratio of means, while the locked test compared sums of remaining seconds over halves of unequal size
(69 and 64 peers); the check with group sizes fixed gave p = 0.023, and the rule required both (4.2). The
configurations of Rounds 4 and 5 were chosen after the results of earlier rounds had been seen (3.10). The two port
cells changed rules while practice times were visible and are not strictly confirmatory (Section 8). "Not run by Luna
before" means not found in the records we checked (3.7).

What we found:

- **On two selected configurations, peers assigned to the note did better.** Without the stop tool, randomized peers
  assigned to receive the note were right 38 points more often and ended their attempt in 0.35 of the time. Both
  points lie in the same direction; taken alone, the difference in the share right stands only on `scheduler`, the
  development task.
- **With the stop tool, the share right but not time.** On three configurations the share right was 44 points higher.
  About a quarter of those peers had started 5 to 24 s before the note was ready, nearly all of them refilled into the
  source's slot while the Writer was writing; among peers already partway through, the difference was 34 points
  (computed after the fact), carried by two of the three points. A shorter time was not confirmed.
- **Time here is bounded by the procedure.** The time from the note to the end of an attempt depends on the Checker
  and the time limit: 59–82% of the remaining time of peers without the note came from attempts that ran to the limit.
  It is not the time to a correct solution.
- **No difference was detected on whole groups.** Round 1 detected no difference in time, successes or tokens per group
  of eight, and Round 3 none in successes (its time ratio, 1.07, was reported and not judged). The randomized comparison concerns the peers taking part in it, who share
  slots and machines with the rest of the group, on configurations chosen for it; it does not say what a whole group
  gains.
- **New configurations: not tested.** A screen with rules written down in advance took nine tasks not run by Luna
  before, in an order fixed by a seed, and tried 14 task-and-effort points. None passed. Most usable points were solved
  by every attempt or by none; environment and infrastructure faults, a group without a source, the gates (Checker
  cost among them) and grading instability account for the rest. This describes the pool; it is not a rate. A second
  screen took the same rules to Muse Ember as Actor and Writer, with Haiku still the Checker, on 39 tasks Muse had not
  run as Actor, and tried 43 points; it selected one, where two were needed. At low effort Muse solved most tasks
  outright: in the 29 groups that passed all five gates, 4 of 80 peers were wrong without the note. Neither screen
  says anything against the effect.
- **In Round 1 the schedule saved time.** On three screened tasks, the asynchronous procedure with delivery in flight
  took 0.78 of the time of wave-synchronous practice, with no difference detected in successes or tokens (a contrast
  named in the plan, outside the primary test). The saving came with the schedule; delivery alone was not shown to
  change time (1.01, 0.92–1.12). Without delivery in flight,
  the asynchronous procedure had 0.79 fewer successes per group than waves (computed after the fact).
- **Against a ported RSIAgent.** In two cells our groups needed 11–17% of the practice time and 29–38% of the tokens
  of a local port of RSIAgent. In one cell they had no fewer exams right afterwards. In the other the exam was at its
  ceiling without any memory, and each of our variants missed one exam of 24, which the rule fixed in advance reads as
  fewer than the port. Most of the tabulated gap lies in the step from the port to our own wave-synchronous group,
  which changes what is practised, what is written, the stop tool and other parts of the system at once; the breakdown
  does not say which of them matters. We do not attribute it to asynchrony.

Two recent multi-agent systems have measured sharing during execution and found it valuable. In DeLM (Mao et al.,
2026), agents that publish findings as they arise finish long coding tasks faster, and the speed-up vanishes when
publication is held back until a subtask is complete. In AgentRadio (Ren et al., 2026), a team that hears teammates'
messages while working resolves more questions than the same team hearing them only between phases. In both, the
agents divide one piece of work and the benefit is explained by dependence between their parts. Parallel practice is
a different case: the attempts are independent tries at the same task, and what can be passed on is a finished
recipe. On the selected configurations where we randomized peers inside their groups, we find a benefit for the
peers assigned to receive the note; on whole groups we detected none, and new configurations remain untested.

Our contributions are:

1. a framework in which wave-synchronous, asynchronous and sequential practice of one task use the same attempts,
   models and Writer, so that schedule, delivery and the stop tool can be changed one at a time;
2. a within-group randomization of the peers in flight, which measures delivery where it can act and detected an
   effect at the level of peers where whole-group tests in earlier rounds had detected none;
3. seven rounds with rules committed in advance and their exceptions documented, reported with their negative results,
   including two screens for new configurations, with two Actor models, that selected none and one;
4. a system-level comparison with a ported RSIAgent, broken down by step.

The scope is narrow. The positive result is a pooled effect over two configurations chosen after earlier results
were seen (three with the stop tool), carried in the share right mainly by the development task, with one Actor
model, one Checker model and one benchmark, and a note is reused only on the task it came from.

Code, the rules locked before each round, the public records and the analyses are at
https://github.com/kiraguriz/rsi-delivery-in-flight. Task tests, model conversations and the text of the notes are
not included.

---

出处（核对用）：

- 摘要和表 1 第 4、5 行，“Peers that receive the note do better”“With the stop tool”：[F 线总结](../rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md)“结论”“每个点”“收尾用的时间”和[补充 1](../rsi_fline_result_v1_20261128/SUMMARY_ADDENDUM_1.zh-CN.md)；[E 线总结](../rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md)“结论”“每个点”和[补充 1](../rsi_eline_result_v1_20261127/SUMMARY_ADDENDUM_1.zh-CN.md)第 1 节（31 个刚补位的同伴；做到一半的 52/57 对 27/45，等权 +0.34，事后的描述）。
- “Time here is bounded”：F 线补充 1 第 3 节（不送一边剩余时间 scheduler 82%、largest-eigenval 59% 来自做到时限的人）。
- 表 1 第 1 行和“The schedule saves time”：[B 线总结](../rsi_bline_v2_result_v1_20261121/SUMMARY.zh-CN.md)；第 3 稿结果表 3、表 5。第 2 行：[C 线两道题合判](../rsi_cline_lste_result_v1_20261125/SUMMARY.zh-CN.md)“结论”。第 3 行：[D 线总结](../rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md)“结论”。第 6 行：[G 线总结](../rsi_gline_result_v1_20261201/SUMMARY.zh-CN.md)和[补充 1](../rsi_gline_result_v1_20261201/SUMMARY_ADDENDUM_1.zh-CN.md)。第 7 行和发现里 Round 7 的几句：[H 线总结](../rsi_hline_result_v1_20261204/SUMMARY.zh-CN.md)和[补充 1](../rsi_hline_result_v1_20261204/SUMMARY_ADDENDUM_1.zh-CN.md)（29 组、80 人、错 4 人；“不说明 Muse 上没有这个效应”照补充 1 第 4 节）。移植版两行：第 3 稿第 7 节表 9。
- “about three per group”：F 线整组表（落板时平均在途 2.85、3 人），E 线补充 1 第 2 节（chess-best-move 3.7 人）。“standard deviation of about 2.9 … some 200 pairs”：D 线总结（配对差的标准差约 2.9 次，测出半次约要 200 对）。
- “Most points were either solved by every attempt or by none”：G 线补充 1 第 3 节。
- DeLM、AgentRadio 的说法照第 3 稿（11/24 对着原文核过），最后一句改成这一稿的结论。

第 4 稿改了什么（对第 3 稿）：

- 主句换成用户定的窄句；摘要和引言整段重写。
- 加表 1（主表）：每一项事先定的判断一行，和移植版比的两格也在里面（照用户选项里的“放在主表”）。方法里的两张表顺延成表 2、表 3。
- 排法（0.78 倍）从主结果降为发现里的一条。
- “Where delivery helped, peers were stuck”那一条删了：那是读分后的描述，现在由 Round 4、5 的随机比较取代。
- 题目给了一个工作用的，候选见 REVIEW_NOTES。

核对后改的（12/02）：Neon、Astra 各做了一次只读核对，Claude 逐条对着原始文件核过再改；逐条的意见、核对结果和改在哪里见 [REVIEW_CHECK.zh-CN.md](REVIEW_CHECK.zh-CN.md)，两份原报告在 [review_20261202/](review_20261202/)。
这一节改的主要是：Round 4、5（不是“最后两轮”）；“分到送达”；摘要补齐主句的限定；规则锁定按实际批次写、例外照列；排法和移植版差距的归因各收窄一步；表 1 改成“各轮主要判断”、注明 p 的口径。

题目（12/02）：用户说“题目你想一个，署名我看看情况”。Claude 定了现在的题目，原来的工作题目和另一个候选不再用，理由见 [REVIEW_NOTES](REVIEW_NOTES.zh-CN.md) 第 2 条。署名还没定。

H 线写进来（12/04，用户：“好，写进去吧”）：主句那一段原文不动，摘要在它后面加一句 Round 7（1/43）；“六轮”改成“七轮”；锁定和例外各加 Round 7；表 1 加第 7 行；“New configurations: not tested”加 Round 7 的几句；贡献第 3 条改成两次筛查。口径照 H 线补充 1 第 4 节：不写“Muse 上没有效应”“适合的题很少”，也不把 1/43 当比例。

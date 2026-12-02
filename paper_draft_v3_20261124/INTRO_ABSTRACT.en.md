# Abstract and 1 Introduction (draft 1, on an unconfirmed main sentence)

> 2026-11-24，摘要和引言第 1 稿，正文用英文。**主句是 Claude 起草的，还没有经用户确认；用户回话后按他的话改。** 现在用的主句见[提纲第 3 稿](OUTLINE.zh-CN.md)：不等整波的做法比按波同步省时间（0.78 倍），省下的时间来自排法；送达的好处在筛出的三道题上没测出来，在两道题的低档位上看到了。数都来自已提交的总结和分析文件，出处在文末；没有读新的分数，没有新的运行。

## Abstract

Agents that improve themselves by practice build a memory from their own attempts, and running attempts in parallel
is the usual way to practise faster. In systems such as RSIAgent a parallel wave must end before the memory is
updated. Asynchronous alternatives change three things at once: a free slot is refilled at once, a note is written as
soon as one attempt has succeeded, and the note is handed to attempts that are still working. We take them apart. On
a given task, with the same eight attempts and the same models, we change one thing at a time, fix every rule before
scores are read, and test on tasks chosen by a screen committed in advance. On three such tasks, not waiting for the
wave took 0.78 of the time of wave-synchronous practice (95% interval 0.69–0.87), with no difference detected in
successes or tokens. Taking away only the delivery to working attempts left the time unchanged (1.01, 0.92–1.12): the saving
belongs to the schedule. With the note given only to attempts that start later, fewer attempts ever held it than
under waves, and 0.79 fewer per group of eight succeeded (computed after the fact). A benefit of delivery in flight
was not detected on the screened tasks. It appeared on two tasks at low effort, as about 0.6 of the time or about
two more successes per group; one is the task the procedure was developed on, the other a single task below the
minimum for a judgment. There, many peers were stuck or about to give up when the note became ready. Against a local
port of RSIAgent our groups used 11–17% of the practice time and 29–38% of the tokens, a gap that comes mostly from
what is practised and not from timing. Every experiment reuses a note on the task it came from, with one Actor model.

## 1 Introduction

An agent can get better at a kind of task without any change to its weights, by practising and keeping what it
learned as text: reflections, insights, skills, or a recipe that worked. Practice costs time, and the obvious way
to buy time is to run several attempts in parallel. The two ideas meet in a simple question. When several agents
practise the same task side by side and one of them succeeds, when should the others learn of it?

RSIAgent, a recent system for recursive self-improvement (Zhu et al., 2026), answers "after the wave". In its first practice phase,
parallel projects start from the same memory, share nothing while they run, and write their experience only when the
whole wave has been judged. A wave lasts as long as its slowest member. The natural alternative does not wait: a
free slot is refilled at once, the first success is written up at once, and the note goes to everyone, including
attempts that are in the middle of their work. Comparisons of the two, our own earlier ones among them, move three
things together. Refilling slots and writing the note early are a matter of schedule. Only the third, handing the
note to attempts in flight, is sharing in the sense that one agent's result changes what another is doing. That a
schedule without barriers saves wall-clock time has been known since asynchronous optimisation; it says nothing
about sharing.

Two recent multi-agent systems have measured sharing during execution and found it valuable. In DeLM (Mao et al., 2026), agents that
publish findings as they arise finish long coding tasks faster, and the speed-up vanishes when publication is held
back until a subtask is complete. In AgentRadio (Ren et al., 2026), a team that hears teammates' messages while working resolves more
questions than the same team hearing them only between phases. In both, the benefit is explained by dependence
between the agents' pieces of work. Parallel practice is a different case: the attempts are independent tries at the same task, and what
can be passed on is a finished recipe. Whether delivery in flight is worth anything there, once the schedule is held
fixed, is the question of this paper.

We study it in a deliberately plain setting. A group is eight attempts at one Terminal-Bench 2.0 task (Merrill et al., 2026), at most four
at a time. A Checker accepts or rejects what an Actor declares done, and a Writer turns the first accepted attempt
into one concrete note that is never revised. Four ways of coordinating a group use the same attempts, models and
Writer: in waves, asynchronously with the note given only to attempts that start later, asynchronously with the
note also delivered to attempts in flight, and one attempt at a time. The two asynchronous groups are identical up
to the moment the note is ready, so their difference is delivery alone. A second factor, crossed with delivery, is
whether a stuck Actor may give up. Rules, minimum numbers of pairs and the sentence for every outcome were fixed
before scores were read; the tasks for the confirmatory round were chosen by a screen committed in advance; public
records were locked before grading was opened; and every started position is reported.

What we found is mostly a measurement of where the time goes.

- **The schedule saves time.** On three screened tasks the asynchronous procedure took 0.78 of the time of
  wave-synchronous practice, with no difference detected in successes or tokens, and about 0.4 of the time of
  practising one at a time, for a quarter more tokens.
- **Delivery in flight did not, on those tasks.** With the schedule held fixed, delivering the note to attempts in
  flight changed neither time (1.01) nor tokens, and its 0.63 more successes per group did not pass the test. The
  judgment fixed in advance did not pass, and we report it as such.
- **The schedule has a price that delivery repays.** Refilling at once starts attempts before any note exists. With
  the note given only to later starts, fewer attempts held it than under waves, and fewer succeeded. Delivery in
  flight brings the share back above that of waves on the two screened tasks where most groups produced a note.
- **Where delivery helped, peers were stuck.** On the development task at low effort, and on one further task run
  with and without the stop tool, peers that were still working when the note became ready often failed without
  it, by giving up or by running to the time limit (13 of 30, 4 of 10 and 10 of 19 were right), and seldom with it
  (24 of 26, 14 of 19 and 15 of 16). On the tasks where no benefit was
  detected, such peers were succeeding on their own or there was rarely a note to deliver. These are descriptions:
  the round designed to test the condition found no second task and its judgment is incomplete.
- **Against a ported RSIAgent.** In two cells our groups needed 11–17% of the practice time and 29–38% of the
  tokens of a local port of RSIAgent. In one cell they had no fewer exams right afterwards. In the other the exam was
  at its ceiling without any memory and each of our variants missed one exam of 24, which the rule fixed in advance
  reads as fewer than the port. Most of the gap arises between the port and our own wave-synchronous group, that is,
  from what is practised and written.
  We do not attribute it to asynchrony.

Our contributions are a framework in which one thing is changed at a time, a multi-task comparison with rules fixed
in advance in which the schedule's saving is confirmed and delivery's is not, a description of when delivery in
flight reaches someone it can help, and a system-level comparison with a ported RSIAgent broken down by step. The
scope is narrow: a note is reused on the task it came from, with one Actor model and one benchmark, and the benefit
of delivery has not been confirmed on tasks chosen in advance.

---

出处（核对用）：

- 摘要和“The schedule saves time”：[结果稿](RESULTS.en.md)表 3（0.78，0.69–0.87；做对 −0.17；token 1.04）和“Sequential”一段（0.40、0.41 倍用时，1.29、1.24 倍 token）。
- “Delivery in flight did not”：表 5（1.01，0.92–1.12；+0.63，p = 0.079，Holm 0.24；token 1.01）。
- “The schedule has a price”：表 3 第二行（事后算的，−0.79，−1.46 至 −0.13；`new_only` 对 `round` 的块内先后是 3 前 5 后）和表 7。
- “Where delivery helped”：5.2、5.3 节和表 8；“about 0.6 of the time or about two more successes”对应 scheduler × low 的 0.59 倍、+2.0 次，largest-eigenval × low 不带停止工具的 0.65 倍、+1.0 次和带停止工具的 +2.4 次。
- “Against a ported RSIAgent”：[第 7 节](SYSTEM_AND_LIMITS.en.md)表 9、表 10（用时 0.13／0.11 和 0.14／0.17，token 0.38／0.29 和 0.32／0.35；考试 28/28、25/28 对 19/28，另一格到顶）。
- DeLM、AgentRadio 的说法见[相关工作稿](RELATED_WORK.en.md)，这次对着原文核过。

写的时候留意的两处：“with no fewer exams right in one cell”指 scheduler × low 那一格锁定的读法；sparql × max 那一格按锁定的规则读作“考试比原版少”（23/24 对 12/12），正文第 7 节照实写了，引言里只说“另一格到顶”，定稿时看要不要把这半句写得更直白。

11/24 合稿时改的：

- 图表按出现的先后重排（旧表 1、2、5、6、7、8 → 表 3、5、7、8、9、10），上面的出处已是新号。
- 措辞收紧三处：“successes and tokens unchanged”改成“no difference detected in successes or tokens”（实测每组少做对 0.17 次，−0.88 至 0.54；token 1.04 倍，0.89–1.23，是没测出差别，不是不变；提纲的主句同步改了）；“pre-registered”改成“fixed in advance”（规则是读分前锁在仓库里的，没有对外登记）；“On one task”改成“On a given task”。
- 同日加了四处引用（RSIAgent、DeLM、AgentRadio、Terminal-Bench），条目在[参考文献表](REFERENCES.md)。
- 审稿式通读时改的：引言里对移植版那一条，max 那一格考试的半句照锁定的读法直说了（“另一格到顶”改成：不带记忆时考试就到顶，我们两个版本各错 1/24，按事先定的规则读作比移植版少）；简称“the original”改成“the port”。

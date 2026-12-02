# 4–6 Results (draft 1)

> 2026-11-24，论文第 4–6 节第 1 稿，正文用英文，按[提纲第 3 稿](OUTLINE.zh-CN.md)写。数都来自已提交的总结和 ANALYSIS.json，出处列在文末；没有读新的分数，没有新的运行。标了“after the fact”的数是读分以后从已有的组记录算的，不是锁定的分析。表号、图号 11/24 合稿时按出现的先后排过（方法里的两张表是表 1、表 2）。

Throughout, a group is eight attempts at one task (3.2), and wave, new only, in flight and sequential are the four
ways to coordinate it (Table 1). Ratios below 1 mean the first-named group used less. Intervals
are 95% bootstrap intervals over blocks, stratified by task; tasks weigh equally. "Right" is the first native grade.

## 4 The schedule

The first round ran three screened tasks for eight blocks each: `largest-eigenval` at medium effort,
`sparql-university` at high and `tune-mjcf` at medium. All 24 blocks were whole: 672 attempts (576 in the three parallel
groups, 96 sequential), every one graded, no unknown request.

**Table 3. Asynchronous groups against wave-synchronous practice (24 pairs).**

| Contrast | Time | Successes per group | Tokens |
|---|---|---|---|
| in flight / wave | 0.78 (0.69–0.87) | −0.17 (−0.88 to 0.54) | 1.04 (0.89–1.23) |
| new only / wave (after the fact) | 0.76 (0.69–0.84) | −0.79 (−1.46 to −0.13) | 1.03 (0.89–1.18) |

| Task | Time, in flight / wave | Time, new only / wave | Right of 64: wave, new only, in flight |
|---|---|---|---|
| `largest-eigenval` | 0.84 (faster in 5 of 8 blocks) | 0.87 (6 of 8) | 50, 46, 54 |
| `sparql-university` | 0.75 (8 of 8) | 0.77 (8 of 8) | 55, 52, 57 |
| `tune-mjcf` | 0.74 (7 of 8) | 0.67 (8 of 8) | 35, 23, 25 |

Refilling a free slot at once and writing the note as soon as a source exists takes about three quarters of the
time of waiting for each wave, on every task, at about the same token cost. The first row is the contrast our plan named
(one-sided p = 0.0007, outside the corrected family of the primary judgment). It changes three things at once:
refilling, the time the note is written, and delivery in flight. That the time saving does not come from delivery
follows from the primary contrast of Section 5, in which delivery alone changes the time by a factor of 1.01. The
second row, computed after the fact, shows the same directly: without delivery in flight the saving is as large. We
therefore report this saving as a saving of the schedule. The order
of the groups inside a block was balanced for the first row but not for the second: new only ran before wave in
three of a task's eight blocks.

The schedule has a price that the first row hides. Under wave-synchronous practice the second wave starts only after
the first has ended, so its four attempts start with the note whenever the first wave produced one. Under the
asynchronous schedule a slot is refilled at once, often before any note exists. With the note given only to attempts
that start later, the asynchronous group had 0.79 fewer successes per group than the wave-synchronous one (after the
fact; the interval excludes zero). With delivery in flight the difference was −0.17. `tune-mjcf` shows it most
clearly: wave-synchronous practice had 35 right of 64 against 23 and 25, and 12 of its 64 attempts held a note
against 3 of 64 in either asynchronous group (Table 7).

**Sequential.** On the 12 blocks that also ran one attempt at a time, the two asynchronous groups took 0.40 and 0.41
of the sequential time (intervals 0.34–0.48 and 0.36–0.47) and 1.29 and 1.24 times its tokens, with the same number
of successes (63 and 64 against 64, of 96).

**Development task.** On scheduler × low (7 pairs, reported apart), in flight
against wave took 0.54 of the time (0.39–0.77) with 1.43 more successes per group (−0.14 to 2.57) and 1.04 times the
tokens.

**Earlier cells.** Before the first round, four cells compared the whole asynchronous procedure with one that shares
after each wave, in paired blocks. They move schedule and delivery together and are reported as such.

**Table 4. Earlier cells: in flight against wave.**

| Cell | Pairs | Time ratio | Right | Locked test |
|---|---|---|---|---|
| scheduler × medium | 20 | about one half (shorter in 17 of 20) | 149 against 107 | passed |
| scheduler × low, first cell | 6 | 0.33 | 44/48 against 18/48 | passed |
| scheduler × low | 7 | 0.61 | 43/56 against 29/56 | time passed; successes did not (p = 0.0625) |
| sparql × max | 6 | 0.78 | 47 against 47 | did not pass (p = 0.078) |

## 5 Delivery

### 5.1 The primary judgment did not pass

**Table 5. In flight against new only, three screened tasks, 24 pairs.**

| Endpoint | Effect | 95% interval | One-sided p | Holm |
|---|---|---|---|---|
| Time | 1.01 | 0.92–1.12 | 0.61 | 1.00 |
| Successes per group | +0.63 | −0.13 to 1.38 | 0.079 | 0.24 |
| Tokens | 1.01 | 0.91–1.13 | 0.60 | 1.00 |

By the reading fixed with the rule, no advantage of delivery in flight was detected in time or in successes. The
interval for time is narrow: a saving of more than 8% is excluded. Filling in unknown outcomes changes nothing,
because there were none.

| Task | Time ratio | Blocks in flight was faster | More right per group | Peers running when the note was ready | of them received it |
|---|---|---|---|---|---|
| `largest-eigenval` | 0.96 | 4 of 8 | +1.0 | 26 | 22 |
| `sparql-university` | 0.98 | 4 of 8 (two within 2 s) | +0.63 | 30 | 17 |
| `tune-mjcf` | 1.10 | 4 of 8 | +0.25 | 6 | 3 |

- **Second grade.** `largest-eigenval` is graded unstably: 51 of its 224 attempts in this round got a different
  result from the second grading. By the second grade its difference reverses (48 against 50 right). Over the three
  tasks the second grade gives 130 against 123 right, +0.29 per group.
- **Tasks not used before.** Two of the three tasks had been used in earlier experiments. Without them one task
  remains (`largest-eigenval`: time 0.96, 0.78–1.22; +1.0 success, −0.25 to 2.13), below the minimum for a judgment.
- **Up to the note.** Time and tokens up to the moment the note is ready, which the two groups share by design, were
  1.04 and 1.07 (14 pairs).
- **Locked predictions.** A simple model of a group (Appendix D) had predicted a time ratio of 0.70 (0.60–0.81) if a
  note were as useful as on the development task, and 0.91 (0.80–1.05) with +0.63 successes (0.04–1.21) if it were
  half as useful. The first is refuted by the observed 1.01. The second is not.

### 5.2 The development task

On scheduler × low the same contrast, run in the same round under the same rule,
gave 0.59 of the time (0.42–0.80), 2.0 more successes per group (0.14–3.57) and 0.66 of the tokens (0.49–0.89) over
7 pairs; in flight was faster in 6 of 7 blocks. The eighth block was broken by infrastructure and is not replaced.
This is the task on which the procedure was built. It enters no judgment. The effect had appeared on it in earlier rounds as well.

### 5.3 One task with and without the stop tool

The second round was designed to test whether delivery in flight matters only when a stuck peer cannot leave (3.8).
None of twelve probed tasks passed its gates (Appendix F), so its formal round did not open. We ran the one admitted task alone,
`largest-eigenval` at low effort, with the unchanged design. Five of its six blocks were whole. One task is below
the minimum, and the reading fixed in advance is that the judgment is incomplete. The numbers describe one task.

**Table 6. `largest-eigenval` at low effort, blocks 2–6 (40 attempts per group).**

| Group | Right | Time, summed over the five blocks | Tokens |
|---|---|---|---|
| A: can stop, note to later starts | 15 | 4,423 s | 25.5 M |
| B: can stop, note also in flight | 27 | 5,017 s | 27.7 M |
| C: cannot stop, note to later starts | 29 | 6,611 s | 55.4 M |
| D: cannot stop, note also in flight | 34 | 4,657 s | 30.3 M |

| Contrast | Time | Successes per group | Tokens |
|---|---|---|---|
| D / C (primary) | 0.65 (0.48–1.08), p = 0.10 | +1.0 (0.0–1.8), p = 0.20 | 0.47 (0.33–0.80), p = 0.10 |
| B / A (reported, not judged) | 1.17 (0.86–1.55) | +2.4 (0.6–4.0) | 1.07 (0.67–1.79) |
| benefit of D over C minus that of B over A | log ratio 0.58 (−0.12 to 1.17), p = 0.094 | −1.4 (−2.4 to −0.4), p = 1.0 | — |

- Without the stop tool the direction and size are as predicted (a time ratio of 0.5 to 0.8 and about one more
  success had been estimated). D was faster in four of five blocks; in the fifth, its Writer returned no note. With
  five pairs the exact test cannot give a p below 0.10.
- With the stop tool the prediction was no difference. For time the interval includes it. For successes it does
  not: B had 2.4 more per group, and the interval lies above zero. Both intervals cross the edge of the band fixed
  in advance, which by the rule reads as too imprecise to call.
- The two differences of benefits point in opposite directions: larger without the stop tool in time, larger with it
  in successes.
- By the second grade the directions are unchanged (D − C +1.0, B − A +2.6, difference −1.6). Of 175 attempts graded
  twice, 23 disagree.
- The first block was cut when a ledger read timed out. Its 16 started attempts (B: 1 of 8 right; A: 5 right of 7
  graded, one ungraded) are in the table of all positions and in no pair. Three groups have no note because the
  Writer's reply was empty; they are counted.

![Figure 3](figures/fig_delivery_effects.svg)

**Figure 3. Delivery in flight against new only, task by task.** Points are effects and bars are 95% intervals from
resampling paired blocks (24 pairs together, 8 on each screened task, 7 on the development task, 5 in each row of
the second round). Only the filled row was judged by the rule fixed in advance, and it did not pass. The other rows
describe. The intervals of the three single tasks of the first round were computed afterwards by the same method.

### 5.4 Passing on more than the note

The `live` variant, which also passes on peers' rejections and reasons for stopping before a note exists, showed no
consistent use against delivery of the note alone in the system-level cells (Section 7): 0.93 and 0.84 of its time
in two cells at low effort (5 and 7 pairs), about 1.4 times in two blocks at xhigh, and 1.23 times at max (6 pairs,
slower in 5).

## 6 When does delivery help?

Everything in this section was looked at after scores were read. It describes; it tests nothing.

### 6.1 How many attempts hold the note

**Table 7. Attempts that held the note at any time, of those started (public records).**

| Task × effort | wave | new only | in flight | sequential |
|---|---|---|---|---|
| scheduler × low | 28/64 | 18/61 | 43/56 | 25/32 |
| `largest-eigenval` × medium | 32/64 | 17/64 | 40/64 | 21/32 |
| `sparql-university` × high | 32/64 | 24/64 | 41/64 | 28/32 |
| `tune-mjcf` × medium | 12/64 | 3/64 | 3/64 | 0/32 |
| `largest-eigenval` × low, can stop | — | 2/48 | 23/48 | — |
| `largest-eigenval` × low, cannot stop | — | 16/40 | 28/40 | — |

A note exists only after one attempt has succeeded and been accepted. The asynchronous schedule starts attempts
early, so with the note given only to later starts few attempts ever hold it: fewer than under wave-synchronous
practice in every row that has both. Delivery in flight raises the share above the wave-synchronous one, except where hardly any
group has a note (`tune-mjcf`, where most successful attempts ran to the time limit without being accepted, so there
was no source).

The extreme case is group A on `largest-eigenval` at low effort. Attempts that gave up did so after a median of
224 s; the earliest note was ready at 397 s. Every slot was refilled by an attempt that also had no note, and in
blocks 2–6 all eight attempts had started before the note was ready. Not one of those 40 attempts held it.

### 6.2 What happens to peers running when the note is ready

**Table 8. Peers running at the moment the note was ready.**

| Task × effort | Group | Peers | Received | Right | How they ended | Median time to their end |
|---|---|---|---|---|---|---|
| scheduler × low | new only | 30 | 0 | 13 | 16 gave up, 1 limit | 319 s |
| | in flight | 26 | 23 | 24 | 2 gave up | 171 s |
| `largest-eigenval` × medium | new only | 27 | 0 | 21 | 1 gave up, 3 limit, 1 not recorded | 220 s |
| | in flight | 26 | 22 | 22 | 2 gave up, 4 limit | 180 s |
| `sparql-university` × high | new only | 31 | 0 | 25 | all submitted | 118 s |
| | in flight | 30 | 17 | 25 | all submitted | 117 s |
| `tune-mjcf` × medium | new only | 12 | 0 | 7 | 5 gave up, 7 limit | 383 s |
| | in flight | 6 | 3 | 6 | 5 limit | 332 s |
| `largest-eigenval` × low, can stop | A | 10 | 0 | 4 | 9 gave up | 151 s |
| | B | 19 | 17 | 14 | 6 gave up, 2 limit | 232 s |
| `largest-eigenval` × low, cannot stop | C | 19 | 0 | 10 | 7 limit | 363 s |
| | D | 16 | 16 | 15 | all submitted | 125 s |

Where delivery in flight showed a benefit, the peers running without the note mostly failed: they gave up (scheduler,
group A) or ran to the limit (group C). With the note they submitted, and sooner. On `sparql-university` every peer
submitted on its own within about two minutes either way, and the note had nothing to rescue. On
`largest-eigenval` at medium effort few peers were failing. On `tune-mjcf` there were few peers to deliver to.

![Figure 4](figures/fig_note_reach.svg)

**Figure 4. Who holds the note, and what becomes of the peers working when it is ready.** (a) Started attempts that
held the note, split into those that started with it and those that received it while working (the counts of
Table 7). (b) Peers still working at the moment the note was ready, by how their attempt ended, with the number
graded right by the first grade (Table 8). One of the 10 peers in the row "stop tool, new only" has no grade.

### 6.3 The stop tool

On `largest-eigenval` at low effort the stop tool cost successes under either way of delivering: 2.8 fewer per group
with the note to later starts (A against C; −3.4 to −2.2) and 1.4 fewer with delivery in flight (B against D; −2.0
to −0.6). It saved time only in the first case (0.65, 0.45–0.95, against 1.17, 0.80–1.56). Of the 58 attempts that
gave up, 13 were graded right as they stood. Stop calls were refused 324 times.

### 6.4 The conjecture and the model

The second round's conjecture was that giving up and refilling substitutes for delivery in flight: a stuck peer
leaves, and its replacement starts with the note. On this task that did not happen. Peers left before any note
existed, and their replacements started without one. Delivery in flight was then the only way the note reached
anyone, and it showed in successes, not in time, because an attempt that gives up is short.

Across the tasks we have, the pattern is that delivery in flight helps when the note is ready while peers are still
running that would otherwise fail or run long, and that giving the note only to later starts helps only if attempts
still start after the note is ready. This is a description of five task-and-effort points, two of them the same
task. It was not predicted in this form, and the one prediction that was locked about it (no difference with the
stop tool) did not hold in successes.

The model that predicted the first round uses one number per task, the share right without help. It has no account
of how attempts fail (give up, submit a wrong answer, run to the limit) or of whether and when a note appears, and
these are what Tables 7 and 8 vary in.

---

出处（核对用）：

- 第 4 节：`rsi_bline_v2_result_v1_20261121/SUMMARY.zh-CN.md` 和 `ANALYSIS.json`（`formal.wave`、`formal.sequential`、`development`）。“new only / wave”一行和各题的 new only / wave 是 11/24 从同一个 ANALYSIS.json 的 `scored_groups` 算的（同题同块配对、题内取平均再各题等权、按题对块重抽 10,000 次；同一段程序重算 in flight / wave 得 0.776、−0.167、1.04，和锁定的分析一致）。以前各格的小表来自[提纲第 2 稿](../paper_draft_v2_20261118/OUTLINE.zh-CN.md)第 5 节和各格的总结。
- 第 5.1、5.2 节：同上总结的“主判断”“每道题”“开发题”“和读分前锁定的预测对照”各节，`formal.primary`、`formal.excluding_previously_used`、`public.before_note`。
- 第 5.3 节：`rsi_cline_eig_result_v1_20261124/SUMMARY.zh-CN.md` 和 `ANALYSIS.json`。
- 第 5.4 节：四份总结里“边做边共享对做完后共享”的用时比：`rsi_ladder_low_sched_first9_20261111`（0.93，5 对）、`rsi_ladder_v3_low_sched_result_v1_20261115`（0.84，7 对）、`rsi_ladder_xhigh_trial_result_v2_20261113`（约 1.39，2 块）、`rsi_ladder_v3_max_sparql_result_v1_20261118`（1.23，6 对里 5 对更慢）。11/24 核过；提纲第 2 稿漏了 0.84 那一格。
- 表 7：11/24 从各单元已锁定的 `PUBLIC_REVIEW.json` 的 `rows` 数的（`note_delivered` 为真的已开始位置；只用公开记录，不涉及分数）。
- 表 8：B 线四个单元来自 `rsi_cline_design_v1_20261123/EXPLORE_PEERS.txt`；largest-eigenval × low 来自 `rsi_cline_eig_result_v1_20261124/ANALYSIS.json` 的 `peers`。
- 第 6.3 节：同一个 ANALYSIS.json 的 `tools`、`all_positions`；拒绝次数来自公开记录。
- “Earlier cells”表的第一行 11/24 更正：那 20 对是 11/09 medium 阶段的第 4 步，只在 scheduler 一道题上（`stage_conclusion_luna_medium_20261109` 的表；机制模型的数据说明也写明全是 scheduler）。初稿写成“five rounds, two tasks”，把整个阶段的规模安到了这一个比较上。
- 图 3、图 4：`figures/` 里各有生成脚本（只用标准库，只读上面这些已提交的文件），颜色用 `figures/check_palette.py` 算过。图 3 里 sparql-university、tune-mjcf 两行的区间（用时 0.92–1.05、0.93–1.32；做对 −0.38 至 1.88、−1.25 至 1.62）是 11/24 画图时用锁定的区间算法从 `scored_groups` 算的，属于事后的描述；同一段程序算 largest-eigenval 一行，和已有的单题分析逐位一致。图 4(a) 把“拿到过笔记”按公开记录分成两种：笔记写好时正在做的算“做的时候收到”，其余算“开始时就带着”。

11/24 核过的两处（原来列在“还要核的”）：

- 表 5 下面“Blocks in flight was faster”一列按 `scored_groups` 里的秒数直接比：sparql-university 是 4/8（第 3、6、7、8 块；第 7 块 587.4 对 588.4 秒，第 1 块 570.3 对 567.6 秒）。B 线总结里写的 3/8 少数了相差 1 秒的第 7 块；总结不改，论文按 4/8 写并注明有两块只差 1–3 秒。
- 表 8 里 `largest-eigenval` × medium 的 new only 一行有 1 个位置的结束方式在公开记录里是空的，表里和图 4 里都标成“not recorded”。
- 顺带核出的一处：三组在块内的先后，`on_finish` 对另外两组各是 4 块在前、4 块在后，`new_only` 对 `round` 是 3 块在前、5 块在后（见方法 3.7）。表 3 第二行是事后算的，这一点已写在表下。

11/24 合稿时改的：

- 图表重排（旧表 1、2、3、5、6 → 表 3、5、6、7、8；旧图 2、3 → 图 3、4），“Earlier cells”那张表编成表 4；上面的出处已是新号。
- 开发题一律写 scheduler × low；表 4 里第一格 low 的叫法和附录 E.3 对齐成“first cell”；表 6 的用时一栏写明是五块的合计；6.1 里“on every task”改成“in every row that has both”（largest-eigenval × low 没有按波同步的组）。
- 对着两份 ANALYSIS.json 的 `all_positions` 又核了一遍各组做对数（表 3 的每题一栏、表 6、附录 E.1、E.2），都一致。
- 审稿式通读时改的：第 4 节里“省的时间不来自送达”的依据，先讲锁定的主判断（只改送达，用时 1.01 倍），事后算的第二行只作直接的印证；原来的写法只靠事后算的那一行。

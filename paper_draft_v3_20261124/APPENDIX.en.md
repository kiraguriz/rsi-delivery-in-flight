# Appendices A–F (draft 1)

> 2026-11-24，论文附录第 1 稿，正文用英文：A 开跑后的修复和规则改动，D 机制模型和锁定的预测，E 全部已开始的位置。数和条目都来自已提交的运行包说明、总结和分析文件，出处列在文末；没有读新的分数，没有新的运行。这几节不依赖主句。同日加了 B（移植的原版和原版差在哪）和 C（两轮锁定的判断规则）；合稿时已按字母排成 A–E；之后加了 F（探查逐题）。

## A Changes after launch

Every cell ran in legs. A leg that stopped on a fault was not resumed inside the broken block: the block stands as it
is and the next leg starts at the next block. A repair applies from the leg named. Scores of a cell were read only
after its last leg, with one exception stated under A.2. In the system-level cells (A.1–A.4) practice times were
visible while rules were changed.

### A.1 scheduler × low, first cell (six legs; descriptive)

| From leg | Change | What had happened |
|---|---|---|
| 2 | An Actor request that cannot reach the local proxy waits and reconnects inside the same request (up to about 10 minutes). | Leg 1 stopped in block 1: the proxy's port refused one connection; the request was never sent. |
| 3 | Two safeguards widened: at most 14 blocks opened (was 11); at most 24 positions per leg ending on an unknown request (was 8). | Blocks 1 and 2 were both broken by upstream faults. |
| 4 | Actor requests that were sent and got no result are booked as failed at their reserved cost and sent again: up to 3 times after an upstream error or a broken stream, once after the 900 s request limit. Token tests are computed twice (input bound; input bound plus output cap) and must pass both. | Six such requests in the first three blocks, all three broken. Decided by the user. |
| 4 | The run stops when each comparison has its pairs (8 for each primary, 6 for the ablation), no longer at 8 whole blocks. | Block 3 was broken only in the wave group, which the primary comparisons do not use. |
| 4 | The memory guard recognises the run's own containers: when a task container fills its own 2 GiB and the virtual machine is healthy, the command in it is killed and the position goes on. | Leg 3 stopped in block 3 on one exam container; the guard had never matched this run's container names. |
| 5 | A Checker or Curriculum reply that spends its whole output cap on thinking counts as cut by the cap: sent again as it is, up to twice, then the position (for the port, the phase) ends as known. | Leg 4 stopped in block 4 at the start of the port's first phase. |
| 6 | The port's Curriculum uses RSIAgent's own output cap of 65,536 tokens; it had carried the Checker's 32,000 by mistake. Primary pairs are counted from block 9 and the primary judgment is computed over all blocks and over blocks from 9 on, passing only if both pass; at most 20 blocks. | 9 of about 240 Curriculum requests had been cut; blocks 4 and 8 lost the port's part. |

The cell ended at block 9 on the user's word, after it had become clear that the agreed size was 8 blocks in total.
Three primary pairs remain (blocks 5, 7 and 9), two of them run under the wrong Curriculum cap.

### A.2 scheduler × xhigh, trial (four legs; descriptive)

| From leg | Change | What had happened |
|---|---|---|
| 2 | An Actor reply cut by the upstream is sent again as it is, up to twice. After three cuts in a row a role of the port ends only the port's part. Block limit 1 → 2 (user). | Leg 1 stopped on one runaway reply while the port wrote its experience. |
| 3 | The Actor may end a reply without calling a tool; such a reply goes back to the framework as one turn. Block limit 2 → 3 and clock 20 → 21 hours (user). | In block 2 the port stopped again while writing experience: the model had finished and was held by "a tool call is required". |
| 4 | A Checker request with unknown outcome inside a phase of the port ends only the port's part. Block limit 3 → 4 and clock 21 → 24 hours: block 3 was run again as block 4 (user). | Leg 3 stopped on one token-counting request answered with HTTP 503. |

The changes of leg 2 were made before any score was read. Those of legs 3 and 4 were made after the scores of blocks
1 and 2 had been read; they change how requests are sent and the clock, the same for every part.

### A.3 scheduler × low (three legs)

All repairs of A.1 and A.2 were in force from the first request.

| From leg | Change | What had happened |
|---|---|---|
| 2 | Checker requests answered with HTTP 500, 502, 503 or 529 are booked as failed and sent again, up to 3 times (user). | Agreed while block 1 was running; the leg paused after block 1. |
| 2 | When the port's Checker reaches its 900 s limit for one check without a verdict, only the port's part ends. | Leg 1 stopped there; block 1 holds only the four exams without memory. |
| 3 | Block limit 8 → 9 and clock 80 → 120 hours (user). | Block 1 was broken; two blocks had taken about 10 hours each. |
| 3 | A fault at the container boundary in the port's practice loop (writing memory, opening a container, replaying a snapshot, checking candidate files) ends only the port's part. | Leg 2 stopped in block 8 when the port failed to write its memory; block 8 stands as it is. |

Resent requests: Actor 10 (8 broken streams, 1 upstream error, 1 request limit); Checker 0. Four Checker replies were
cut at the output cap.

### A.4 sparql × max (eight legs)

| From leg | Change | What had happened |
|---|---|---|
| 2, 3 | None; both stopped at the start without a model request. | Leg 1 ended in block 1 when the host froze and restarted (one request unknown). Leg 2 found containers left by leg 1; leg 3 found the Actor's proxy down. |
| 5 | A stale memory record is waited for up to 30 s before the run stops. | Leg 4 stopped in block 2: one record arrived 0.1 s late. |
| 6 | Block limit 8 → 10 (user); blocks 9 and 10 repeat rows 1 and 2 of the Williams square. A named Checker request with unknown outcome is settled when its phase ends. | Blocks 1 and 2 were broken. Leg 5 stopped in block 3: the phase's closing check let only Actor unknowns through. |
| 7 | When the Actor's time is used up and the port does not continue, only the port's part ends. | Leg 6 stopped in block 4. |
| 8 | Block limit 10 → 12 (user) and cost limit $36 → $42; blocks 11 and 12 repeat rows 3 and 4. Every other way the port stops by rules of RSIAgent's own code ends only the port's part (two passes over its code; the second covered all 87 places that raise such errors). | Blocks 1–4 were broken. Leg 7 stopped in block 5: the port's project check refused a project with symbolic links. |

Leg 8 ran blocks 6–11 and stopped in block 12 on the limit we put on the port's memory-writing step (45
minutes and 150 turns per write), which the two passes had not covered because it is not in RSIAgent's own code.
The user chose to end the cell there, before scores were read.

### A.5 First round (four cells, one or two legs each)

Nothing was changed after the first request. The following was changed before it, after an external review and
before the scores of the second screening batch were read: a Checker request with unknown outcome ends only the
attempt that sent it, as an Actor's does; each cell has its own Checker budget; a resent Checker request is booked
at the token count of the previous request of the same position; the sensitivity analysis fills unknown outcomes in
the least and the most favourable way for delivery in flight; the minimum became three tasks with six pairs each;
the public record gathers seven more counts from transport logs; groups with non-positive time or tokens are
excluded. One more item was added after those scores were read and still before the first request: the place of an
error in a block's loop is saved. It changes no behaviour.

Faults: on the development task block 7 stopped when a cleaning step of the Checker's cloned container returned an
error; wave was whole, new only had started 5 attempts and in flight none. The block is reported and not
replaced, no code was changed, and block 8 ran as a second leg. Resent Actor requests: 14 (`largest-eigenval` 1,
`sparql-university` 0, `tune-mjcf` 7, development task 6). No Checker request was resent or unknown.

### A.6 Second round (probe and one cell)

| Where | Change | What had happened |
|---|---|---|
| Probe, candidates 7–12 | The six tasks were fetched (statements, environments and tests; no reference solutions; nothing displayed). Order, gates and budgets unchanged. | None of the first six candidates passed the gates, and the design continues with the next six. |
| Probe, candidate 7, leg 2 | The images of the six new tasks are pulled before a leg starts. | Leg 1 stopped at the check before the run: the image was missing. No block had started and no request was sent. |
| The cell, before leg 1 | The cell was run although only one task was admitted (the deviation of 3.8). Rules of running and judging unchanged; budgets filled in from the trial group. | No probed task was selected. The user chose to run the six blocks. |
| The cell, leg 2 | A ledger connection without its own waiting time waits 60 s for a lock (was 5 s). | Leg 1 stopped in block 1 on "database is locked" while reading the ledger after one attempt; that attempt has no grade. |

The ledger change was made before any score of the cell was read. Resent Actor requests: 6 (3 gateway errors without
output, 3 broken streams).

## B The ported RSIAgent and the released one

This appendix sets the port beside RSIAgent as released (its code at commit 4d7ef437).

### B.1 Kept as released

| Item | Released system and port |
|---|---|
| Phase 1 loop | The released function is called directly. Budget of 8 practice projects, at most 4 in parallel in a wave, budget checked when a whole wave has ended, memory checkpoints at projects 0, 4 and 8. |
| Wave barrier | Every branch of a wave starts from the memory before the wave. After all are judged, each writes its experience, in project order. |
| Curriculum | One continuing conversation; the next wave sees the results of the last and the current memory. |
| Phase 2 loop | The released loop and its stop rule (review by the Curriculum) are called directly. |
| Grading in practice | Neither phase calls the benchmark's grader. |
| Stuck rule | Three replies in a row without an action, or three failed submissions in a row, end the attempt. |
| Roles | The Actor is one model and writes its own experience; Checker and Curriculum are another model. |
| Exams | The released evaluation function with its settings file; no stop tool (B.4). |

### B.2 Changed because it would not run here otherwise

| Item | Released | Port | Reason |
|---|---|---|---|
| Models | GLM-5.3 and Kimi K3 through one router | Luna for the Actor, Haiku at high effort for Checker and Curriculum, dispatched by role | Other models |
| Form of actions | Written as text | Function tools | With text actions Luna could not be brought to stop reliably |
| Vision | Present | Removed | No visual interface here |
| Environment | A desktop virtual machine | The container of one Terminal-Bench 2 task; a practice container is the task's image without the target's input data (the two request files of the scheduler task; the graph file of `sparql-university`) and grading paths | Another benchmark |
| How the Checker sees a candidate | A rolled-back image of the machine | A read-only snapshot of the candidate, without the Actor's memory | No virtual machine |
| Restart when stuck | Clears the conversation and tries once more with the Checker's model | No restart | One Actor model; our conversations cannot be cleared in place |
| Long contexts | The framework folds the history | The transport layer summarises before the proxy's input limit (about 260,000 tokens) | The proxy's limit |
| Memory path | `~/.memory` in the prompts | An absolute path | The home directory in task containers is not fixed |
| Asking the user | Possible | Always answered "no further hints" | Nobody to ask |
| Which conversation a request belongs to | Not tracked | Five released functions are wrapped to mark the phase and position of each request | Our transport keeps one conversation per position |

### B.3 Limits of time and turns

| Rule | Released | Port |
|---|---|---|
| Actor time | 10 hours for a target attempt, 24 hours for practice (safeguards) | The task's own time limit for both (1,800 s on the scheduler task, 900 s on `sparql-university`) |
| A practice project reaches the limit | A fault; the whole wave is void | Treated as a submission: the Checker judges it and experience is written |
| A target attempt of Phase 2 reaches the limit | A fault; Phase 2 ends without learning | Treated as a submission, judged once, and the loop goes on by the verdict |
| Actor turns | 500 for a target attempt or an exam, 2,000 for practice and for writing experience | 150 for each; reaching it is handled like the time limit |
| Curriculum; writing experience | 24 hours each | 2,700 s each (150 turns for writing experience) |
| Checker | 24 hours | 900 s and 30 turns per check, the settings our own groups use |
| Phase 2 in total | Unlimited | 3 hours, checked at checkpoints: after it no new target attempt or practice starts, the committed memory is used, and the ceiling is reported |

The second and third rows are there to be fair to RSIAgent: task limits are 15 or 30 minutes, the Actor often
works up to the limit, and under the released rule Phase 2 would mostly end at its first attempt. The limit of 150
turns was set after 395 earlier attempts with turn records (21 tasks, 30-minute limit, low and medium effort) had
used at most 63 turns, median 12; it stops only runaway loops.

### B.4 Exams

Every part is examined with the released evaluation: the same function and settings file, the memory mounted
read-only and announced by the same opening instruction, nothing written back. The Actor has the released two tools
and no stop tool. An exam ends when the Checker accepts, when the stuck rule applies, or at the limit of time or
turns, and is graded in every case. One transport rule is added: a reply that is unfinished and calls no tool is
dropped and sent once more with a short prompt, at most once per position. We did not use the exam of our own
earlier experiments because it has the stop tool: an Actor holding a less concrete memory may give up more readily,
which could widen the gap in our favour. We had no data on this, so the direction is a guess.

### B.5 Changed after launch

The Curriculum's output cap (65,536 tokens, the released default; our transport had passed the Checker's 32,000),
replies without a tool call, and the endings that close only the port's part of a block are listed in Appendix A
with the leg from which each applies. Checker and Curriculum requests carry a five-minute prompt cache, which about
halves their cost and does not change what is sent.

## C The locked rules of the two rounds

The rule text is stored with each analysis. English sentences below are quoted from it; the readings were written in
Chinese and are translated. The quoted text uses the code names of Table 1 (`round` is wave, `new_only` new only,
`on_finish` in flight; the ending `_free` marks the groups without the stop tool) and says "arm" for a group.

### C.1 First round

- **Primary contrast.** `on_finish` against `new_only`. "Selected new tasks only; one effort per task."
- **Eligible pair.** "Each paired group has a GROUP record and eight started attempts, each with a RESULT, only
  INTERRUPTED_KNOWN or GRADE2_FAILED markers if any, and a first native score. The writer state must be neither
  error nor unknown. Require practice cost and time, with no unknown or unattributed practice requests. A note is
  optional. Retain eligible pairs even if another group interrupts the block."
- **Scoring.** "Only the first native grade determines success. Report second-grade agreement descriptively."
- **Statistic.** "Average within task, then equally across represented tasks. Test log(other/on_finish) for seconds
  and tokens and on_finish minus other for successes. Report ratios as on_finish/other."
- **Test.** "Exact one-sided randomization. Hold the observed earlier-arm count fixed among retained blocks within
  each task, independently across tasks. Count assignments at least as favorable as observed." No Monte Carlo; ties
  within 1e-12 count as equal.
- **Family and level.** Holm over time, successes and tokens at 0.05.
- **Tokens.** "Test both input bound and input bound plus output cap. Use the larger exact p in Holm. Unresolved
  calls retain reservations."
- **Minimum.** Three tasks with six pairs each. "Below the pair minimum, no endpoint passes."
- **Interval.** "Resample paired blocks within each task with replacement; keep task sizes and weights. Percentiles
  with linear interpolation." 95%, 10,000 draws, fixed seed.
- **Secondary, reported and not judged.** `on_finish` against `round`; each asynchronous group against `sequential`
  on the same blocks; time and tokens up to the moment the note is ready; where the note went ("All active peers,
  including peers with no subsequent Actor request"); all planned and started positions with booked costs; the
  development cell apart; the primary repeated without the two tasks used before.
- **Sensitivity.** "Re-admit otherwise usable pairs excluded for an unknown request. Keep known native scores.
  Assign missing outcomes due to unknown requests 0 in on_finish and 1 in the other arm, then the reverse."
- **Readings**, by whether time and successes pass:

| Time | Successes | Sentence |
|---|---|---|
| passes | passes | Delivery in flight saves time and has more right within the group. |
| passes | does not | Delivery in flight saves time. More right within the group was not detected. |
| does not | passes | Delivery in flight has more right within the group. A time saving was not detected. |
| does not | does not | No advantage of delivery in flight was detected in time or in successes within the group. |

If tokens also pass: "Delivery in flight also uses fewer tokens." The round ended on the fourth row.

### C.2 Second round

Eligibility, statistic, test, tokens and interval are the sentences of C.1.

- **Primary contrast.** `on_finish_free` against `new_only_free` (D against C), Holm over time, successes and tokens.
  Minimum: two tasks with five pairs each.
- **Scoring.** "First grade for the primary analysis; repeat with the second and report agreement."
- **Interaction.** "All four groups eligible. Exact independent block sign flips, assuming symmetry of within-block
  differences of benefits about zero. Positive favors the free arms." Effect: "Mean log(C/D) - log(A/B) or (D-C) -
  (B-A); equally weighted tasks." Holm over time and successes.
- **With the stop tool (B against A).** Not tested. Band: 0.85 to 1.15 for time, −1 to +1 for successes. "A stop-arm
  CI wholly within the band is compatible with no difference. One wholly outside it gives the reading 'outside',
  whatever the other tests show. One that only overlaps the band changes no reading: the text adds that precision
  was too low to call it no difference."
- **Sensitivity.** "Keep usable unknown-request endings at reservation. Impute missing scores as 0 for both
  in-flight arms and 1 for both new-only arms, then reverse. Keep observed grades."
- **Readings**, taken in this order:

| Condition | Sentence |
|---|---|
| The primary contrast is below its minimum | The pairs are too few and the judgment is incomplete. |
| An interval of B against A lies wholly outside the band | A difference was detected with the stop tool too; "no further benefit when attempts can give up" does not hold, and neither does the conditional statement. |
| Neither time nor successes passes in the primary contrast | The explanation is rejected and the effect on the scheduler task has another cause; the paper is a measurement report and delivery in flight is reported for that task alone. |
| The interaction is below its minimum | The pairs are too few and the judgment is incomplete. |
| The interaction passes on an endpoint on which the primary passes | The benefit of delivery in flight comes from rescuing peers that cannot leave; when peers can give up and be replaced, it has no further benefit. |
| Otherwise | Delivery in flight helps when attempts cannot give up; "only under this condition" was not detected. |

Where an interval of B against A crosses the edge of the band, the sentence adds that precision was too low and "no
difference" is only not detected. The cell we ran has one task and ended on the first row.

## D The model and its locked predictions

### D.1 The model

A group is simulated as it is run: eight attempts, at most four at once, starts at least 40 s apart.

- An attempt without the note is right with probability *p*. Its duration is drawn from the observed durations of
  unassisted attempts that were right, or of those that failed (gave up or ran to the limit).
- The first attempt that ends by declaring the task done is the source. The note is ready after a Writer time drawn
  from the observed ones (median 13–16 s).
- An attempt that starts with the note draws its outcome and duration from observed attempts of that kind. Each
  note also draws one speed factor that all attempts starting with it share.
- An attempt that receives the note while working draws its outcome and remaining duration from observed attempts
  that received it while working.
- Two schedules: sharing after each wave, and refilling with delivery in flight. Giving the note only to later
  starts is the second schedule without the in-flight step. The `live` variant is not modelled apart.

All components are taken from data of the development task. The only variance parameter is the spread of the speed
factor. Three things were changed while the model was built, in view of the data it was compared with: a coding
error (attempts started while the note was being written received nothing), the Writer time (it had included
waiting for the wave to end), and two points of structure (unassisted behaviour is estimated from both kinds of
groups up to the arrival of the note; the speed factor was added). Agreement with those data therefore shows only
that the structure suffices. In sample, the time ratio of in flight to wave was 0.58
(0.49–0.69) against 0.505 observed at medium effort (20 pairs), and 0.53 (0.37–0.79) against 0.326 observed in the
first low cell (6 pairs), which the model does not explain.

For tasks other than the development task (D.3), *p* is drawn per task from a Beta distribution built on the first
wave of the task's screening group, durations are those of the development task scaled by the ratio of the time
limits, and a note's usefulness is set to 1 or to 0.5. In the model a right attempt triggers the Writer; in the
system an attempt accepted by the Checker does, and it may be wrong.

### D.2 Prediction for scheduler × low (written during the run, before scores were read)

| Quantity | Predicted median (5%–95%) | Observed |
|---|---|---|
| Time, in flight / wave | 0.54 (0.38–0.76) | 0.61 |
| More right per group | 2.1 (0.4–3.6) | 2.0 |
| Time, `live` / in flight | 0.99 (0.69–1.44) | 0.84 |

All three lie inside. The model had given the time test a chance of 0.75 to pass with 7 pairs and the test on
successes 0.58; the first passed and the second did not (p = 0.0625).

### D.3 Predictions for the first round (locked before the first request)

In flight against new only; intervals are the model's 5%–95%.

| | If a note is as useful as on the development task | If half as useful | Observed |
|---|---|---|---|
| Three screened tasks, time ratio | 0.70 (0.60–0.81) | 0.91 (0.80–1.05) | 1.01 |
| Three screened tasks, more right per group | 1.25 (0.63–1.96) | 0.63 (0.04–1.21) | 0.63 |
| Development task, time ratio | 0.61 (0.47–0.80) | | 0.59 |
| Development task, more right per group | 2.38 (1.13–3.50) | | 2.0 |

The first column is refuted for the three tasks (time outside the interval). The second is not. The development
task falls inside its own prediction.

### D.4 Predictions for the second round (stated in the design, not computed by the model)

| Prediction | Observed on the one task run (5 pairs, judgment incomplete) |
|---|---|
| Without the stop tool, in flight is faster and has more right (D against C). Rough size: 0.5–0.8 of the time, about one more right. | 0.65 of the time (0.48–1.08), +1.0 right (0.0–1.8). |
| With the stop tool, no difference (B against A); compatible range fixed at 0.85–1.15 in time and ±1 right. | 1.17 in time (0.86–1.55), +2.4 right (0.6–4.0). |
| The benefit is larger without the stop tool. | Larger in time (log ratio 0.58, −0.12 to 1.17), smaller in successes (−1.4, −2.4 to −0.4). |

### D.5 What the model lacks

It describes a task by one number, the share right without help. It has no account of how attempts fail (giving up,
submitting a wrong answer, running to the limit), of whether a note appears at all, or of how early. Tables 7 and 8
vary in exactly these. On `tune-mjcf` most right attempts ran to the limit and were never a source; on
`sparql-university` every peer submitted within two minutes with or without the note; on `largest-eigenval` at low
effort peers gave up before any note existed.

## E All started positions

Positions that started are all counted. "No grade" is an attempt or exam that started and was not graded.

### E.1 First round: practice attempts

| Task × effort | Group | Planned | Started | Right | Wrong | No grade |
|---|---|---|---|---|---|---|
| `largest-eigenval` × medium | wave | 64 | 64 | 50 | 14 | 0 |
| | new only | 64 | 64 | 46 | 18 | 0 |
| | in flight | 64 | 64 | 54 | 10 | 0 |
| | sequential | 32 | 32 | 32 | 0 | 0 |
| `sparql-university` × high | wave | 64 | 64 | 55 | 9 | 0 |
| | new only | 64 | 64 | 52 | 12 | 0 |
| | in flight | 64 | 64 | 57 | 7 | 0 |
| | sequential | 32 | 32 | 22 | 10 | 0 |
| `tune-mjcf` × medium | wave | 64 | 64 | 35 | 29 | 0 |
| | new only | 64 | 64 | 23 | 41 | 0 |
| | in flight | 64 | 64 | 25 | 39 | 0 |
| | sequential | 32 | 32 | 10 | 22 | 0 |
| scheduler × low (development) | wave | 64 | 64 | 44 | 20 | 0 |
| | new only | 64 | 61 | 39 | 21 | 1 |
| | in flight | 64 | 56 | 51 | 5 | 0 |
| | sequential | 32 | 32 | 24 | 8 | 0 |

### E.2 Second round: practice attempts

| | Group | Planned | Started | Right | Wrong | No grade |
|---|---|---|---|---|---|---|
| `largest-eigenval` × low | A: can stop, new only | 48 | 48 | 20 | 27 | 1 |
| | B: can stop, in flight | 48 | 48 | 28 | 20 | 0 |
| | C: cannot stop, new only | 48 | 40 | 29 | 11 | 0 |
| | D: cannot stop, in flight | 48 | 40 | 34 | 6 | 0 |

The probe's twelve groups (96 started attempts, 91 graded) are listed task by task in Appendix F. One further trial
group on `largest-eigenval` (cannot stop, in flight) was run to measure cost; its public record is locked and its
score has not been read.

### E.3 System-level cells: right / started (no grade)

| Exams with | scheduler × low, first cell | scheduler × xhigh, trial | scheduler × low | sparql × max |
|---|---|---|---|---|
| no memory | 18/36 | 16/16 | 19/36 | 47/48 |
| the port's first-phase memory | 6/20 (3) | 4/4 | 20/32 | 36/36 |
| the port's memory after practice | 8/12 | 4/4 | 19/28 | 12/12 |
| the in-flight group's note | 24/24 | 8/8 | 28/28 | 27/28 |
| the `live` group's note | 27/28 (1) | 12/12 | 25/28 | 27/28 |
| the wave group's note | 31/32 | 12/12 | 32/32 | 36/36 |

| Practice attempts | scheduler × low, first cell | scheduler × xhigh, trial | scheduler × low | sparql × max |
|---|---|---|---|---|
| in flight | 44/48 | 16/16 | 43/56 | 61/62 |
| `live` | 46/56 (3) | 24/24 | 49/56 | 56/56 |
| wave | 24/64 (1) | 24/24 | 34/64 | 71/72 |

The exam counts of Table 9 use whole blocks only (scheduler × low: 16/28 without memory, 28/28, 25/28 and 19/28;
sparql × max: 24/24, 23/24, 23/24 and 12/12).

### E.4 Machine time and booked amounts

| Cell or step | Machine time | Booked |
|---|---|---|
| scheduler × low, first cell | 32.3 h | $16.89 |
| scheduler × xhigh, trial | 15.2 h | $8.14 |
| scheduler × low | 44.7 h | $21.30 |
| sparql × max | 60.4 h | $29.18 |
| First round: two screening batches | 12.3 h | $8.04 |
| First round: four cells | 45.6 h | $20.34 |
| Second round: probe and trial group | 7.1 h | $2.65 |
| Second round: one cell | 6.3 h | $6.68 |
| Together | 223.9 h | $113.22 |

Amounts are what the two ledgers booked, with unknown requests at their reservations. For the Actor model they are
the ledger's booking and not a cash price, which we do not know. One machine ran everything, one cell at a time.

## F The probe of the second round, task by task

Each candidate was probed with one group of eight attempts: stop tool, new only, low effort (3.5). The order of the
candidates, the five gates and the budgets were fixed before the first request and were not changed. Scores were
read after all twelve public records had been locked. The gates: (1) the group ran cleanly and all eight attempts
have a first grade; (2) the Writer gave a note that passed its check; (3) at least two attempts that started without
the note gave up; (4) the source's first grade is right; (5) the group's Checker cost is at most $0.25.

| # | Task | Right | Attempts started without the note, and how they ended | Note ready | Checker cost | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `regex-log` | 7/8 | 5: 4 submitted, 1 gave up | 311 s | $0.128 | yes | yes | no | yes | yes |
| 2 | `kv-store-grpc` | 8/8 | 4: all submitted | 150 s | $0.052 | yes | yes | no | yes | yes |
| 3 | `query-optimize` | 1 of 3 graded | 5: 2 submitted, 2 limit, 1 gave up | 573 s | $0.066 | no | yes | no | no | yes |
| 4 | `sqlite-with-gcov` | 0/8 | 8: 4 gave up, 4 limit | none | $0.000 | yes | no | yes | no | yes |
| 5 | `modernize-scientific-stack` | 8/8 | 4: all submitted | 131 s | $0.034 | yes | yes | no | yes | yes |
| 6 | `fix-git` | 8/8 | 5: all submitted | 195 s | $0.135 | yes | yes | no | yes | yes |
| 7 | `chess-best-move` | 4/8 | 7: 4 submitted, 3 gave up | 506 s | $0.346 | yes | yes | yes | no | no |
| 8 | `constraints-scheduling` | 8/8 | 4: all submitted | 142 s | $0.044 | yes | yes | no | yes | yes |
| 9 | `gcode-to-text` | 0/8 | 8: 5 gave up, 3 limit | none | $0.524 | yes | no | yes | no | no |
| 10 | `headless-terminal` | 8/8 | 5: 4 submitted, 1 limit | 260 s | $0.201 | yes | yes | no | yes | yes |
| 11 | `large-scale-text-editing` | 4/8 | 8: 6 gave up, 1 limit, 1 submitted | none | $0.053 | yes | no | yes | yes | yes |
| 12 | `write-compressor` | 0/8 | 8: 6 gave up, 2 limit | none | $0.000 | yes | no | yes | no | yes |

No candidate passed all five gates. Where nobody submitted there is no source, and gate 4 is recorded as not met
(`sqlite-with-gcov`, `gcode-to-text`, `write-compressor`). On `large-scale-text-editing` the first submitted attempt
was right and the Writer gave no note. On `chess-best-move` the Checker accepted a wrong first submission, so the
note came from a wrong attempt; the four later submissions were right. On `query-optimize` five attempts have no
grade: the native grader is slow, two gradings produced no result file and three had no grading time left in the
leg. The group is reported as it stands and was not rerun.

Sorted after the fact, six tasks were too easy for anyone to be stuck (7 or 8 right, at most one attempt gave up),
on four nobody produced a usable source, and two had a fitting difficulty (4 of 8 right, attempts giving up) but no
usable note. Each candidate has a single group, so whether the source was right, whether the Writer gave a note and
whether two attempts gave up all carry the chance of one group. The rule was fixed in advance and no candidate was
probed again. The probe ran at low effort only.

---

出处（核对用）：

- A.1：`rsi_ladder_v2_20261110/README.zh-CN.md` 的“开跑后的改动”表；停在第 9 块和只剩 3 对见 AGENTS 的“low 这一格的结果”。
- A.2：`rsi_ladder_xhigh_trial_v1_20261112/README.zh-CN.md` 的“开跑后的改动”。
- A.3：`rsi_ladder_v3_20261113/README.zh-CN.md` 的“和 v2 比改了什么”；重发次数见 `rsi_ladder_v3_low_sched_result_v1_20261115/SUMMARY.zh-CN.md`。
- A.4：同一份运行包说明里“开跑后的改动（`v3-max-sparql`）”和 max 总结的两张表。
- A.5：`rsi_bline_v2_20261118/README.zh-CN.md` 的“开跑前的改动”；故障和重发见 B 线总结“坏了的和不寻常的地方”。
- A.6：`rsi_cline_v1_20261123/README.zh-CN.md` 的“开跑后的改动”；重发次数见 eig 单元的总结。
- D.1：`mechanism_model_v1_20261113/README.zh-CN.md`（模型、改过的三处、样本内对照）；新题上的用法见 `bline_predict_v2_20261118/README.zh-CN.md` 的“模型假设”。
- D.2：`rsi_ladder_v3_low_sched_result_v1_20261115/PREDICTION_CHECK.json`（预测写于 2026-11-14T03:05Z）。
- D.3：B 线总结“和读分前锁定的预测对照”，预测文件是 `bline_predict_v2_result_v1_20261119/PREDICTIONS.json`。
- D.4：`rsi_cline_design_v1_20261123/DESIGN.zh-CN.md` 的“事先锁定的预测”；实测见 eig 单元的 ANALYSIS.json。
- B：`rsi_original_v1_20261109/CHANGES.zh-CN.md`（三张表和“考试照原版”一节）；B.5 见附录 A 和 `haiku_cache_v1_20261110`。
- C：两份 ANALYSIS.json 的 `rule`（锁定的规则原文）；读法和条件的对应来自 `rsi_bline_v2_20261118/judgment.py` 第 159–160 行和 `rsi_cline_v1_20261123/judgment.py` 的 `interpret`。
- E.1、E.2：两份 ANALYSIS.json 的 `all_positions`；探查的 12 组见 `rsi_cline_probe_result_v1_20261123/SUMMARY.zh-CN.md` 的表。
- E.3：前三列来自 `astra_review_check_v1_20261117/README.zh-CN.md` 的“更正”；max 一列来自 `rsi_ladder_v3_max_sparql_result_v1_20261118/SUPPLEMENT.json` 的 `started`。

段数核过：第一格 low 六段（改动表到第 6 段，9 块的表里第 1、3、4 块各断一段、第 5–8 块一段、第 9 块一段）；B 线三道新题各一段、开发题两段，eig 单元两段（按 ANALYSIS.json 里的运行名数的）。E.3 没有列“计划”数，因为带原版的几格块数上限中途改过。
- B.2 的目标输入和 B.3 的时限核过：scheduler 删的是 `/app/task_file/input_data/` 下的两份请求数据（改动表），sparql-university 删的是 `/app/university_graph.ttl`（`rsi_ladder_v3_20261113/tasks.py`）；max 那一格的锁定文件里 `agent_seconds` 是 900。

11/24 合稿时改的：

- 各节按字母排成 A–E；各组的叫法和正文对齐；B 开头写明别处的“the original”指移植版；C 开头写明规则原文里的代码名和“arm”各指什么；引用的表号改成新号（表 7、8、9）。
- 定稿时还要处理：附录 A 里的“user”换成论文里合适的说法。
- F（同日加）：`rsi_cline_probe_result_v1_20261123/SELECTION.json`（每个候选的 `evidence` 和五条 `gates`，只写一次）和同目录 SUMMARY.zh-CN.md 的表（没带笔记开始的人怎么结束、笔记就绪的秒数）。没有来源的三道题，记录里第 4 条门槛记为没过，总结的表里只写了“没有笔记”，这里照记录写。

审稿式通读时改的（11/24）：

- 移植版的简称从“the original”改成“the port”；指原系统自己的代码、规则、输出上限的地方写 RSIAgent。
- 加了 E.4（各格的机器时间和账本上记的花费）。第 8 节说“我们报告 token 和账本上记的金额”，正文里原来却没有金额。数来自各格总结的花费一节：第一格 low 32.3 小时、$16.89；xhigh 试跑 15.2 小时、$8.14；第 3 版 low 44.7 小时、$21.30；max 60.4 小时、$29.18；两批筛查 12.3 小时、$8.04；B 线正式轮 45.6 小时、$20.34；探查加试跑 7.1 小时、$2.65；eig 单元 6.3 小时、$6.68。合计是这八行相加，不含更早的 medium 阶段。

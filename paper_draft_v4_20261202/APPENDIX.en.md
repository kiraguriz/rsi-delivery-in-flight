# Appendices A–G (draft 4)

> 2026-12-02，论文附录第 4 稿，正文用英文。照用[第 3 稿](../paper_draft_v3_20261124/APPENDIX.en.md)，改三处：“first/second round”改成 Round 1、Round 2，表号和节号跟正文对齐；A 加 A.7–A.11（Round 2 第二批到 Round 6），C 加 C.3–C.7（Round 2 第二批加的判断和 Round 3–6 的规则、读法），E 加 E.4–E.8、机器时间和花费表更新为 E.9，F 加 F.2、F.3，新加 G（检查员对照）。数和条目都来自已提交的运行包说明、总结、补充和分析文件，出处列在文末；没有读新的分数，没有新的运行。

## A Changes after launch

Every cell ran in legs. A leg that stopped on a fault was not resumed inside the broken block: the block stands as it
is and the next leg starts at the next block. A repair applies from the leg named. Scores of a cell were read only
after its last leg, with one exception stated under A.2. Probe batches were read after their records were locked;
in Round 2's second batch the first five were read before the other four ran (A.7). Round 6's screen read each
group's scores after locking that group's record (A.11), and so did Round 7's (A.12). In the system-level cells (A.1–A.4) practice times were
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
The user chose to end the cell there, before scores were read. Requests that could not be sent were reconnected 14
times; 15 Luna requests without a result were resent by the rule (11 broken streams, 4 cut at the deadline); no
Checker request was resent. Using `sparql-university` departed from the screen at max effort, which had found no task
directly usable; the departure was written into the locked file before the run.

### A.5 Round 1 (four cells, one or two legs each)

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

### A.6 Round 2: first batch and first cell

| Where | Change | What had happened |
|---|---|---|
| Probe, candidates 7–12 | The six tasks were fetched (statements, environments and tests; no reference solutions; nothing displayed). Order, gates and budgets unchanged. | None of the first six candidates passed the gates, and the design continues with the next six. |
| Probe, candidate 7, leg 2 | The images of the six new tasks are pulled before a leg starts. | Leg 1 stopped at the check before the run: the image was missing. No block had started and no request was sent. |
| The cell, before leg 1 | The cell was run although only one task was admitted (the deviation described in 3.7). Rules of running and judging unchanged; budgets filled in from the trial group. | No probed task was selected. The user chose to run the six blocks. |
| The cell, leg 2 | A ledger connection without its own waiting time waits 60 s for a lock (was 5 s). | Leg 1 stopped in block 1 on "database is locked" while reading the ledger after one attempt; that attempt has no grade. |

The ledger change was made before any score of the cell was read. Resent Actor requests: 6 (3 gateway errors without
output, 3 broken streams). Three groups have no note because the Writer's reply was empty; they are counted.

### A.7 Round 2: second batch and second cell

| Where | Change | What had happened |
|---|---|---|
| Second batch, before its first request | Nine of the first batch's twelve tasks moved one effort (six to none, three to medium). Gates, groups, judgments and the budget of Round 2 unchanged; two judgments added on new tasks only (3.6). | None of the first batch passed; the single-task cell was incomplete by its rule. |
| After the scores of the batch's first five probes | The Writer's check also compares code spans with backslashes removed (3.4). The remaining four probes ran as locked, with the old check. `large-scale-text-editing` at medium was probed again with the new check and passed all five gates (6 of 8 right, 2 gave up without the note, note accepted at the first try, source right, Checker $0.122). | Its probe in this batch failed only the note check: the note copied a Vim macro from the source, and the source file held one more level of backslashes. This change was not in the rules fixed before the batch. |
| Second cell | Nothing changed. One leg, no fault. | |

In the second cell three Luna requests were resent by the rule (2 broken streams, 1 cut at the deadline), and one
group (C, block 5) has no note because the Writer's reply was empty; it is counted. The Checker's reply was cut at its
output limit 15 times; 37 Luna replies called no tool; no Checker request was resent and none was unknown.

### A.8 Round 3 (two legs at one point, one leg at each of the others)

- `chess-best-move`, block 1: the memory guard read a task container filling its own 2 GiB as a fault of the
  virtual machine and stopped the leg. The block is reported and not replaced. A repair changes only how the guard
  reads this case (a container of the run that hit its own limit within the last 60 s is not a machine fault); the
  locked files were not changed. It was not used again. `kv-store-grpc` had run before it.
- `large-scale-text-editing`, block 5: one position ended unknown and the block leaves the pairs. Both extreme
  fillings leave the reading unchanged.
- Luna: 11 requests without a result (7 cut at the deadline, 4 broken streams), 10 resent by the rule; the eleventh is
  the unknown position above. The Checker's reply was cut at its output limit 17 times; at 3 positions three times in
  a row, and they were graded as they stood. No Checker request was resent.

### A.9 Round 4 (one leg at two points, two at the third)

- `chess-best-move`, group 5: the provider attached its own image tool to every Luna request, and one Actor called
  it. Our decoder did not know the output and the leg stopped. A repair ends only the attempt that receives such an
  output and grades it as it stands; requests, decoder and locked files are unchanged. It was not used again; the
  other two points had run without it and had no such output. Group 5 is reported as it stands (5 started, 4 graded,
  3 not started, no note).
- Before any score was read and after the public outcomes of the first point had been seen, a check with each
  group's number of send peers fixed was added (3.5), after an outside audit of the locked statistics.
- The Writer's empty reply was asked again twice (`chess-best-move`, groups 8 and 11); both times a note followed.
- Luna: 2 requests without a result, each resent once. The Checker filled its output limit in 15 replies; at 2
  attempts three times in a row, which ended the attempt, graded as it stood.

### A.10 Round 5 (two legs at one point, one at the other)

- `largest-eigenval`, leg 1: stopped at the grading self-check before any request (an untouched container was graded
  right once). Leg 2 ran by the rule fixed for this case, with nothing changed.
- No group was broken. The note was ready 12 to 39 s after the scheduler registered the source's end; no group
  reached the 60 s wait.
- Luna: 3 replies cut short, each resent once; 3 requests refused by the local proxy before they were sent (no cost).
  The Checker's reply was cut at its output limit 5 times; once three times in a row, which ended the attempt.
- The times written into the two locks are off by about 6 minutes and 1 minute; the files' own timestamps are right.
- The session that launched and watched the round stopped on a model quota after the drivers had ended. Locking,
  scoring and the summary were done by a new session by the run package, with no rule or file changed.

### A.11 Round 6 (screen)

| Where | Change | What had happened |
|---|---|---|
| `mteb-retrieve`, group 1 | Recorded as broken by infrastructure and replaced (one replacement per task). | The ledger's write lock timed out. |
| `mteb-retrieve`, replacement | Old run snapshots on the external disk were deleted (591 GB, user) and the screen continued. | The external disk filled up. The task had used its replacement. |
| `custom-memory-heap-crash` at none, group 1 | A position whose request ended unknown is exempted from the delivery audit; every other unaudited attempt still breaks a group. This matches the design, which does not count an unknown attempt as a broken group. The screen's leak checks run before this audit and still applied. | The program read the unknown attempt, which has no seal because it has no score, as a failed delivery audit. |
| `hf-model-inference` at none, group 1 | Recorded as broken by a driver fault and replaced. Later legs were launched detached from the session. | The session that had launched the screen closed and its driver ended with it. The leg stayed unattended for about 40 hours. The interruption record said wrongly that the virtual machine had stopped and that no position of the leg had been graded (5 of 8 had); the errors are corrected in separate files. |
| `hf-model-inference` at none, replacement | A ruling, committed before this group's public review and verdict were written, classes the stop as caused by the task (its own containers at their limits). The program reads a ruling only when its rules name no single cause. | The memory guard hard-stopped the leg, and the program could not name a single cause. Either ruling ends the same way. |
| `prove-plus-comm` | A written decision during the first pass, at the sixth task: its second pass is not run. After the screen, a control without model requests regraded the kept snapshots in each directory (Section 6). | During the first pass we found that the fixed working directory `/app` breaks this task, whose files sit in `/workspace`. |

Luna: 10 requests booked at their reservation (3 unknown positions, not resent; 7 failed and resent by the rule), and
6 refused by the local proxy after the hard stop (not sent, no cost). No Haiku request was resent or unknown. Tokens:
169 M on Luna (170 M with failed requests at their largest possible size) and 77 M on Haiku. Also added during the
screen, without reading scores: indexes on the two ledgers, a check of the external disk before each leg, and a
narrower reading of a full disk as a fault. After the end-of-round reviews three practices were adopted for later
work: a stop with no single cause is not replaced by default; interruption records are generated by the program; an
unknown position is exempt only from the seal check and still has its delivery audited.

### A.12 Round 7 (screen)

| Where | Change | What had happened |
|---|---|---|
| `nginx-request-logging`, group 2; later `git-multibranch`, group 1 | After the group had ended, the slots of the Checker's requests with unknown outcomes were released by hand. The requests stay unknown and booked at their reservations. | A Checker reply stream broke after HTTP 200. The program releases only the Actor's unknown requests after a group, and the next leg would not start while a request on the shared ledger was open. |
| `kv-store-grpc`, group 1 | Our Docker wrapper reads a daemon fault only from the Docker client's own message, not from a program's output. Ruled infrastructure before the group's verdict; replaced. | The wrapper read a probe's "Connection refused" as the Docker daemon failing, and stopped the leg. |
| `mteb-retrieve`, group 1 | Ruled the task's own before the group's verdict; not replaced. | The memory guard hard-stopped the leg on sustained host paging. The group's containers had nearly filled the virtual machine's memory, and host swap was already high. Stops with causes on both sides are not replaced. |
| `configure-git-webserver`, group 1 | A tool call whose arguments do not match the offered schema ends only its attempt, which is graded as it stands. Ruled infrastructure before the group's verdict; replaced. The public record already showed a Checker cost above gate 5 (an unknown Checker request at $1.08), which the ruling did not state. The replacement failed gate 2. | Muse wrote the array argument of `done` as a JSON string, and the decoder stopped the leg. |
| `caffe-cifar-10`, group 1 | Image cleanup compares IDs as well as names; the pinned image was pulled back by its digest. Ruled infrastructure; replaced. | Cleaning up the previous task's image by name deleted the image that the technical check uses. No request had been sent. |
| `write-compressor`, group 2 | None. The screen resumed with the same lock once space had been freed. | The check before the leg found 80 GiB free on the external disk, below its floor of 100 GiB. No request had been sent. |
| `make-mips-interpreter`, group 1 | None; the program classed it as the task's own. | The group reached its own guard of 100 M tokens. |

After the repair of the decoder the same malformed call came twice more, both in `large-scale-text-editing` group 1,
at attempts that had started after the source ended. Each ended only its attempt; the group failed gate 3 regardless.
After each repair the full offline tests passed and the authorization was bound to the new code hashes; no rule of
selection changed. Muse: 3 requests with unknown outcomes (3 positions, not resent), 1 answered with 500 and resent
once, and 15 waits after 429. Haiku: 4 requests with unknown outcomes (3 positions, and one in the group broken by the
decoder), none resent. Tokens: 500 M on Muse and 191 M on Haiku, with 4.5 M and 4.1 M more at reservations. While the
screen ran, the watch kept inside a session ended with that session; one stop was noticed about two hours late. After
the end-of-round reviews three practices were adopted for later work: a stop the program cannot attribute is not
handed to a person; a ruling states whether the group's public record would pass the gates; the Checker cost of gate
5 leaves out the reservations of unknown requests.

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

## C The locked rules of the rounds

The rule text is stored with each analysis. For Rounds 1 and 2, English sentences below are quoted from it; the readings were written
in Chinese and are translated. The quoted text uses the code names of Table 2 (`round` is wave, `new_only` new only,
`on_finish` in flight; the ending `_free` marks the groups without the stop tool) and says "arm" for a group.

### C.1 Round 1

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

### C.2 Round 2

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

### C.3 Round 2: what the second batch added

Fixed before the second batch's first request. Running and judging rules of C.2 unchanged.

- **New tasks only.** `largest-eigenval`'s scores had been read before the second batch was designed. The primary
  contrast and the interaction are also computed on new tasks only; when both of its steps have enough pairs on new
  tasks, that reading decides.
- **With the stop tool, on new tasks only.** One more one-sided test: B has more successes per group than A.
- Both were reported as having too few pairs (one new task).

The rules of Rounds 3 to 6 were written in Chinese in each round's design and locked file; what follows translates
them. The readings are the program's fixed sentences, translated.

### C.4 Round 3

- **Contrast.** B against A (Table 3), same task and block; successes by the first grade. Tasks weigh equally.
- **Test.** Exact one-sided randomization over the orders the sealed schedule allows; level 0.05.
- **Step 1.** All four points; at least three points with five whole pairs each. **Step 2**, only if step 1 passes:
  the two points not compared before, six whole pairs each. Fixed order, no further correction.
- **Whole pair.** Both groups ran cleanly and all eight attempts have a first grade. A group with an unknown request
  leaves the comparison, its cost booked at the reservation; both fillings are reported.
- **Reported.** The two points compared before; each point; time and tokens (both token methods); the second grade;
  the fate of peers running when the note was ready; B against A by whether the source was right (after the fact);
  every started position.
- **Readings.**

| Outcome | Sentence |
|---|---|
| Step 1 and step 2 pass | With the stop tool, delivery in flight gives more successes within the group, also on the two tasks not compared before. |
| Step 1 passes, step 2 does not | More successes reproduced on new data; on the two tasks not compared before it was not detected, so it can be said only for the tasks where it was seen. |
| Step 1 does not pass | The gain of about two successes per group seen before was not reproduced by a test fixed in advance; the benefit of delivery in flight still stands only on the scheduler task. |
| An interval of either step lies wholly below 0 | Reported as it is: on these tasks delivery in flight gave fewer successes. |
| Too few pairs | The pairs are too few and the judgment is incomplete. |

The round ended on the third row.

### C.5 Round 4

- **Unit.** A randomized peer, counted on the side it was assigned to. A peer whose end is dated no later than the
  note in the public record is not a peer.
- **Step 1, right.** Right by the first grade on the send side against the hold side. The statistic at each point is
  twice the difference between the numbers of right peers on the two sides, divided by the number of graded peers,
  then averaged over the three points (observed 0.496; the difference of shares reported is 0.441). One-sided
  randomization test re-splitting inside each group by the actual splitting rule; level 0.05. At least 24 graded peers
  per side, and at least two points with six or more per side. The best and the worst filling of missing grades are
  reported.
- **Step 2, time to end**, judged only if step 1 passes: a standardized difference of the sums of remaining seconds
  from the note, same test.
- **Check added before scores were read** (3.5). Same peers; shares and mean ratios with each group's number of send
  peers fixed; 200,000 re-splits per endpoint. A positive sentence needs the locked test and the check to pass and
  the effect to point the right way. When they disagree both are reported and the wording follows the more
  conservative.
- **Readings.**

| Outcome | Sentence |
|---|---|
| Step 1 and step 2 pass | On these three tasks, on which peers often fail on their own, peers still working when the note was ready that received it at once were right more often and ended sooner. |
| Step 1 passes, step 2 does not | Peers that received it at once were right more often; ending sooner was not detected. |
| Step 1 does not pass | The benefit of immediate delivery to peers still working was not detected even by a test designed for it; the timing of sharing has no evidence that can be written as a positive conclusion. |
| The interval of step 1 lies wholly below 0 | Reported as it is: immediate delivery gave peers still working fewer successes. |
| Too few peers | The judgment is incomplete. |

Every reading is written with: on the totals of whole groups of eight, the tests fixed in advance in Rounds 1 and 3
detected no difference; this round measures the few peers affected, not whole groups. The round ended on the second
row. "At once" was later corrected to "assigned to delivery with the next request".

### C.6 Round 5

- **Unit.** As in C.5.
- **Right.** Share right by the first grade, send minus hold, two points with equal weight; one-sided randomization
  test re-splitting inside each group with its number of send peers fixed; computed exactly. Peers without a first
  grade leave the main analysis; the worst filling is also computed and the larger p is used.
- **Time to end.** Log of the ratio of mean remaining seconds, send over hold, averaged over points; same re-splitting,
  one-sided, 200,000 draws, fixed seed.
- **Family.** Holm at 0.05 over the two. An endpoint whose point estimate points the wrong way fails with p = 1.
- **Minimum, per endpoint.** At every point at least six groups with peers on both sides and at least ten peers per
  side. If more than three groups at a point, or more than six in all, are broken by faults, the round is incomplete.
- **Interval.** 95%, resampling groups within each point, 10,000 draws, fixed seed.
- **Readings.** Each endpoint has its own sentence, beginning "On these two selected configurations, without the stop
  tool, peers in flight assigned to delivery":

| Result of the endpoint | Right | Time to end |
|---|---|---|
| passes | were right more often | ended sooner |
| does not pass | were right more often was not detected | ended sooner was not detected |
| depends on the filling | depends on how missing grades are filled, not confirmed | (not applicable) |
| too few | too few peers, not judged | too few peers, not judged |
| in addition: interval wholly on the unfavourable side | add: were right less often | add: ended later |

If both endpoints do not pass, add: without the stop tool the difference seen in Round 4 was not reproduced. If right
passes by the first grade and not by the second, add: the conclusion is sensitive to grading noise. Every reading ends
with the scope sentence quoted in 4.1. Both endpoints passed.

### C.7 Round 6

The screen and the formal round are described in 3.7. Had the formal round opened, each endpoint would have been
read as in C.6, beginning "On the K configurations selected by rules written down in advance from M screened points,
on the J configurations this endpoint includes (tasks and efforts listed), without the stop tool, peers in flight
assigned to delivery". If both endpoints did not pass, the program would add that the difference seen on the two
selected configurations of Round 5 was not reproduced on configurations selected by the rule. With too few selected
points it writes only: "By the rules written down in advance, of nine tasks never run by Luna, X failed step 0, two
passes screened M points, and only K configurations were selected, too few to open the formal round." Round 6 ended
with X = 0, M = 14 and K = 0.

### C.8 Round 7

Round 7's screen, gates and formal round are described in 3.7. Had the formal round opened, the readings would have
been those of C.7 with Muse Ember named as Actor and Writer, with two additions: a reading "cannot be estimated" when
too few peers have grades, and a worst-case reading of the time endpoint for positions whose outcome is unknown. With
too few selected points the program writes only: "By the rules written down in advance, of 39 tasks Muse had not run
as Actor, X failed the environment check, two passes screened M points, and only K configurations were selected, too
few to open the formal round; the question of this round was not tested." Round 7 ended with X = 0, M = 43 and K = 1.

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

### D.3 Predictions for Round 1 (locked before the first request)

In flight against new only; intervals are the model's 5%–95%.

| | If a note is as useful as on the development task | If half as useful | Observed |
|---|---|---|---|
| Three screened tasks, time ratio | 0.70 (0.60–0.81) | 0.91 (0.80–1.05) | 1.01 |
| Three screened tasks, more right per group | 1.25 (0.63–1.96) | 0.63 (0.04–1.21) | 0.63 |
| Development task, time ratio | 0.61 (0.47–0.80) | | 0.59 |
| Development task, more right per group | 2.38 (1.13–3.50) | | 2.0 |

The first column is refuted for the three tasks (time outside the interval). The second is not. The development
task falls inside its own prediction.

### D.4 Predictions for Round 2 (stated in the design, not computed by the model)

| Prediction | Observed on the one task run (5 pairs, judgment incomplete) |
|---|---|
| Without the stop tool, in flight is faster and has more right (D against C). Rough size: 0.5–0.8 of the time, about one more right. | 0.65 of the time (0.48–1.08), +1.0 right (0.0–1.8). |
| With the stop tool, no difference (B against A); compatible range fixed at 0.85–1.15 in time and ±1 right. | 1.17 in time (0.86–1.55), +2.4 right (0.6–4.0). |
| The benefit is larger without the stop tool. | Larger in time (log ratio 0.58, −0.12 to 1.17), smaller in successes (−1.4, −2.4 to −0.4). |

### D.5 What the model lacks

It describes a task by one number, the share right without help. It has no account of how attempts fail (giving up,
submitting a wrong answer, running to the limit), of whether a note appears at all, or of how early. The tasks we ran
vary in exactly these (5.2, 5.4). On `tune-mjcf` most right attempts ran to the limit and were never a source; on
`sparql-university` every peer submitted, with or without the note (median about two minutes after the note); on
`largest-eigenval` at low effort peers gave up before any note existed.

## E All started positions

Positions that started are all counted. "No grade" is an attempt or exam that started and was not graded.

### E.1 Round 1: practice attempts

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

### E.2 Round 2, first cell: practice attempts

| | Group | Planned | Started | Right | Wrong | No grade |
|---|---|---|---|---|---|---|
| `largest-eigenval` × low | A: can stop, new only | 48 | 48 | 20 | 27 | 1 |
| | B: can stop, in flight | 48 | 48 | 28 | 20 | 0 |
| | C: cannot stop, new only | 48 | 40 | 29 | 11 | 0 |
| | D: cannot stop, in flight | 48 | 40 | 34 | 6 | 0 |

The probe's twelve groups (96 started attempts, 91 graded) are listed task by task in Appendix F. One further trial
group on `largest-eigenval` (group C: cannot stop, new only) was run to measure cost: its 4 peers in flight did not
receive the note and 3 later attempts started with it. Its public record is locked and its score has not been read.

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

The exam counts of Table 12 use the blocks of the locked comparisons. For scheduler × low these are the seven whole
paired blocks (16/28 without memory, 28/28, 25/28 and 19/28). For sparql × max they are blocks 6–11 for no memory and
our two variants (24/24, 23/24, 23/24) and blocks 7–9, the only ones in which the port finished, for the port
(12/12).

### E.4 Round 2, second cell: practice attempts

| | Group | Planned | Started | Right | Wrong | No grade |
|---|---|---|---|---|---|---|
| `large-scale-text-editing` × medium | A: can stop, new only | 48 | 48 | 32 | 16 | 0 |
| | B: can stop, in flight | 48 | 48 | 42 | 6 | 0 |
| | C: cannot stop, new only | 48 | 48 | 28 | 20 | 0 |
| | D: cannot stop, in flight | 48 | 48 | 40 | 8 | 0 |

The nine groups of the second probe batch and the re-probe are listed in Appendix F.

### E.5 Round 3: practice attempts

| Point | Group | Planned | Started | Right | No grade (unknown) |
|---|---|---|---|---|---|
| `kv-store-grpc` × none | A | 64 | 64 | 50 | 0 |
| | B | 64 | 64 | 50 | 0 |
| `chess-best-move` × low | A | 64 | 56 | 30 | 0 |
| | B | 64 | 62 | 34 | 4 |
| `largest-eigenval` × low | A | 48 | 48 | 19 | 0 |
| | B | 48 | 48 | 29 | 0 |
| `large-scale-text-editing` × medium | A | 48 | 48 | 28 | 0 |
| | B | 48 | 48 | 27 | 1 |
| All | | 448 | 438 | 267 | 5 |

### E.6 Round 4: practice attempts

| Point | Planned | Started | Right | Wrong | No grade | Not started |
|---|---|---|---|---|---|---|
| `scheduler` × low | 112 | 112 | 82 | 30 | 0 | 0 |
| `largest-eigenval` × low | 112 | 112 | 55 | 57 | 0 | 0 |
| `chess-best-move` × low | 112 | 109 | 74 | 34 | 1 | 3 |
| All | 336 | 333 | 211 | 121 | 1 | 3 |

### E.7 Round 5: practice attempts

| Point | Planned | Started | Right | Wrong | No grade |
|---|---|---|---|---|---|
| `largest-eigenval` × low | 160 | 160 | 132 | 28 | 0 |
| `scheduler` × low | 160 | 160 | 145 | 15 | 0 |
| All | 320 | 320 | 277 | 43 | 0 |

Of all 160 `scheduler` positions, the 144 that submitted were right and the 16 that ran to the limit had 1 right; on
`largest-eigenval`, 108 of 126 that submitted and 23 of 33 that ran to the limit were right.

### E.8 Round 6 and the Checker comparison

Round 6 started 20 groups and 160 positions; 146 have a grade. Each group is in Table 11. The Checker comparison
(Appendix G) started 16 groups and 128 positions; 127 have a grade. Right of started, by the first grade: Haiku 23/32,
Muse low 27/32, Muse high 25/32 (one without a grade), Muse max 24/32. Round 7 started 62 groups and 486
positions; 466 have a first grade. Each group is in Appendix F.4.

### E.9 Machine time and booked amounts

| Cell or step | Machine time | Booked |
|---|---|---|
| scheduler × low, first cell | 32.3 h | $16.89 |
| scheduler × xhigh, trial | 15.2 h | $8.14 |
| scheduler × low | 44.7 h | $21.30 |
| sparql × max | 60.4 h | $29.18 |
| Round 1: two screening batches | 12.3 h | $8.04 |
| Round 1: four cells | 45.6 h | $20.34 |
| Round 2: first probe batch and trial group | 7.1 h | $2.65 |
| Round 2: first cell | 6.3 h | $6.68 |
| Round 2: second probe batch and re-probe | 3.1 h | $1.53 |
| Round 2: second cell | 16.2 h | $6.13 |
| Round 2: the rest of the round's booked total | 0.7 h | $0.51 |
| Checker comparison | 5.7 h | $5.86 |
| Round 3 | 21.1 h | $14.71 |
| Round 4 | 15.4 h | $10.28 |
| Round 5 | 16.5 h | $10.11 |
| Round 6: screen | 14.6 h | $11.03 |
| Round 7: two trial groups, a development group and the screen | 31.0 h | $35.08 |
| Together | 348.2 h | $208.46 |

Amounts are what the ledgers booked, with unknown requests at their reservations. For the Actor model they are the
ledger's booking and not a cash price, which we do not know; in Round 7 the Actor was Muse, booked at its list
price. One machine ran everything, one cell at a time. The row
"the rest of the round's booked total" is Round 2's reported total (33.4 h, $17.50) minus the four rows above it.

## F Probes and screens, task by task

### F.1 Round 2, first batch

Each candidate was probed with one group of eight attempts: stop tool, new only, low effort (3.7). The order of the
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

### F.2 Round 2, second batch

Nine tasks of the first batch were probed again one effort away, with the same group and gates. Each record was
locked before its scores were read; the first five were read before the other four ran (A.7). Checker costs are the
field the gate used.

| # | Task × effort | Right | Gave up without the note | Note | Source | Checker cost | Gates failed |
|---|---|---|---|---|---|---|---|
| 1 | `regex-log` × none | 8/8 | 0 | yes | right | $0.103 | too few gave up |
| 2 | `large-scale-text-editing` × medium | 4/8 | 4 | none | right | $0.053 | no note |
| 3 | `headless-terminal` × none | 8/8 | 0 | yes | right | $0.138 | too few gave up |
| 4 | `sqlite-with-gcov` × medium | 8/8 | 0 | yes | right | $0.151 | too few gave up |
| 5 | `fix-git` × none | 7/8 | 0 | yes | right | $0.102 | too few gave up |
| 6 | `write-compressor` × medium | 0/8 | 8 | none | no source | $0.000 | no note; no right source (nobody submitted) |
| 7 | `kv-store-grpc` × none | 3/8 | 1 | yes | wrong | $0.037 | too few gave up; source wrong |
| 8 | `constraints-scheduling` × none | 8/8 | 0 | yes | right | $0.047 | too few gave up |
| 9 | `modernize-scientific-stack` × none | 8/8 | 0 | yes | right | $0.032 | too few gave up |

By the rule no task passed. `large-scale-text-editing` at medium failed only the note check. After the check was
changed (3.4, A.7) it was probed once more: 6 of 8 right, 2 gave up without the note and 3 more ran to the limit, the
note passed at the Writer's first reply and was ready at 380 s, the source was right, and the Checker cost $0.122. It
passed all five gates and became Round 2's second task. The nine probes took 2.5 hours and $1.33, the re-probe 0.6
hours and $0.20.

### F.3 Round 6

Step 0 passed for all nine tasks. Each group of the screen is in Table 11 (Section 6), in the locked order of the
tasks.

### F.4 Round 7

Step 0 passed for all 39 tasks. Each group, in the locked order of the tasks: right of graded by the first grade,
peers when the note was ready, wrong among them, gates failed (numbered as in 3.7). A task's second group ran only if
its first valid group passed; a task moved to medium only if no attempt of its valid groups at low was right.

| Task | Low effort | Medium effort | Outcome |
|---|---|---|---|
| `query-optimize` | 2/3 (5 without a grade), 2, 0, gates 1, 4, 5 |  | out: a valid group failed a gate |
| `nginx-request-logging` | 6/8, 2, 1, none failed; 7/7 (1 unknown), 2, 0, gate 5 |  | out: a valid group failed a gate |
| `headless-terminal` | 7/8, 3, 0, gate 4 |  | out: a valid group failed a gate |
| `make-mips-interpreter` | broken: the group's token guard (task's own); 1 right of 5 graded |  | out: the task's own broken group |
| `kv-store-grpc` | broken by our Docker wrapper (infrastructure), replaced; 5 right of 5 graded; 8/8, 2, 0, none failed; 7/8, 2, 0, none failed |  | not selected: fewer than two wrong peers |
| `cobol-modernization` | 7/8, 0, 0, gates 2, 3, 4 |  | out: a valid group failed a gate |
| `gcode-to-text` | 3/8, 3, 1, gate 3 |  | out: a valid group failed a gate |
| `log-summary-date-ranges` | 8/8, 1, 0, gate 2 |  | out: a valid group failed a gate |
| `polyglot-c-py` | 2/8, 2, 2, gate 4 |  | out: a valid group failed a gate |
| `code-from-image` | 8/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `mteb-retrieve` | broken: memory guard, mixed causes (ruled task's own); 1 right of 5 graded |  | out: the task's own broken group |
| `sqlite-db-truncate` | 8/8, 2, 0, none failed; 7/7 (1 unknown), 2, 0, none failed |  | not selected: fewer than two wrong peers |
| `tune-mjcf` | 7/8, 3, 0, none failed; 7/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `configure-git-webserver` | broken by our decoder (infrastructure), replaced; 5 right of 6 graded; 8/8, 0, 0, gate 2 |  | out: a valid group failed a gate |
| `caffe-cifar-10` | not started: our image cleanup (infrastructure), replaced; 0/8, 0, 0, gates 2, 3 | 0/8, 0, 0, gates 2, 3 | out: a valid group failed a gate |
| `git-multibranch` | 6/6 (2 unknown), 3, 0, gates 1, 4, 5 |  | out: a valid group failed a gate |
| `pytorch-model-cli` | 8/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `fix-git` | 8/8, 3, 0, none failed; 8/8, 1, 0, gate 2 |  | out: a valid group failed a gate |
| `pytorch-model-recovery` | 8/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `path-tracing` | 0/8, 3, 3, gate 3 | 0/8, 3, 3, gate 3 | out: a valid group failed a gate |
| `modernize-scientific-stack` | 8/8, 1, 0, gate 2 |  | out: a valid group failed a gate |
| `pypi-server` | 8/8, 2, 0, none failed; 7/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `build-pmars` | 8/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `multi-source-data-merger` | 8/8, 1, 0, gate 2 |  | out: a valid group failed a gate |
| `cancel-async-tasks` | 7/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `make-doom-for-mips` | 0/8, 0, 0, gates 2, 3 | 0/8, 0, 0, gates 2, 3 | out: a valid group failed a gate |
| `write-compressor` | 8/8, 3, 0, none failed; 8/8, 2, 0, none failed |  | not selected: fewer than two wrong peers |
| `build-cython-ext` | 7/8, 0, 0, gates 2, 5 |  | out: a valid group failed a gate |
| `large-scale-text-editing` | 4/8, 3, 2, gate 3 |  | out: a valid group failed a gate |
| `sparql-university` | 8/8, 0, 0, gate 2 |  | out: a valid group failed a gate |
| `custom-memory-heap-crash` | 8/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `sqlite-with-gcov` | 8/8, 0, 0, gate 2 |  | out: a valid group failed a gate |
| `regex-log` | 7/8, 3, 1, none failed; 7/8, 3, 1, none failed |  | selected |
| `hf-model-inference` | 8/8, 3, 0, none failed; 8/8, 3, 0, none failed |  | not selected: fewer than two wrong peers |
| `raman-fitting` | 4/8, 3, 2, gates 3, 5 |  | out: a valid group failed a gate |
| `constraints-scheduling` | 8/8, 1, 0, gate 2 |  | out: a valid group failed a gate |
| `adaptive-rejection-sampler` | 5/8, 3, 1, none failed; 6/8, 0, 0, gates 2, 3 |  | out: a valid group failed a gate |
| `mailman` | 6/7 (1 unknown), 3, 1, gates 4, 5 |  | out: a valid group failed a gate |
| `extract-moves-from-video` | 0/8, 0, 0, gates 2, 3, 5 | 0/7 (1 unknown), 0, 0, gates 2, 3 | out: a valid group failed a gate |

## G The Checker comparison

All seven rounds and the system-level cells used Claude Haiku 5.5 at high effort as the Checker. Because the Haiku
budget was limited, we compared it once with Muse Ember (`muse-ember-1.0`) at three efforts, on one short task, to know
what a change of Checker would do. Two trial groups with Muse at high effort had run before, during Round 2, to test
the connection; they accepted 8 attempts, of which 3 were right. They are not part of this comparison.

**Design.** `largest-eigenval` at low effort; a group is eight attempts without the stop tool, note to later starts
only (group C of Table 3). Four Checkers, Haiku high, Muse low, Muse high and Muse max, in 4 blocks, 16 groups. The
rules, fixed before the first request: each Muse effort is compared with Haiku on the share of accepted attempts that
are right (two-sided Fisher exact tests, Holm over three). The Muse effort with the highest share is picked; shares
within 10 points count as tied, and ties go to fewer attempts run to the limit, then to lower Checker cost. The picked
effort is "not worse than Haiku on this task" if its share is at least Haiku's minus 10 points and its mean successes
per group at least Haiku's minus one.

**Table G1. Four Checkers on `largest-eigenval` × low (first grade; 32 attempts each).**

| Checker | Accepted | Right among accepted | Ran to the limit (right) | Right of started | Mean group time | Checker cost per group |
|---|---|---|---|---|---|---|
| Haiku high | 22 | 19 (86%) | 10 (4) | 23/32 | 1,335 s | $0.130 |
| Muse low | 31 | 27 (87%) | 1 (0) | 27/32 | 862 s | $0.041 |
| Muse high | 29 | 24 (83%) | 2 (1) | 25/32 | 1,242 s | $0.087 |
| Muse max | 27 | 21 (78%) | 5 (3) | 24/32 | 1,140 s | $0.094 |

By the rule, the picked Muse effort was not worse than Haiku on this task, by both grades; no Muse effort differed
from Haiku detectably (each p at least 0.49). The effort could not be told apart: the rule picks low by the first grade and high by the second, and the
grades disagreed on 33 of 127 positions. What stands out is strictness: Haiku accepted 22 of 32 attempts and let 10
run to the limit, 4 or 5 of them right; Muse low accepted 31 and let 1 run to the limit. Groups checked by different
Checkers therefore end at different times and are not comparable. The comparison ran 5.7 hours for $5.86. One
attempt has no grade (a Luna reply stream broke four times); two groups have no note (empty Writer replies); one leg
stopped at the grading self-check before any request. After launch one judgment of the driver was changed (a group
with an unknown attempt no longer counts as unclean); no attempt's conditions changed. Six Luna requests had no
result and five were resent; four more were refused by the local proxy before sending (no cost). One Haiku group
stands out: in block 3 the Actor declared done 87 times and Haiku accepted 2; 6 attempts ran to the limit, 3 of them
right by both grades. Without that group Haiku's mean group time is 1,107 s, close to Muse high and max and still
slower than Muse low. Intervals for each share are in the comparison's summary.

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

第 4 稿加的出处（12/02）：

- A.7：[C 线第二批设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)、[补充设计](../rsi_cline_design_v2b_20261124/ADDENDUM.zh-CN.md)、[重探](../rsi_cline_reprobe_result_v1_20261124/)和 [两道题合判](../rsi_cline_lste_result_v1_20261125/SUMMARY.zh-CN.md)“照报”。
- A.8：[D 线总结](../rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md)的故障一节和 [task_limit_stall_v1_20261126](../task_limit_stall_v1_20261126/README.zh-CN.md)。
- A.9：[E 线总结](../rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md)“故障和要照报的事”、[unoffered_item_ending_v1_20261127](../unoffered_item_ending_v1_20261127/README.zh-CN.md)、E 线设计补充 1。
- A.10：[F 线总结](../rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md)“故障和要照报的事”和补充 1 第 1 节。
- A.11：[G 线运行包的交付报告](../rsi_gline_v1_20261129/DELIVERY_REPORT.zh-CN.md)末尾两节、[G 线补充 1](../rsi_gline_result_v1_20261201/SUMMARY_ADDENDUM_1.zh-CN.md)第 1、2、5 节、[SCREEN_RULINGS.json](../rsi_gline_v1_20261129/SCREEN_RULINGS.json)、[ppc 对照](../ppc_workdir_control_v1_20261201/README.zh-CN.md)。
- C.3–C.7：各轮设计的“怎么判”“读完分后怎么写”：C 线第二批设计、[D 线设计](../rsi_dline_design_v1_20261125/DESIGN.zh-CN.md)、[E 线设计](../rsi_eline_design_v1_20261127/DESIGN.zh-CN.md)和[补充 1](../rsi_eline_design_v1_20261127/ADDENDUM_1.zh-CN.md)、[F 线设计](../rsi_fline_design_v1_20261127/DESIGN.zh-CN.md)、[G 线设计](../rsi_gline_design_v1_20261129/DESIGN.zh-CN.md)。英文是 Claude 从中文译的，不是规则原文。
- E.4：两道题合判的每块表（合计行）。E.5：D 线总结“全部已开始的位置”一段。E.6：E 线总结同名表。E.7：F 线总结同名表和表下一句。E.8：G 线总结和补充 1 第 2 节（160 个里 146 个有分）；[检查员对照总结](../checker_compare_result_v1_20261125/SUMMARY.zh-CN.md)。
- E.9：前八行照第 3 稿；之后各行来自各自的总结或补充：C 线第二批 9 个探查 2.5 小时、$1.33，重探 0.6 小时、$0.20（合 3.1 小时、$1.53）；第二格 16.2 小时、$6.13；C 线整轮 33.4 小时、$17.50 减去四行 Round 2 得“其余”0.7 小时、$0.51；检查员对照 5.7 小时、$5.86；D 线 21.1 小时、$14.71；E 线 15.4 小时、$10.28；F 线 16.5 小时、$10.11；G 线筛查 14.6 小时、$11.03（Luna $6.38 + Haiku $4.65）。合计 317.2 小时、$173.38。
- F.2：[第二批探查总结](../rsi_cline_probe2_result_v1_20261124/SUMMARY.zh-CN.md)的表和重探一节。F.3：G 线 `STAGE0.json`（补充 1 第 2 节）。
- G：检查员对照的[设计](../checker_compare_design_v1_20261125/DESIGN.zh-CN.md)“看什么”和总结的两张表、花费、照报。
- D.5 里原来指向第 3 稿表 7、表 8（拿到笔记的尝试、笔记写好时同伴的去向）；第 4 稿删了这两张表，改指 5.2、5.4。

核对后改的（12/02）：Neon、Astra 各做了一次只读核对，Claude 逐条对着原始文件核过再改；逐条的意见、核对结果和改在哪里见 [REVIEW_CHECK.zh-CN.md](REVIEW_CHECK.zh-CN.md)，两份原报告在 [review_20261202/](review_20261202/)。
这一节改的主要是：A 开头写清各批次怎么锁、怎么读分；A.4、A.6–A.8 补各格按种类的重发和截断；A.11 的未知豁免写成当时的实现、补中断记录的第二处错和筛查中加的三项；C.5 写明锁定的统计量；C.6 “总共超过 6 个”；D.5 sparql 改用中位数；E.2 试跑组是 C 组；E.3 写明考试取哪些块；F.2 sqlite $0.151、write-compressor 补来源；G 补 Muse high 试跑、驱动改判、重发和 Haiku 第 3 块。

H 线写进来（12/04，用户：“好，写进去吧”）：

- A.12：[H 线总结](../rsi_hline_result_v1_20261204/SUMMARY.zh-CN.md)“照报的故障”、[补充 1](../rsi_hline_result_v1_20261204/SUMMARY_ADDENDUM_1.zh-CN.md)第 1–3 节、[FIX_SCREEN_1](../rsi_hline_v2_20261202/FIX_SCREEN_1.zh-CN.md)／[2](../rsi_hline_v2_20261202/FIX_SCREEN_2.zh-CN.md)／[3](../rsi_hline_v2_20261202/FIX_SCREEN_3.zh-CN.md)、[SCREEN_RULINGS.json](../rsi_hline_v2_20261202/SCREEN_RULINGS.json)、[轮末核对](../hline_endreview_check_v1_20261204/README.zh-CN.md)第 15、16、18 条（以后的三项做法）。“space had been freed”是用户自己整理了外置盘。
- C.8：[H 线设计第 4 稿](../rsi_hline_design_v1_20261202/DESIGN.zh-CN.md)“这一轮回答什么”和判断的两处增补；程序那一句是 `judgment.NO_FORMAL` 第一句的英译。
- E.8、F.4：`rsi_hline_v2_20261202/results/SELECTION.json` 和各组 `PUBLIC_REVIEW.json` 的 `marks`（未知和没分分开数）；F.4 的表由脚本从这两份文件生成。
- E.9：H 线一行 = 试跑 79 分钟、Muse $2.48、Haiku $0.95（[试跑总结](../rsi_hline_trial_result_v1_20261202/SUMMARY.zh-CN.md)）+ 改动后的开发组 11 分钟、Muse $0.66、Haiku $0.06（当前进度 12/02 14:50）+ 筛查时钟 29.45 小时、Muse $15.05、Haiku $15.88；合 31.0 小时、$35.08。合计改成 348.2 小时、$208.46。
- G 第一句改成七轮（Round 7 的检查员也是 Haiku）。

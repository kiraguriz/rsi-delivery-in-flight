# 3 Method (draft 4)

> 2026-12-02，论文第 3 节第 4 稿，正文用英文。按[提纲第 4 稿](OUTLINE.zh-CN.md)改：3.1–3.4、3.8、3.9 沿用[第 3 稿](../paper_draft_v3_20261124/METHOD.en.md)，补写手的两处修补；新加 3.5（在途同伴的组内随机，Round 4、5）、3.6（整组的三轮，Round 1–3）、3.7 里的 Round 3 选点和 Round 6 筛查、3.10（各轮的先后和当时知道什么）。表号顺延：协调方式是表 2，2×2 是表 3。这一节只写怎么做的，不写结果。

## 3.1 Tasks, roles and grading

We use tasks from Terminal-Bench 2.0 (Merrill et al., 2026). Before any task material is opened, tasks are filtered
by an exclusion list (security- and biology-related tasks) that is fixed across all our experiments. Each attempt
runs in a fresh container of the task's own image with the task's own resources (1 CPU, 2 GB) and its own agent time
limit (900 s for most tasks we report, 1,800 s for `scheduler`; 600 s to 1,800 s among all tasks screened and
probed).

Three roles take part in practice:

- **Actor.** GPT-6 Luna at one reasoning effort per cell (none to max in the cells we report). It works in the
  container through a shell tool. In Round 7's screen Muse Ember (`muse-ember-1.0`) took Luna's place as Actor and as
  Writer (3.7).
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

A group is eight attempts at the same task, at most four at a time. Every attempt starts in a fresh container with
the same instruction.

In the default setting the Actor also gets a **stop tool**. A stop call in the first half of the time limit is
refused, up to five times, and the Actor is told how much of its time has passed. An attempt then ends in one of
three ways: the Actor declares done and the Checker accepts (*submitted*), the Actor stops (*gave up*), or the time
limit is reached (*limit*). An attempt is also *cut* when the Checker fills its output limit three times in a row on
one check. In the **no-stop** setting the tool is absent, as in RSIAgent: an attempt ends when the Checker accepts, at
the time limit, or by such a cut. One sentence of the prompt changes with it (the reminder sent after a reply without
a tool call no longer mentions stopping). Whatever way an attempt ends, the container is graded as it stands.

The group's **source** is its first attempt that ends submitted, that is, the first the Checker accepted. A group in
which the Checker accepts no attempt has no source. The source is not graded before it is used, so a note can come
from a wrong attempt. A group has one source and at most one note; the note is never revised. The
note is **ready** at the moment it passes the Writer's check and is placed where the scheduler hands it out.

A group runs all eight attempts even after its note exists. The source is not graded before use and the Checker can
accept a wrong attempt, so stopping at the first note would stop on a wrong recipe some of the time. More importantly,
the fixed budget of eight is a test bench: it stands for settings in which the later attempts matter, such as a memory
that keeps being revised or a budget spread over several tasks, which we did not run (Section 8).

## 3.3 Ways to coordinate a group

The groups run the same eight attempts with the same Writer. They differ in when an attempt starts, when the note is
written, and who receives it.

**Table 2. Four ways to coordinate a group.**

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
- **Delivery.** In flight against new only holds the schedule fixed: slots are refilled and the note is written by
  the same rules. Up to the moment the note is ready the two procedures follow the same rules, but attempts differ in
  length by chance, so the note need not be ready at the same second: up to the note, in flight over new only took
  1.04 of the time over 14 pairs in Round 1, and in Round 2 B over A took 0.72 (0.57–0.93) and D over C 1.18
  (0.74–1.96), over 9 pairs each. After the note, the only difference in the rules is whether the attempts already
  running receive it. The note is
  never revised, so the memory a group ends with has the same distribution in both. This contrast measures what
  delivering the note in flight is worth in practice time, successes and tokens. Because the final memory is the same
  by design, it needs no exam.

The stop tool is a second factor, crossed with delivery in Round 2 (3.6).

**Table 3. The four groups of Round 2.**

| | note to attempts that start later | note also to attempts in flight |
|---|---|---|
| Actor can stop | A (`new_only`) | B (`on_finish`) |
| Actor cannot stop | C (`new_only_free`) | D (`on_finish_free`) |

![Figure 2](../paper_draft_v3_20261124/figures/fig_stop_timelines.svg)

**Figure 2. The four groups of Round 2, on one made-up set of attempt lengths.** With the stop tool a stuck attempt
gives up and its slot is refilled, by an attempt without the note as long as none is ready (A, B). Without it a stuck
attempt holds its slot to the time limit unless the note reaches it (C, D). The lengths are chosen by hand; they are
not measurements.

A fifth variant, `live`, also passes on peers' Checker rejections and reasons for stopping before a note exists. It
ran in the system-level cells (3.8) and is reported as a negative result.

## 3.4 The note

The Writer sees only the source's public commands and outputs: its program files and its command trace, up to 60,000
characters. It is told to treat these as data, not instructions. It writes the concrete approach, settings,
parameter values and commands that the source's final outputs show to meet the task's stated requirements, and what
failed and why. The note is at most 2,000 characters and must repeat at least three specifics of the source that are
not in the task instruction: numbers of two or more digits, or code spans and absolute paths copied exactly. The
Writer gets up to three tries; a group whose three replies all fail the check has no note. A group without a note
stays in every comparison. Hidden tests, grading details and any model's private reasoning never enter the Writer's
input, the note, or an attempt's context.

Two repairs were made to the Writer between rounds, each before the round that first used it:

- In the first rounds an empty reply was allowed when the record showed no approach that met the requirements, and
  then the group had no note. Several groups lost their note this way although their source had been accepted. From
  Round 4 on, an empty reply is asked again, within the same three tries.
- The check of copied code compares code spans also after removing backslashes, because a source file can hold one
  more level of escaping than the note. Applied to the 162 Writer replies of Rounds 1 and 2 that existed then, it
  changes the verdict of the 3 replies of one group, from rejected to accepted. This change was made after the scores
  of the first five probes of Round 2's second batch had been read, and it decided whether a task entered Round 2
  (3.7).

## 3.5 Peers in flight, randomized inside the group (Rounds 4 and 5)

The whole-group contrast of 3.3 compares two groups that differ only in the attempts running when the note is
ready. Rounds 4 and 5 compare those attempts directly, inside one group.

**The group.** A group is coordinated as new only and in flight are, with one change at the moment the note is
ready. The attempts still running at that moment are the **peers**. A sealed random number, drawn per group from a
seed committed before the round, splits the peers into two halves; with an odd number the extra peer goes to either
half by the same draw. Peers in the **send** half are assigned to receive the note with their next model request; a
send peer that ends before that request never reads it. Peers in the **hold** half do not receive it for the rest of
their attempt. Every attempt that starts after the note is ready starts with
it. A peer counts on the side it was assigned to, whether or not it made another request before ending. A peer whose
end the public record dates no later than the note is dropped before the analysis.

**Round 4** keeps the stop tool and refills the source's slot at once. **Round 5** removes the stop tool, and from the
moment the scheduler registers the source's end it starts no new attempt until the note is ready, the Writer ends
without a note, or 60 s have passed (by a monotonic clock). Registration can lag the actual end by seconds, so the rule
guarantees that peers started before the registered end; all 117 peers of Round 5 also started before the actual end.
The 60 s are counted in the group's time; a note written later than that is discarded and the group has no randomized
peers. A group without a note, or whose Writer ran out of time, counts as clean.

**Endpoints.** Both are measured on randomized peers.

- *Right*: in Round 5, the share of peers right by the first native grade, send minus hold, averaged over points with
  equal weight. Round 4 locked a statistic that counts people: at each point, twice the difference between the numbers
  of right peers on the send and the hold side, divided by the number of graded peers, then averaged over points
  (observed 0.496; the difference of shares we report is 0.441). In Round 5, peers without a first grade leave the main
  analysis, a worst-case filling (missing counted wrong on the send side, right on the hold side) is also computed, and
  the larger p is used; Round 4 reported the best and the worst filling beside the main analysis. No randomized peer of
  either round lacked a first grade.
- *Time to end*: the seconds from the note being ready to the end of the peer's attempt, a public number. Round 4
  locked a standardized difference of the sums of remaining seconds on the two sides; Round 5 locked the log of the
  ratio of mean remaining seconds, averaged over points.

**Tests.** One-sided randomization tests that re-split the peers inside each group.

- *Round 4.* Step 1 is right, step 2 is time, and step 2 is judged only if step 1 passes, each at 0.05. Before any
  score was read, an outside audit pointed out that the locked statistics count people and so can mislead when the
  two halves of a group differ in size. We then added a check that keeps each group's number of send peers fixed and
  compares shares and mean ratios. A positive sentence is written only when the locked test and the check both pass
  and the effect points the right way. This check was added after the public outcomes of the first point had been
  seen and before any score of the round was read.
- *Round 5.* Both endpoints are tested at once with the check's statistics (group sizes fixed), the right endpoint
  computed exactly and time with 200,000 re-splits, and Holm at 0.05 over the two: the smaller p must be at most
  0.025, and then the other at most 0.05. An endpoint whose point estimate points the wrong way (for right, in the main
  analysis or the worst filling) fails with p set to 1. Each endpoint needs at least six groups with peers on both
  sides and at least ten peers per side at every point; an endpoint short of this is "too few" with p set to 1, and
  the other is then judged at 0.025. If right passes with the observed grades but not with the worst filling, it reads
  as depending on how missing grades are filled. If more than three groups at a point, or more than six in all, are
  broken by faults, the round is read as incomplete.
- Intervals are 95% bootstrap intervals that resample groups within each point (10,000 draws).

**Reported, not judged.** Each point alone; the whole analysis repeated with the second grade; how peers ended
(submitted, gave up, limit, cut) and how many were right in each; tokens per peer; how long each peer had worked when
the note was ready; interference, that is, how many hold peers met a peer that started after the note; for Round 5,
how long each group waited for the Writer and how many refills the wait held back; whole-group numbers; every started
position.

**Readings fixed in advance.** Each endpoint has its own sentence. Every reading ends with the same scope sentence:
the round measures the peers that took part in the split, not whole groups; peers in one group share slots and
machines, so what a peer gains from its own note cannot be separated from what it gains from others'; the
configurations were chosen after earlier results had been seen; and the whole-group tests of Rounds 1 and 3 detected
no difference.

**What the design cannot say.** The hold half never receives this note during its attempt. The contrast is delivery
in this attempt against none, not early against late. It randomizes assignment, not reading. And it measures the
peers of a group in which half of them receive the note; the same peer in a group in which all peers receive it, or
none do, may fare differently.

## 3.6 Whole-group rounds (Rounds 1 to 3)

**Costs.** For whole groups:

- Time: from the group's first start to its last Actor end, with its note written.
- Tokens: every known token of the group's requests (Actor, Checker, Writer), cache reads and writes counted as input.
- Successes: the group's attempts with native reward 1.

A pair counts when both groups ran to their end with every request known and all eight attempts graded, whatever
happened to the block's other groups. A group that produced no note counts. Within each task the mean over its
pairs is taken, then the mean over tasks, so tasks weigh equally. Time and tokens use log ratios; successes use the
difference. Tokens are computed two ways (3.9) and the larger p is used. Intervals are 95% bootstrap intervals over
blocks, stratified by task (10,000 draws). Broken blocks are reported as they stand and are not replaced.

**Round 1: delivery under one schedule.** Each selected task runs 8 blocks. Every block runs wave, new only and in
flight, all with the stop tool; four of a task's eight blocks, chosen at random, also run sequential. The order of
the groups inside a block comes from a fixed list of eight orders: the six orders of the three parallel groups, two
of them twice, with sequential inserted once at each of the four positions. So in flight runs before new only in four
of a task's eight blocks, and before wave in four; new only runs before wave in three. The orders are assigned to
blocks by a shuffle whose seed was sealed before the run. The development task (scheduler × low) runs the same 8
blocks and is reported separately.

- *Primary judgment*: in flight against new only on time, successes and tokens, one-sided exact randomization tests
  over the relabelings the sealed schedule allows, Holm at 0.05 over the three. It needs three tasks with six pairs
  each.
- *Reported*: in flight against wave (the schedule contrast named in the plan); sequential; time and tokens up to
  the note; the analysis without the two tasks used before, with the second grade, and with unknown outcomes filled
  both ways; locked predictions of a simple model (Appendix D).

**Round 2: with and without the stop tool.** A task runs 6 blocks, each with the four groups A to D of Table 3. The
four groups take six orders in which every group appears in every position and each of A, B and of C, D comes first
three times; orders are assigned to blocks from a sealed seed.

- *Conjecture*: giving up and refilling substitutes for delivery in flight. Locked predictions: (1) without the stop
  tool, D takes less time and has more successes than C; (2) with it, B and A do not differ; (3) the benefit of D
  over C is larger than that of B over A.
- *Primary*: D against C on time, successes and tokens, exact one-sided tests and Holm over the three. *Interaction*:
  for every block with all four groups eligible, the benefit of D over C minus that of B over A, by an exact sign-flip
  test; Holm over the two. Both need two tasks with five pairs each.
- *B against A* is read against a band fixed in advance as no difference: a time ratio of 0.85 to 1.15 and at most
  one success per group. An interval wholly inside it is compatible with no difference; one wholly outside it means a
  difference was found also with the stop tool and the conditional claim does not hold; one that crosses its edge is
  too imprecise to tell.
- When a second task was added (3.7), two judgments were added before its first request: a reading on new tasks
  only, which decides when both of its steps have enough pairs (the first task's scores had already been read); and a
  test that B has more successes than A with the stop tool, on new tasks only.

**Round 3: successes with the stop tool.** At four points (3.7), blocks of two groups, A and B of Table 3, in a sealed
order; eight blocks at two points and six at the other two, fixed before the run. One question: does B have more
successes per group than A? Step 1 tests all four points together (one-sided exact randomization test, tasks
weighted equally, at 0.05). Step 2, judged only if step 1 passes, tests the two points not compared before. Time and
tokens are reported, not judged.

## 3.7 Choosing tasks

Delivery in flight can matter only on a task where some attempts fail without help and a note helps. Every round
chose its tasks by a rule committed before its first request, with the exceptions of 3.10, and reports every
candidate.

**Round 1: screening.** A candidate point is a task at one Actor effort. Each runs three wave groups: 12 first-wave
attempts without a note, and up to 12 second-wave attempts that start with their block's note. A point is eligible
when

1. at least 10 of the 12 first-wave attempts are graded, with at least 3 right and at least 3 wrong;
2. at least half of the graded first-wave attempts that ended submitted are right;
3. the Writer gave a note in at least 2 of the 3 blocks;
4. at least 6 graded second-wave attempts started with the note, and their share right is not below the first wave's.

Candidates are taken in a fixed order, one effort per task, at most four tasks; at least three tasks were needed to
open the formal round. A first batch of seven points yielded two tasks; a second batch of three, committed before it
ran, yielded a third. The selected points are `largest-eigenval` at medium, `sparql-university` at high and
`tune-mjcf` at medium. The last two had been used in earlier experiments of ours.

**Round 2: probing.** Round 2 needs a task on which, without a note, some attempts give up and some succeed early
enough to yield a note. `largest-eigenval` at low effort was admitted on its screening numbers. Further tasks were
probed with one group each (new only, stop tool) in a fixed order. A task passes when the group ran cleanly and all
eight attempts have a first grade; the Writer gave a note that passed its check; at least two attempts that started
without the note gave up; the source's first grade is right; and the group's Checker cost is at most $0.25. The
formal round needs at least two tasks.

- The first batch probed twelve tasks we had never run, at low effort; none passed, and by the rule the formal round
  did not open. We ran the admitted task alone anyway, a deviation from that rule, with the rules of running and
  judging unchanged; its reading was fixed in advance as incomplete.
- The second batch moved nine of those tasks one effort level (six down to none, three up to medium). When the first
  five probes had run and their scores had been read, one of them, `large-scale-text-editing` at medium, had failed
  only the note check. We changed the Writer's check (3.4); the remaining four probes ran as locked, with the old
  check, and none of the nine passed by the rule. The changed point was probed again with the new check, passed all
  five gates and became Round 2's second task. Its first two probes, at low and at medium effort, had both been 4 of 8
  right; the re-probe was 6 of 8. The change was made after scores had been read and was not in the rules fixed before
  the batch; we report it as such.

**Round 3: four points.** Two points not compared before (`kv-store-grpc` at none, `chess-best-move` at low) and two
on which a difference had been seen (`largest-eigenval` at low, `large-scale-text-editing` at medium). Earlier scores
of all four were known when they were chosen.

**Rounds 4 and 5: chosen from earlier results.** Round 4 took `scheduler`, `largest-eigenval` and `chess-best-move`
at low effort because in earlier rounds peers without the note often failed there. Round 5 kept `largest-eigenval` and
`scheduler` after Round 4's peers partway through had differed little on `chess-best-move`. `scheduler` is the task the
procedure was developed on.

**Round 6: a screen committed in advance.** Round 6 asks whether Round 5's effect holds on configurations that took
no part in choosing it.

- *Pool*, by four rules written down before any new score: not on the exclusion list; the task's own resources at
  most 1 CPU and 2 GB with a time limit of at most 1,800 s; not run by Luna in this study, as far as the records we
  checked show; not marked as lacking a verified solution. Nine tasks remained. Their order came from shuffling the
  sorted names with a fixed seed.
- *Step 0*, without any model request: fetch the task and its image, grade an untouched container twice (any reward
  of 1 removes the task), dry-run the Checker's clone, and a few task-specific checks named in advance.
- *Screen*: groups run as in Round 5, except that the note is delivered to no one. A group passes five gates: clean,
  with both grades on all eight positions; a note that passed its check, with at least two peers that had started
  before the source ended and were still running when it was ready; the source right by the first grade; both grades equal on all eight positions; Checker cost at most $0.40
  and group time at most twice the time limit plus 600 s. A point is selected when two groups pass and the peers of
  the two groups include at least two that were wrong by the first grade. If the first valid group fails, no second
  runs. A group broken by infrastructure is replaced once per task.
- *Second pass*: a task not selected at low effort moves once, by a rule fixed in advance. It is out if a valid group
  failed gate 1 or gate 4, if it failed step 0, or if it has no valid group. Otherwise, by first grades only: to none if
  one valid group had at least 7 of 8 right or two had at least 14 of 16, to medium if none was right, out otherwise.
- *Stopping*: the screen stops when three points are selected over both passes, or when both passes end.
- *Scores*: after each screening group the program locks its public record, reads its two grades and writes its
  verdict with reasons; we looked only at the verdicts. Screening groups enter no formal judgment.
- *Formal round*: opens with two or three selected points, each then run like Round 5 with new groups (24 per point
  with two points, 20 with three), with eligible points, missing grades and broken groups handled per configuration by
  rules fixed in advance.

**Round 7: the screen with another Actor.** Round 7 asks Round 6's question with Muse Ember in place of Luna as Actor
and Writer; the Checker stays Haiku at high effort. It changes the Actor and the way configurations are chosen
together, and cannot separate the two.

- *Pool*: Round 6's rules without "not run by Luna": not on the exclusion list; the task's own resources at most 1 CPU
  and 2 GB with a time limit of at most 1,800 s; not marked as lacking a verified solution. We then removed the three
  tasks of the formal configurations of Rounds 4 and 5, where the effect had been measured, and `prove-plus-comm`,
  whose environment defect Round 6 had found. Thirty-nine tasks remained; Muse had run none of them as Actor in this
  study. Their order came from shuffling the sorted names with a fixed seed.
- *Before the lock*: two trial groups and one development group on two development tasks, used as development data
  only. They set the starting effort and the changes below.
- *Step 0*: an environment check of each task without model requests, as in Round 6.
- *Screen*: as in Round 6, with three differences. Effort starts at low, the lowest Muse accepted through the
  interface we used (`minimal` was refused), and a task moves once, to medium, only if no attempt of its valid groups
  was right. Gate 1 allows one position without a grade if its request ended unknown. Gate 5's limit on Checker cost
  is $0.55.
- *Faults*: a group broken by infrastructure is replaced once per task. A stop with evidence on the task's side and
  on the infrastructure's is not replaced. A stop with no evidence on the task's side and an error not seen before is
  handed to us, and our ruling is committed with a hash of the scene before the group's verdict is written.
- *Formal round*: as in Round 6, with the readings of Appendix C.8.

## 3.8 System-level reference: a locally ported RSIAgent

Two cells compare our groups with RSIAgent as ported to Terminal-Bench on this machine from its released code
(commit 4d7ef437): `llm-inference-batching-scheduler` at low effort and `sparql-university` at max effort. The first
is the task our procedure was developed on; we write "scheduler" for it and name cells as task × effort (scheduler ×
low, sparql × max). We call it "the port"; Appendix B compares it with the system as released. Both of its practice
phases run its own loops (Phase 1 on projects generated by its Curriculum role, Phase 2 on the target task). The
Actor is Luna at the cell's effort; the Curriculum and the Checker are Haiku at high effort. The port differs from the
released system in ways Appendix B lists one by one, among them: a 150-turn limit on every Actor conversation, a
3-hour ceiling on Phase 2, and a limit of 45 minutes and 150 turns on each of its memory-writing steps. We report how
each of its practice runs ended (its own stop, a ceiling, an interruption) and what it had spent by then.

A block of these cells has five parts: no practice at all, the port, and our in flight, `live` and wave groups. Each
part is followed by four exams on the same task carrying that part's memory (none for the first), with RSIAgent's
own evaluation function for every part (no stop tool). The port is also examined after its first phase. These cells
are a reference at the level of whole systems: our groups practise the target task directly and write a concrete
note, the port practises generated projects first. The comparison does not isolate timing, and we do not attribute
its gap to asynchrony.

## 3.9 Accounting

Every request, token and second is booked on one of two ledgers (Luna, Haiku). In Round 7 Muse took Luna's place, on
a ledger of its own.

- A request whose result is unknown is recorded as unknown, never as a success or a failure, and its cost is booked at
  its reservation. A group with an unknown request enters no whole-group comparison; we report whether the best and
  the worst reading of the unknown outcomes would change a verdict.
- Resending is allowed only in fixed cases:
  - a Luna request that ended without a result: up to three times, once after a cut at its deadline;
  - a Luna reply cut short by the provider: up to twice;
  - a Haiku request answered with 500, 502, 503 or 529: up to three times;
  - a Muse request answered with 500, 502, 503 or 529, in Round 7: up to three times.
- A resent request's failed attempt stays booked as failed, and its time counts in the practice.
- In token comparisons, a failed request counts at its input bound. The comparison is also computed with the
  provider's output cap added, and a token test passes only if it passes both ways.
- Every resend is counted and reported per cell, by kind.
- A repair made during a cell is listed with what it changes and the block or group from which it applies
  (Appendix A). A cell's scores are read only after the cell has ended and its public record is locked; a probe
  batch's after its records are locked; in the screens of Rounds 6 and 7, each group's after its own record is locked.
- Savings that come only from scheduling are not counted as gains of sharing.

## 3.10 The order of the rounds, and what was known when

Each round was designed after the scores of the round before it had been read. Inside a round, the rules, the
readings and the minimum numbers were committed before its first request; public records were locked and committed
before the scores they cover were read (per cell, per probe batch, and per group in the screens of Rounds 6 and 7),
and each score
was read once. The exceptions are these.

- Round 2's first probe batch admitted no task, and its rule then said not to open the formal round. We ran the task
  admitted on its screening numbers alone, with the rules of running and judging unchanged; its scores had been read
  before the second batch was designed.
- In Round 2's second batch the Writer's check was changed after the scores of its first five probes had been read;
  the new check was used only to probe one point again, which then became the second task (3.4, 3.7).
- In Round 4 the check with group sizes fixed was added after the public outcomes of the first point (submissions,
  give-ups, times) had been seen, though before any score was read; it could only make a positive sentence harder to
  write.
- In Round 6, during the first pass, an environment defect found on one task (Section 6) led to a written decision to
  skip its second pass; a judgment of the program that read an unknown position as a failed audit was corrected to
  match the design; and one stop with no single cause was settled by a ruling committed before that group's verdict
  (Appendix A.11).
- In Round 7, three faults in our own code (a Docker wrapper that read a program's output as a daemon fault, a decoder
  that stopped the whole group on a malformed tool argument, an image cleanup that deleted a pinned image) were
  repaired during the screen with the smallest change we could find. Each broken group was ruled an infrastructure
  fault before its verdict and replaced once. One stop with causes on both sides was ruled the task's own and not
  replaced. No rule of selection changed (Appendix A.12).

Across rounds this is a sequence of decisions, and the choices it contains are part of the result.

| Round | Ran | Designed after seeing | Points chosen from |
|---|---|---|---|
| development and system-level cells | Nov 9–18 | earlier work on `scheduler` | `scheduler` throughout; `sparql-university` at max after a screen of five tasks at that effort (Appendix A.4) |
| 1 | Nov 19–21 | the development task and the system-level cells | a screen committed in advance (3.7) |
| 2 | Nov 23–25 | Round 1 | probes committed in advance; the second task entered after a change to the Writer's check made after its scores were read |
| 3 | Nov 25–26 | Round 2 | two points not compared before and two with a difference seen; earlier scores of all four known |
| 4 | Nov 27 | Round 3 | earlier results on both arms: points where peers without the note often failed |
| 5 | Nov 27–28 | Round 4 | two of Round 4's three points, after seeing how each fared |
| 6 | Nov 29–Dec 1 | Round 5 | four rules and a seed, written down before any new score |
| 7 | Dec 2–4 | Round 6 | Round 6's rules for a new Actor: 39 tasks and a seed, written down before any new score |

Two things follow. First, every round ran new groups; no group of an earlier round was reused. Given a named
configuration, the randomization test of Rounds 4 and 5 keeps its error rate against the null hypothesis that the
split affects no peer there. Second, choosing configurations from earlier results does not keep an error rate for the
sequence as a whole, tends to overstate the size of an effect on the configurations chosen, and favours the task the
procedure was developed on. Rounds 4 and 5 are therefore tests of a mechanism on named configurations, not estimates
of how often or how strongly the effect occurs elsewhere. Round 6 was built to break this chain: a pool fixed by
written rules, an order fixed by a seed, gates judged by the program, and new groups for the formal round. Round 7
repeated it with another Actor.

---

出处（核对用）：

- 3.1–3.4、3.8、3.9：第 3 稿方法，出处见其文末。3.4 写手的两处修补：空笔记再问见 E 线运行包和 [E 线补充 1](../rsi_eline_result_v1_20261127/SUMMARY_ADDENDUM_1.zh-CN.md) 第 3 节（“写手修补后没有因写手而缺笔记的组”）；去掉反斜杠再比见 [writer_concrete_v3_20261124](../writer_concrete_v3_20261124/README.zh-CN.md) 和 [补充设计](../rsi_cline_design_v2b_20261124/ADDENDUM.zh-CN.md)（162 次写手回复里只有那一组的 3 次由拒变过；看了分以后改的、用户没有批准这一项）。
- 3.5：[E 线设计](../rsi_eline_design_v1_20261127/DESIGN.zh-CN.md)和[补充 1](../rsi_eline_design_v1_20261127/ADDENDUM_1.zh-CN.md)（加保守核对的时间和规则）；[F 线设计](../rsi_fline_design_v1_20261127/DESIGN.zh-CN.md)“怎么跑”“怎么判”“读完分后怎么写”。
- 3.6：Round 1、2 照第 3 稿 3.7、3.8；Round 2 加的两条判断见 [C 线第二批设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)；Round 3 见 [D 线设计](../rsi_dline_design_v1_20261125/DESIGN.zh-CN.md)和 [D 线总结](../rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md)“这一轮是什么”（计划 28 块：两个没比过的点各 8 块，两个看到过差别的点各 6 块）。
- 3.7 Round 6：[G 线设计](../rsi_gline_design_v1_20261129/DESIGN.zh-CN.md)“候选从哪来”“第 0 步”“第一阶段”“第二阶段”；挪档条件按 [G 线补充 1](../rsi_gline_result_v1_20261201/SUMMARY_ADDENDUM_1.zh-CN.md) 第 1 节的更正（有效组平均每组至少 7 次）。
- 3.10：AGENTS.md 各线的日期；“看过以前两边的成绩后选的”见 E 线补充 1 第 3 节、F 线补充 1 第 5 节。

第 4 稿改了什么（对第 3 稿）：

- 新加 3.5、3.10，3.6 改成三轮整组合写，3.7 加 Round 2 第二批、Round 3、Round 4–5 的选点和 Round 6 的筛查。
- 3.2 加“ready”的定义（笔记通过检查、放到调度器分发的地方的时刻）。
- 3.4 加写手的两处修补；原来“允许空回复”的一句改成历史写法。
- 表号顺延（表 2、表 3）；图 2 直接引第 3 稿的图。
- 3.1 的档位写成 none 到 max（Round 3 有 kv-store-grpc × none）。

核对后改的（12/02）：Neon、Astra 各做了一次只读核对，Claude 逐条对着原始文件核过再改；逐条的意见、核对结果和改在哪里见 [REVIEW_CHECK.zh-CN.md](REVIEW_CHECK.zh-CN.md)，两份原报告在 [review_20261202/](review_20261202/)。
这一节改的主要是：3.2 加“cut”和“没有来源”；3.3 写明同一套规则不保证同一秒写好笔记（B 线 14 对、C 线各 9 对的数）；3.5 写明 Round 4 锁定的两个统计量、两轮缺分的处理、“总共超过 6 个”；3.7 写清 C 线第一格的偏离和第二批改检查的时间、G 线门槛 2 和正式轮；3.9、3.10 按实际批次写锁和读分，逐条列例外。

H 线写进来（12/04，用户：“好，写进去吧”）：3.1 写明 Round 7 的执行者和写手是 Muse；3.7 加 Round 7（出处：[H 线设计第 4 稿](../rsi_hline_design_v1_20261202/DESIGN.zh-CN.md)“候选池”“第 0 步”“和 F、G 线的区别”“故障”，[试跑总结](../rsi_hline_trial_result_v1_20261202/SUMMARY.zh-CN.md)；`minimal` 被拒见 [Muse 平台说明](../muse_platform_v1_20261118/README.zh-CN.md)第 54 行）；3.9 加 Muse 的账本和重发例外（用户 11/24 的例外三）；3.10 加 Round 7 的例外和表里一行（出处：H 线补充 1 第 3 节、FIX_SCREEN_1–3、SCREEN_RULINGS.json）。

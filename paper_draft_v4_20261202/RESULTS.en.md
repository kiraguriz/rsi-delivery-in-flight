# 4–6 Results (draft 4)

> 2026-12-02，论文第 4–6 节第 4 稿，正文用英文，按[提纲第 4 稿](OUTLINE.zh-CN.md)写。第 4 节（在途同伴）是新的；第 5 节把第 3 稿的第 4、5 节和 Round 2 第二道题、Round 3 合在一起；第 6 节（新配置）是新的；第 3 稿第 6 节的事后描述压缩进 5.4。数都来自已提交的总结、补充和 ANALYSIS.json，出处列在文末；没有读新的分数，没有新的运行。标了“after the fact”的数是读分以后算的，不是锁定的分析。

Throughout, ratios below 1 mean the first-named arm used less. Intervals are 95% bootstrap intervals, except the
model's predictive intervals in 5.1, which run from its 5th to its 95th percentile. "Right" is the first native grade.
Points and tasks weigh equally in every pooled share, difference and ratio; counts such as 52/57 are plain sums.

## 4 Peers in flight

This section reports Rounds 5 and 4 in that order, the reverse of when they ran (3.10). Round 5 removed the stop tool
and waited for the Writer because of what Round 4 and Round 2 had shown; both of its points had been chosen from
earlier results, and `scheduler` is the development task. In this section "right" means the share of randomized peers
right by the first grade; whole-group successes per group appear in Section 5.

### 4.1 Without the stop tool (Round 5)

Round 5 ran 20 groups at each of two points, `largest-eigenval` and `scheduler` at low effort, without the stop tool.
All 40 groups ran cleanly and produced a note; all 320 started positions were graded. The note was ready 12 to 39 s
after the scheduler registered the source's end, so no group reached the 60 s wait. In 38 groups the Writer's first
reply passed; in the other two the first reply was empty or, at 2,118 characters, over the limit of 2,000, and the
second passed. Every randomized peer had started before the source ended and had worked 39 to 1,289 s when the note
was ready.

**Table 4. Round 5: peers running when the note was ready, randomized inside their group.**

| Point | Groups | Peers | Send: right | Hold: right | Difference | Send: time to end, mean (median) | Hold | Ratio |
|---|---|---|---|---|---|---|---|---|
| `largest-eigenval` × low | 20 | 57 | 23/25 (92%) | 23/32 (72%) | +0.20 (0.03 to 0.37) | 213 s (143) | 416 s (481) | 0.51 (0.37–0.71) |
| `scheduler` × low | 20 | 60 | 33/33 (100%) | 12/27 (44%) | +0.56 (0.36 to 0.75) | 256 s (147) | 1,059 s (1,288) | 0.24 (0.17–0.33) |
| Both, equal weight | 40 | 117 | 96.0% | 58.2% | **+0.38 (0.25 to 0.51)** | | | **0.35 (0.28–0.44)** |

Both locked tests passed under Holm: right with an exact one-sided p of 1.6×10⁻⁶, and time with no re-split of
200,000 as extreme as the observed one (p = 5×10⁻⁶). No peer lacked a grade, so the worst-case filling equals the main
analysis, and no group was broken. By the second grade the difference in right is +0.39 (0.23 to 0.54, p =
2.3×10⁻⁵); time is a public number and does not change. The reading fixed in advance is:

> On these two selected configurations, without the stop tool, peers in flight assigned to delivery were right more
> often. On these two selected configurations, without the stop tool, peers in flight assigned to delivery ended
> sooner. This round measures the peers that took part in the split, not whole groups; peers in a group share slots
> and machines, so what a peer gains from its own note cannot be separated from what it gains from others'; the two
> configurations were chosen after earlier results had been seen; on the totals of whole groups of eight, the tests
> fixed in advance in Rounds 1 and 3 detected no difference.

The points differ. On `scheduler` the difference in right stands alone (+0.56, single-point p = 5×10⁻⁶). On
`largest-eigenval` it points the same way but would not pass alone (+0.20, p = 0.088; by the second grade +0.22,
−0.02 to 0.46); its bootstrap interval excludes zero while the exact test does not, because the two refer to
different distributions (resampled groups against re-splits with each group's numbers fixed). Its time ratio is 0.51
(descriptive single-point p = 0.00004). Single-point p-values are reported and not judged. Of the 40 groups with peers on both sides, the send half had the higher share right in 19, the same share in
20 and a lower share in 1.

How the peers ended is a description after the fact, not a further test. Of 58 send peers, 54 submitted (53 right), 3
ran to the limit (2 right) and 1 was ended when the Checker filled its output limit three times (right). Of 59 hold
peers, 26 submitted (23 right) and 33 ran to the limit (12 right). On `scheduler` every send peer submitted and was
right; 16 of 27 hold peers ran to the limit, and 1 of them was right. On `largest-eigenval` 17 of 32 hold peers ran to
the limit, and 11 of these were right by the native grade although the Checker never accepted them. Six send peers
ended before their next request and so never read the note; all six were right, and they count on the send side as
assigned. Counting on both sides only the peers that made a request after the note, 50 of 52 send peers and 33 of 57
hold peers were right; this selects peers that lasted until their next request and is only a description. The 2
peers that had worked less than 60 s when the note was ready were right on the hold side (1 of 1) and wrong on the
send side (0 of 1); the others were 56 of 57 against 34 of 58. A send peer used 1.20 M tokens over its whole attempt
on average and a hold peer 2.18 M (0.55, by either token method); these are tokens of peers, not of groups. The wait
for the Writer held back one refill in 38 of the 40 groups.

### 4.2 With the stop tool (Round 4)

Round 4 ran 14 groups at each of three points at low effort, with the stop tool and with the source's slot refilled at
once. All 42 planned groups started. 41 ran cleanly and 39 of these produced a note; in the other two every attempt
gave up, so there was no source. The fifth group of `chess-best-move` was cut by a fault (4.5).

**Table 5. Round 4: peers running when the note was ready, randomized inside their group.**

| Point | Peers | Send: right | Hold: right | Difference | Time to end, send / hold |
|---|---|---|---|---|---|
| `scheduler` × low | 51 | 26/26 (100%) | 12/25 (48%) | +0.52 (0.32 to 0.72) | 0.29 (0.19–0.45) |
| `largest-eigenval` × low | 34 | 16/18 (89%) | 5/16 (31%) | +0.58 (0.36 to 0.79) | 1.67 (0.90–3.00) |
| `chess-best-move` × low | 48 | 22/25 (88%) | 15/23 (65%) | +0.23 (−0.02 to 0.48) | 0.73 (0.47–1.12) |
| Three points, equal weight | 133 | 92.3% | 48.2% | **+0.44 (0.32 to 0.57)** | 0.71 (0.53–0.94) |
| Peers partway through (after the fact) | 102 | 52/57 | 27/45 | +0.34 | |

Step 1 passed: the locked test gave p ≈ 9×10⁻⁹ and the check with group sizes fixed gave p = 5×10⁻⁶. By the second
grade the difference is +0.40 (0.27 to 0.54). Step 2 did not pass: the locked test of time gave p = 0.109. The check
alone gave p = 0.023, but the rule asks both to pass. The reading fixed in advance is that peers assigned to delivery
were right more often and that ending sooner was not detected. Two things lie behind the time result. The points
disagree: on `largest-eigenval` 12 of the 16 hold peers gave up, most of them early, and 2 of those 12 were right, so
the hold side's remaining time there was short. And the locked
statistic compared the sums of remaining seconds on the two sides, while in 7 of the 9 groups with an odd number of
peers the extra peer fell on the send side (69 against 64), which makes the send sum larger. The interval 0.53–0.94 in
Table 5 is a bootstrap of the ratio of means, the quantity of the check, not of the locked test.

The last row was computed after an end-of-round review pointed out that 31 of the 133 peers had started 5 to 24 s
before the note was ready: 30 had been refilled into the source's slot while the Writer was still writing, and one
had started 9.3 s before the source ended. Those 31 were right in 12 of 12 send cases and 5 of 19 hold cases. Among peers that had worked at least 37.6 s, the difference was +0.41 on
`scheduler`, +0.52 on `largest-eigenval` and +0.08 on `chess-best-move`, +0.34 with equal weight (re-split p ≈
0.00006, a description). The difference on `chess-best-move` came almost entirely from the newly refilled peers.
Round 5's wait for the Writer was added to remove this case: of its 117 peers, 2 had worked less than 60 s.

Again as a description: of 69 send peers, 54 submitted (53 right), 4 gave up (3 right), 10 ran to the limit (8 right)
and 1 was cut (0 right). Of 64 hold peers, 30 submitted (29 right), 25 gave up (2 right), 8 ran to the limit (none
right) and 1 was cut (right). The two sides differ in how many gave up (4 against 25) and in whether those that ran to
the limit were right (8 of 10 against 0 of 8). Nine send peers ended before their next request. Counting on both
sides only the peers that made a request after the note, 57 of 60 send peers and 25 of 57 hold peers were right. Over
the whole attempt a send peer used 0.99 M tokens and a hold peer 1.10 M (0.90); on two of the three points the send
side used more.

![Figure 3](figures/fig_peers.svg)

**Figure 3. Peers running when the note was ready, send half against hold half.** Left: difference in the share
right by the first grade, send minus hold. Right: time from the note to the end of the attempt, send over hold (log
scale). Bars are 95% intervals from resampling groups within each point, as stored in each round's analysis. Filled
marks are the pooled rows judged by the rules fixed in advance (in Round 4 the time row did not pass); open marks
describe single points.

### 4.3 What the time endpoint measures

The time endpoint is the wall-clock time from the note to the end of the peer's attempt, under a procedure in which
an attempt ends when the Checker accepts it or at the time limit. It is not the time to a correct solution: no answer
is graded in the middle of an attempt, so we do not know when a peer first had a correct one.

Its size depends on the time limit. In Round 5, of the hold peers' remaining time, 82% on `scheduler` (23,351 of
28,587 s) and 59% on `largest-eigenval` (7,836 of 13,312 s) came from attempts that ran to the limit. On
`largest-eigenval`, the 11 hold peers that ran to the limit and were right account for 39% of that point's hold time
(5,124 s): there, part of the difference is how early the Checker accepted. With another limit the ratio would be
another number. The limit is also enforced only at the end of a model request. Of the 16 hold peers on `scheduler`
that ran to the limit, 13 exceeded it by 1 to 108 s and 3 ran 1,947 to 2,146 s in all; the excess, about 1,080 s, is
about 4% of that side's remaining time.

The direction does not come from the limit alone. These numbers were computed after the fact and are not criteria.
Among peers that submitted, the mean remaining time was 147 against 365 s on `largest-eigenval` and 256 against 476 s
on `scheduler`; whether a peer submits depends on its assignment, so the two sides are not comparable. Within the
first 120 s after the note, before any peer reached its limit, 7 of 25 send peers against 1 of 32 hold peers had
submitted and been right on `largest-eigenval`, and 13 of 33 against 2 of 27 on `scheduler`; the window was chosen
after scores were read.

### 4.4 What the comparison does not separate

**Interference.** Peers of one group share slots, the machine and the provider. In Round 5, 57 of 59 hold peers met,
before their own end, a peer that had started after the note (30 of 32 and 27 of 27); in Round 4, 47 of 64. The
stricter sequence, in which a send peer ended, a new attempt took its slot and then the hold peer ended, occurred for
25 of 32 and 23 of 27 hold peers in Round 5 and for 41 of 64 in Round 4. The
randomization test rejects the claim that the split affects no one. It cannot tell what a peer gains from its own note
from what it gains from changes in slots and load caused by others' notes. Multiplying the difference by the number of
peers per group gives 0.6 more successes per group on `largest-eigenval` and 1.7 on `scheduler` (Round 5), and 1.9,
1.4 and 0.8 at Round 4's points. These are planning scenarios that assume peers do not affect each other and that the
effect is the same when all peers or half of them receive the note. They are not measured (5.4).

**Early against more information.** A hold peer never receives this note during its attempt. The contrast is delivery
in this attempt against none. It does not compare early delivery with late delivery, and it cannot separate the
timing of the note from the information it carries.

**The stop tool.** On `scheduler` without the stop tool the difference is still large (+0.56), so there it does not
need the stop tool. How much of Round 4's difference the stop tool accounts for cannot be measured from the two rounds:
between them the stop tool, the refill rule, the peers who enter the split and the test all changed, and Round 5's
points were chosen from Round 4's results. On `largest-eigenval` the difference went from +0.52 among Round 4's peers
partway through (15 of 17 against 4 of 11, counting the peer that started 9.3 s before the source ended among the 31;
4 of 12 if it is counted as partway through) to +0.20; these are two point estimates from two rounds.

**Sources.** In Round 4, 38 of the 39 sources were right by the first grade, and the other is right by the second.
In Round 5 the first grade called 4 sources wrong, all on `largest-eigenval`; their peers count as assigned (send 4 of
5 right, hold 4 of 6). Three of the four flip to right by the second grade, and three other sources flip the other
way, so these groups say nothing about notes from wrong sources. Counting a source as right when either grade calls it
right, 78 of the 79 sources were right (74 of 79 by the first grade alone). The effect was measured where the chain
from source to note was almost never broken.

### 4.5 Faults and repairs in Rounds 4 and 5

- Round 4, `chess-best-move`: its first leg stopped at the fifth group when the Actor's provider attached an image
  tool the model called once and our decoder did not know. A repair that ends only that attempt was added, and was
  not used again. The fifth group is reported as it stands and not replaced. Of 336 planned positions, 333 started
  and 332 have a grade.
- Round 5, `largest-eigenval`: its first leg stopped at the grading self-check before any request (an untouched
  container was graded right once). The second leg ran by the rule fixed for this case.
- Resends: 2 Luna requests without a result in Round 4 and 3 Luna replies cut short in Round 5, each resent once;
  no unknown request in either round, no Haiku resend. In Round 5 the local proxy also refused 3 requests before
  sending them (`scheduler`, group 7; no cost), each continued after 44 to 51 s. The Checker's reply was cut at its output limit 15 times in
  Round 4 and 5 times in Round 5. Three times in a row ended the attempt, graded as it stood: twice in Round 4 and once
  in Round 5.
- Grading: `largest-eigenval` disagreed between the two grades on 11 of 112 positions in Round 4 and 33 of 160 in
  Round 5; the other points agreed fully. Among randomized peers the two grades disagreed for 4 in Round 4 and 13 in
  Round 5.

## 5 Whole groups

### 5.1 Delivery under one schedule (Round 1)

Round 1 ran three screened tasks for eight blocks each: `largest-eigenval` at medium effort, `sparql-university` at
high and `tune-mjcf` at medium. All 24 blocks were whole: 672 attempts (576 in the three parallel groups, 96
sequential), every one graded, no unknown request.

**Table 6. Round 1: in flight against new only, 24 pairs.**

| Endpoint | Effect | 95% interval | One-sided p | Holm |
|---|---|---|---|---|
| Time | 1.01 | 0.92–1.12 | 0.61 | 1.00 |
| Successes per group | +0.63 | −0.13 to 1.38 | 0.079 | 0.24 |
| Tokens | 1.01 | 0.91–1.13 | 0.60 | 1.00 |

By the reading fixed with the rule, no advantage of delivery in flight was detected in time or in successes. The
interval for time excludes a saving of more than 8%.

| Task | Time ratio | Blocks in flight was faster | More right per group | Peers running when the note was ready | of them received it |
|---|---|---|---|---|---|
| `largest-eigenval` | 0.96 | 4 of 8 | +1.0 | 26 | 22 |
| `sparql-university` | 0.98 | 4 of 8 (two within 3 s) | +0.63 | 30 | 17 |
| `tune-mjcf` | 1.10 | 4 of 8 | +0.25 | 6 | 3 |

- **Second grade.** `largest-eigenval` disagreed on 51 of its 224 attempts in this round, and by the second grade its
  difference reverses (48 against 50 right). Over the three tasks the second grade gives +0.29 per group.
- **Tasks not used before.** Two of the three tasks had been used in earlier experiments. Without them one task
  remains (`largest-eigenval`: time 0.96, 0.78–1.22; +1.0 success, −0.25 to 2.13), below the minimum for a judgment.
- **Up to the note.** The two groups follow the same rules until the note is ready. Up to that moment, in flight
  over new only took 1.04 of the time and 1.07 of the tokens over 14 pairs (`tune-mjcf` had too few).
- **Locked predictions.** A simple model of a group (Appendix D) predicted a time ratio of 0.70 (0.60–0.81) if a note
  were as useful as on the development task, and 0.91 (0.80–1.05) with +0.63 successes (0.04–1.21) if it were half
  as useful. The first is refuted by the observed 1.01. The second is not.

**The schedule.** In the same blocks, the asynchronous procedure with delivery in flight took 0.78 of the time of
wave-synchronous practice (0.69–0.87; one-sided p = 0.0007, a contrast named in the plan and outside the primary
family), with −0.17 successes per group (−0.88 to 0.54) and 1.04 times the tokens (0.89–1.23). Since delivery alone
changed the time by 1.01 (0.92–1.12), the saving came with the change of schedule: refilling a slot at once and
writing the note as soon as a source exists. A small effect of delivery on time is not excluded. Computed after the
fact, new only against wave took 0.76 of the time (0.69–0.84) with 0.79 fewer
successes per group (−1.46 to −0.13): refilling at once starts attempts before any note exists, and under waves the
second wave starts with the first wave's note. On `tune-mjcf` wave had 35 right of 64 against 23 (new only) and 25
(in flight).

**Table 7. Round 1: asynchronous groups against wave (24 pairs).**

| Contrast | Time | Successes per group | Tokens |
|---|---|---|---|
| in flight / wave | 0.78 (0.69–0.87) | −0.17 (−0.88 to 0.54) | 1.04 (0.89–1.23) |
| new only / wave (after the fact) | 0.76 (0.69–0.84) | −0.79 (−1.46 to −0.13) | 1.03 (0.89–1.18) |

On the 12 blocks that also ran one attempt at a time, the two asynchronous groups took 0.40 and 0.41 of the
sequential time and 1.29 and 1.24 times its tokens, with 63 and 64 right against 64, of 96.

### 5.2 With and without the stop tool (Round 2)

Round 2's formal round had two tasks: `largest-eigenval` at low effort (five whole blocks of six) and
`large-scale-text-editing` at medium (six of six), 11 pairs. The second task entered after a change to the Writer's
check made after its probe scores had been read (3.7), and `largest-eigenval`'s scores had been read before the second
batch was designed.

**Table 8. Round 2: the four groups on two tasks.**

| Task | A: can stop, new only | B: can stop, in flight | C: cannot stop, new only | D: cannot stop, in flight |
|---|---|---|---|---|
| `largest-eigenval` × low, right of 40 | 15 | 27 | 29 | 34 |
| `large-scale-text-editing` × medium, right of 48 | 32 | 42 | 28 | 40 |

| Contrast, 11 pairs | Time | Successes per group | Tokens |
|---|---|---|---|
| D / C (primary) | 0.83 (0.69–1.07), p = 0.175 | +1.5 (0.48 to 2.55), p = 0.03, Holm 0.09 | 0.75 (0.60–1.00), p = 0.14 |
| B / A (read against the band) | 0.99 (0.82–1.21) | +2.03 (1.03 to 2.95) | 0.86 (0.63–1.20) |
| Interaction | log ratio 0.18 (−0.18 to 0.51), p = 0.22 | −0.53 (−1.73 to 0.83), p = 0.76 | |

In the last row a positive value means a larger benefit of delivery without the stop tool than with it: log(C/D) −
log(A/B) for time, (D − C) − (B − A) for successes.

None of the three primary tests passed, and the interaction was not detected. With the stop tool, delivery in flight
gave 2.03 more successes per group, and the interval lies wholly outside the band of at most one success fixed as no
difference. The program's reading: a difference was found also when attempts can give up, and the conditional claim
does not hold. By the second grade the B against A interval is 0.85 to 3.25, which reaches into the band and reads as
too imprecise. The two readings differ; neither supports the conjecture. The reading on new tasks only lacks pairs
(one new task); on it, B against A was +1.67 (0.83 to 2.5), p = 0.05.

Also reported, not judged. The stop tool itself, under the same delivery rule: A over C took 0.76 of the time
(0.61–0.95) with 1.07 fewer successes per group (−2.0 to −0.22), and B over D 0.91 (0.75–1.08) with 0.53 fewer (−1.42
to 0.4). Up to the note, B over A took 0.72 of the time (0.57–0.93) and D over C 1.18 (0.74–1.96), 9 pairs each: the
same rules did not bring the note at the same second, and this shifts the time contrasts. On
`large-scale-text-editing` the Checker's acceptances and the grades often disagreed, so its times mostly reflect when
the Checker accepted. The two grades disagreed on 24 of 367 positions graded twice, 23 of them on `largest-eigenval`.

On `largest-eigenval`, as a description, attempts in group A gave up after a median of 224 s. In blocks 2 to 6 the
earliest note of group A was ready at 397 s and no attempt of group A held the note; in the broken block 1, outside
the pairs, the note was ready at 336 s and two attempts started with it. The conjecture had been that a stuck peer
leaves and its replacement starts with the note. Here peers left before any note existed.

### 5.3 Successes with the stop tool (Round 3)

**Table 9. Round 3: in flight (B) against new only (A), with the stop tool.**

| Point | Compared before | Pairs | A right | B right | More right per group | Time B / A | Tokens B / A |
|---|---|---|---|---|---|---|---|
| `kv-store-grpc` × none | no | 8 | 50/64 | 50/64 | 0.0 (−1.88 to 2.13) | 1.10 | 1.31 |
| `chess-best-move` × low | no | 7 | 30/56 | 34/56 | +0.57 (−1.29 to 2.14) | 0.90 | 0.98 |
| `largest-eigenval` × low | yes | 6 | 19/48 | 29/48 | +1.67 (−0.5 to 3.67) | 1.33 | 1.15 |
| `large-scale-text-editing` × medium | yes | 5 | 24/40 | 23/40 | −0.2 (−2.8 to 2.4) | 0.99 | 1.08 |
| Four points, equal weight | | 26 | 123/208 | 136/208 | **+0.51 (−0.60 to 1.57), p = 0.24** | 1.07 (0.97–1.17) | 1.12 (1.00–1.26) |

Step 1 did not pass, so step 2 was not judged. The reading fixed in advance: the gain of about two successes per
group seen before was not reproduced by a test fixed in advance. By the second grade the reading is the same (+0.47,
p = 0.27). The two points not compared before gave +0.29 (−1.04 to 1.58, 15 pairs, not judged), the two compared
before +0.73 (−1.02 to 2.42, 11 pairs). Filling the one unknown position both ways gives +0.52 and +0.56 and leaves
the reading unchanged. The upper end of the interval, 1.57, lies below the two successes seen earlier on two tasks; a gain of half
a success is neither detected nor excluded. Time and tokens were reported, not judged: no saving of time, and the
point estimate for tokens slightly higher.

### 5.4 From peers to groups

Rounds 4 and 5 found a large difference among peers; Rounds 1 and 3 detected none among groups. Nothing in this
section is a test.

- **Different configurations and procedures.** Rounds 4 and 5 ran on configurations chosen because peers without the
  note had often failed there, and Round 5 also removed the stop tool and waited for the Writer. Rounds 1 and 3 pooled
  tasks on which no difference appeared: in Round 3, `largest-eigenval` gave +1.67 successes per group, while
  `kv-store-grpc` and `large-scale-text-editing` gave 0.0 and −0.2. No peers were randomized on those tasks. Part of
  the gap between the rounds is this choice of configurations, not only dilution.
- **Few attempts are touched.** Delivery in flight can change only the peers running when the note is ready: on
  average 2.85 and 3 per group in Round 5, and 3.7 on `chess-best-move` in Round 4 (3.4 counting its broken group).
  The delivery rule treats attempts that ended before the note, and those that start after it, alike under both
  procedures, though their timing and load can shift. In Round 3 the paired differences in successes had
  a standard deviation of about 2.9 per group; at 26 pairs the test could detect roughly 1.4 successes per group, and
  half a success would need some 200 pairs.
- **The planning scenarios of 4.4.** Scaled by the peers per group, Round 5's differences give 0.6 and 1.7 successes
  per group, and Round 4's 1.9, 1.4 and 0.8, under assumptions we did not test. On `scheduler` and `largest-eigenval`
  these are of the size that Round 3 could detect, and whole-group rounds did show point estimates of that size there
  (+2.0 on `scheduler` in Round 1, +2.4 and +1.67 on `largest-eigenval` in Rounds 2 and 3).
- **The chain from source to note breaks in whole groups.** In Round 3, 16 of the 54 groups that ran to their end
  (one of them with an unknown position) had no note or a note from a wrong source by the first grade. After scores were read, groups whose note came from a right source had 70%
  right (38 groups), those with a wrong source 39% (7 groups) and those without a note 43% (9 groups). This is an
  association: the source is one of the group's own attempts. By the same first-grade count, 7 of 81 clean groups in
  Rounds 4 and 5 had no note or a wrong source (3 of 41 and 4 of 40).
- **Time on whole groups.** A group's time runs to its last attempt, which may be one that delivery in flight never
  touches. Round 5's peers had no stop tool; Rounds 1 and 3 had it, so a stuck peer without the note could give up
  instead of running to the limit. Whole-group time ratios were 1.01 (Round 1) and 1.07 (Round 3).
- **Peers can succeed without the note.** In Round 1, on `sparql-university` every peer running when the note was
  ready submitted, in both groups (median time to the end 117 s in flight, 118 s new only), and on `tune-mjcf` there were few
  peers to deliver to, because few groups had a source.

### 5.5 The development task and earlier cells

On the development task (scheduler × low), run in Round 1 under the same rule and reported apart, in flight against
new only took 0.59 of the time (0.42–0.80), gave 2.0 more successes per group (0.14 to 3.57) and 0.66 of the tokens
over 7 pairs. It enters no judgment. Before Round 1, four cells compared the whole asynchronous procedure with one that
shares after each wave. They move schedule and delivery together and are reported as such.

**Table 10. Earlier cells: in flight against wave.**

| Cell | Pairs | Time ratio | Right | Locked test |
|---|---|---|---|---|
| scheduler × medium | 20 | about one half (shorter in 17 of 20) | 149 against 107 | passed |
| scheduler × low, first cell | 6 | 0.33 | 44/48 against 18/48 | passed |
| scheduler × low | 7 | 0.61 | 43/56 against 29/56 | time passed; successes did not (p = 0.0625) |
| sparql × max | 6 | 0.78 | 47 against 47 | did not pass (p = 0.078) |

The `live` variant, which also passes on peers' rejections and reasons for stopping before a note exists, showed no
consistent use against delivery of the note alone: 0.93 and 0.84 of its time in two cells at low effort (5 and 7
pairs), about 1.4 times in two blocks at xhigh, and 1.23 times at max (6 pairs, slower in 5).

## 6 New configurations: not tested

Round 6 was to test Round 5's effect on configurations chosen by rules written down in advance. Nine tasks not run by
Luna in this study passed step 0. The screen tried 14 points in two passes and selected none; two were needed, so the formal
round did not open. The program's sentence: by the rules written down in advance, of nine tasks never run by Luna,
none failed step 0, two passes screened 14 points, and 0 configurations were selected, too few to open the formal
round.

**Table 11. Round 6: where each point went.** Each group: right of graded, peers when the note was ready, wrong among
them, gates failed (numbered as in 3.7: 1 clean, 2 note with peers, 3 source right, 4 grades equal, 5 cost and
time).

| Task | Low effort | Second pass | Outcome |
|---|---|---|---|
| `custom-memory-heap-crash` | 8/8, 3, 0, none failed; 8/8, 3, 0, cost | none: 6/7 (1 unknown), 3, 0 known wrong (1 unknown), gates 1 and 4 (gate 4 only for the missing grade) | out |
| `mteb-retrieve` | broken (ledger lock), 1 right of 7; replacement broken (disk full), 1 of 6 | | out |
| `extract-moves-from-video` | 0/8, no note (gates 2, 3) | medium: 0/8, no note, cost (gates 2, 3, 5) | out |
| `prove-plus-comm` | 0/8, 2, 2, source wrong | not run: environment defect | out |
| `caffe-cifar-10` | 0/8, no note, cost (gates 2, 3, 5) | medium: 0/8, no note, cost (gates 2, 3, 5) | out |
| `cobol-modernization` | 8/8, 3, 0, cost | none: 8/8, 3, 0; 8/8, 3, 0, none failed | not selected: no wrong peers |
| `hf-model-inference` | 8/8, 3, 0; 8/8, 3, 0, none failed | none: interrupted, 5 graded, all right; replacement stopped by the memory guard, 1 graded, right | out |
| `mailman` | 7/8, 2, 0, grades disagreed, cost $1.40 | not moved (gate 4 failed) | out |
| `adaptive-rejection-sampler` | 1/8, 3, 3, none failed; 1/8, no source (gates 2, 3) | | out |

The screen ran 20 groups and 160 positions, of which 146 have a grade, in 14.6 hours. The Luna ledger (Actor and
Writer) booked $6.38, of which $3.06 for 10 requests at their reservations, and 169 M tokens (170 M with failed
requests at their largest possible size); the Haiku ledger booked $4.65 and 77 M tokens.

- **Where the points fell.** Most usable points were solved by every attempt (`custom-memory-heap-crash` and
  `hf-model-inference` at low, `cobol-modernization` at low and at none) or by none (`extract-moves-from-video` and
  `caffe-cifar-10` at low and medium). Only one
  group passed all five gates with wrong peers: the first group of `adaptive-rejection-sampler`, whose three peers
  were all wrong; its second group had no accepted attempt and so no source.
- **Not only difficulty.** The zero also contains environment and infrastructure losses (the workdir of
  `prove-plus-comm`, two infrastructure faults on `mteb-retrieve`, an interrupted leg and a hard stop on
  `hf-model-inference` at none), the strictness of the gates (two groups must pass; a task moves only if all its
  attempts were wrong or nearly all right; one unknown position fails gate 1), and Checker cost and grading stability.
- **Not a rate.** The nine tasks are what four rules left, in a random order, and one task can appear at two efforts.
  The zero does not estimate how often such configurations occur. Round 2's two probe batches found the same
  difficulty: by their rules none of 21 probed points passed, and one passed only after the Writer's check was changed.
- **What it leaves open.** Round 6 did not test the effect on new configurations, and it says nothing against it.

**The workdir of `prove-plus-comm`.** During the first pass, after its low-effort group and while the sixth task was
being screened, we found that our harness fixes the working directory at `/app`, while this task's files and its
grader expect `/workspace`; an attempt that solved the task still scored 0. We decided in writing not to run its
second pass: by its frozen 0 of 8 it would have moved to medium. After the screen, a control without any model request
regraded the eight kept snapshots of its low-effort group in fresh containers,
changing only the working directory: all eight scored 0 at `/app` and 1 at `/workspace`, and the untouched image
scored 0 at `/workspace`. We report the corrected scores beside the original ones and keep the frozen outcome. Had the
task been corrected, it would have moved to none and been screened there; even if selected, one configuration would
not have opened the formal round. Each snapshot was graded once in each directory.

### Round 7: Muse Ember as Actor and Writer

Round 7 asked the same question with Muse Ember in place of Luna as Actor and Writer, on configurations chosen by
Round 6's rules adapted to the new Actor (3.7). The Checker stayed Haiku at high effort. All 39 tasks passed step 0.
The screen tried 43 points in two passes and selected one, `regex-log` at low effort; two were needed, so the formal
round did not open. The program's sentence: by the rules written down in advance, of 39 tasks Muse had not run as
Actor, none failed the environment check, two passes screened 43 points, and only 1 configuration was selected, too
few to open the formal round; the question of this round was not tested.

The screen ran 62 groups (57 clean, 3 broken by infrastructure and replaced, 2 broken by the task itself) and 486
positions, of which 466 have a first grade, in 29.5 hours of leg time. The Muse ledger (Actor and Writer) booked
$15.05 and 500 M tokens, the Haiku ledger $15.88 and 191 M tokens; both include requests with unknown outcomes at
their reservations (Appendix A.12). Table 12 sums up where the points went; each group is in Appendix F.4.

**Table 12. Round 7: where the points went.** Groups broken by infrastructure were replaced once per task.

| Outcome | Tasks | Groups |
|---|---|---|
| selected (`regex-log` at low: 7/8 in each group, 3 peers in each, 1 of them wrong) | 1 | 2 |
| both groups passed all five gates; fewer than two wrong peers | 12 | 24 (66 peers, all right), plus 1 replaced |
| a valid group at low effort failed a gate | 20 | 23, plus 1 replaced |
| none right at low effort or at medium | 4 | 8, plus 1 replaced |
| the task's own broken group | 2 | 2 |

- **Where the points fell.** At low effort Muse solved most tasks outright. Of the 53 clean groups at low effort, 27
  had all eight attempts right; taking each task's first clean group, 18 of 37 had all eight right and 24 at least
  seven. A second group ran only after a first group passed, so these counts do not estimate the difficulty of the
  pool. In the 29 groups that passed all five gates, 4 of 80 peers were wrong without the note.
- **Not only difficulty.** Of the 11 clean groups with a wrong peer, 4 passed all five gates (both groups of
  `regex-log`, and one group each of `nginx-request-logging` and `adaptive-rejection-sampler`, whose other groups
  failed a gate). The other 7 failed another gate: the source was wrong in five groups on four tasks (on three of
  them other attempts were right), grades disagreed, or the Checker cost too much. Among the 57 clean groups, gates 1
  to 5 failed in 2, 17, 13, 6 and 7 groups.
- **A flaw in the gates.** A Checker request whose outcome is unknown is booked at its reservation of $1.08, above
  gate 5's limit of $0.55. Gate 1's allowance for one position without a grade therefore helped only when the
  unknown request was the Actor's. The two reviews before the lock did not catch this. It changed no outcome: the
  groups it touched had too few wrong peers or failed gate 1 anyway.
- **What it leaves open.** Round 7 did not test the effect with Muse, and it says nothing against it. The change of
  Actor and the choice by rule came together and cannot be separated. One selection from 43 points describes this
  pool and these gates; it is not a rate.

---

出处（核对用）：

- 4.1、表 4、“How the peers ended”：[F 线总结](../rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md)“结论”“每个点”“收尾用的时间”“这些同伴是怎么结束的”；锁定的读法是程序给的那段话的英译。检查员写满上限的那 1 人照 [F 线补充 1](../rsi_fline_result_v1_20261128/SUMMARY_ADDENDUM_1.zh-CN.md) 第 1 节（连续 3 笔、就地结束）。
- 4.2、表 5：[E 线总结](../rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md)“结论”“每个点”“收尾用的时间”“这些同伴是怎么结束的”；最后一行和 31 个刚补位的同伴见 [E 线补充 1](../rsi_eline_result_v1_20261127/SUMMARY_ADDENDUM_1.zh-CN.md) 第 1 节（37.6 秒、p ≈ 0.00006）；结局差在放弃人数和做到时限时对不对见补充 1 第 2 节。102 = 57 + 45。Round 5 里落板时做了不到 60 秒的 2 人见 F 线补充 1 第 4 节。组数：总结表“组（有笔记／干净）”是 13／14、13／14、13／13，chess-best-move 另有坏掉的第 5 组；没有笔记的两组 8 次都放弃、没有来源（总结“故障和要照报的事”）。
- 图 3：[figures/fig_peers.py](figures/fig_peers.py)，只读两份 ANALYSIS.json 的 `first_grade`（F 线 `correctness.main`、`time`；E 线 `first`、`second`），不读评分文件；脚本打印的数和表 4、表 5 逐项一致。
- 4.3：F 线补充 1 第 3 节（82%、59%、39%、5,124 秒；交卷者的平均剩余；120 秒窗口）和第 1 节（时限在一轮请求结束时才生效，约 4%）。
- 4.4：F 线补充 1 第 4 节（57/59；30/32、27/27）、第 2 节（撤回跨轮次归因后的写法）、第 5 节（来源）；E 线补充 1 第 3 节（47/64；38/39；整组折算 1.9、1.4、0.8）；F 线总结“整组的数”（0.6、1.7）。
- 4.5：E 线总结“故障和要照报的事”（图片工具；第 5 组开始 5 次、4 次有分、3 次没开始；Luna 2 笔没有结果、各重发 1 次；检查员写满上限 15 笔、2 处连续三次）；AGENTS.md E 线条目（336 个计划位置开始 333 个、1 个没有评分）；F 线总结“故障和要照报的事”和补充 1 第 1 节（切断 5 笔、1 处连续三次）。
- 5.1、表 6、表 7：第 3 稿结果第 4、5.1 节（出处见其文末）。
- 5.2、表 8：[C 线两道题合判](../rsi_cline_lste_result_v1_20261125/SUMMARY.zh-CN.md)“结论”和每块表；largest-eigenval 那一格见第 3 稿结果 5.3 和 6.1。
- 5.3、表 9：[D 线总结](../rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md)“结论”“每个点”；“26 对时只测得出约 1.4 次”同一总结第 100 行。
- 5.4：D 线总结（54 个跑完的组、来源对错和没有笔记三类的做对率、16 组）；来源：首次评分 E 线 38/39、F 线 36/40，合 74/79；任一次评分算对 E 线 39/39（`b01-sp-a5` 第二次翻成对，E 线分析文件）、F 线 39/40（另 3 个第二次翻成对，第 14 组两次都错，F 线补充 1 第 5 节），合 78/79。这份出处原来写的 77/79 少算了 E 线那一个，Astra 核对时指出。sparql、tune-mjcf 见第 3 稿结果 6.2。
- 5.5：第 3 稿结果 5.2、表 4、5.4。
- 第 6 节 Round 7、表 12：[H 线总结](../rsi_hline_result_v1_20261204/SUMMARY.zh-CN.md)和[补充 1](../rsi_hline_result_v1_20261204/SUMMARY_ADDENDUM_1.zh-CN.md)（第 1 节的更正：分母按有分的位置、low 的 53 个干净组、每题第一个干净组 18/37 和 24/37、在途有人做错的 11 组；第 2 节：干净组的门槛数、token；第 3 节：门槛 1 和 5 的冲突）；程序那一句是 `analyze --no-formal` 输出的英译；表 12 的组数由 `SELECTION.json` 数出（12 道题 24 组、20 道题 23 组、4 道题 8 组，各另有 1 个顶替）。
- 第 6 节、表 11：[G 线总结](../rsi_gline_result_v1_20261201/SUMMARY.zh-CN.md)和[补充 1](../rsi_gline_result_v1_20261201/SUMMARY_ADDENDUM_1.zh-CN.md)；逐组的格式照 [Astra 的轮末审查报告](../gline_endreview_check_v1_20261201/ASTRA_REPORT.md)的逐点表，次序照补充 1 更正后的锁定次序；ppc 对照见 [ppc_workdir_control_v1_20261201](../ppc_workdir_control_v1_20261201/README.zh-CN.md)。“21 个探查点”= C 线第一批 12 + 第二批 9。

第 4 稿改了什么（对第 3 稿）：

- 新加第 4 节（Round 4、5）和第 6 节（Round 6）。
- 第 3 稿第 4、5 节合成第 5 节：排法降到 5.1 的后半；Round 2 改成两道题的合判（第 3 稿只有 largest-eigenval 一格）；加 Round 3。
- 第 3 稿第 6 节（拿到笔记的尝试占多少、笔记写好时同伴的去向、停止工具、猜想和模型）删去大部分，留下的进了 5.2、5.4；这些读分后的描述现在由 Round 4、5 的随机比较取代。第 3 稿的图 3、图 4 不再用，新图 3 是在途同伴。
- 表号：表 4–11 是新排的。

核对后改的（12/02）：Neon、Astra 各做了一次只读核对，Claude 逐条对着原始文件核过再改；逐条的意见、核对结果和改在哪里见 [REVIEW_CHECK.zh-CN.md](REVIEW_CHECK.zh-CN.md)，两份原报告在 [review_20261202/](review_20261202/)。
这一节改的主要是：区间和合计的口径；写手时刻从调度器登记起算；E 线 eig 不送的 12 人放弃、2 人对；补实际送达的分母、token、不到 60 秒的一层、写手再问、严格的干扰顺序、随机同伴的评分不一致、来源任一次评分算对 78/79；5.1 补到笔记为止的对照、排法归因收窄；5.2 补停止工具本身和到笔记为止的对照、交互的正负方向、第 1 块的笔记；5.3 补 D 线两类点和填法；5.4 sparql 改用中位数；第 6 节花费口径、表 11 门槛编号、ppc 的时间线。

H 线写进来（12/04，用户：“好，写进去吧”）：第 6 节加 Round 7 一段和表 12，口径照 H 线补充 1 第 4 节；Round 6 的部分不改。

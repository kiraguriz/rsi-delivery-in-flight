"""A small simulation of one practice group, to say when and why sharing on finish beats sharing after a round.

One group: N = 8 attempts on one task, at most 4 at once, at least 40 s between two starts (rsi_ours_v1_20261109).

An attempt that has not seen a note succeeds with probability p; its length is drawn from the lengths of no-note
successes or of no-note failures (giving up, or the 1,800 s ceiling). The first attempt that ends done is the source; the
writer then takes w seconds and the note is ready. Each note draws one speed factor for all the attempts that start
with it (in the data their lengths move together within a group; the lengths of attempts that get it mid-flight do not).

  round           4 attempts, wait until all have ended, write if one of them was done, then the next 4. An attempt
                  of round 2 starts with the note if there is one.
  on_finish       a free slot is refilled at once; the note is written as soon as the source ends; an attempt that
                  starts after that starts with it, and an attempt still running gets it mid-flight: from the
                  moment the note is ready it behaves like the attempts that got it mid-flight in the data.

Two other layouts help to read the gap (decompose()):

  refill_held     round's attempts, outcomes and note exactly as drawn, laid out with free slots refilled at once
                  (what rsi_ladder_v2_20261110.analyze.refilled computes from the data)
  refill_new      refilled slots, note as soon as the source ends, but only for attempts that start after it

round -> refill_held is scheduling, refill_held -> on_finish is sharing. refill_held is not a step towards on_finish:
it hands round 2's note to attempts that, refilled, start before round 1 has ended. refill_new against on_finish is what
the note reaching attempts that are already running is worth.

What the model leaves out, on purpose: live's early items (no effect in the data, so live = on_finish here),
block-to-block differences (attempts are independent draws), notes that are wrong (none in the data), and the
machine admitting fewer starts (memory waits).
"""
import dataclasses
import math
import random

N, SLOTS, STAGGER = 8, 4, 40.
ARMS = ('round', 'refill_held', 'refill_new', 'on_finish')


@dataclasses.dataclass
class Pools:
    """What an attempt draws from. Lengths in seconds; a length list may carry weights as (length, weight)."""
    p: float                      # chance that an attempt without a note succeeds (ends done with reward 1)
    success_lengths: list         # no-note successes, start to end
    failure_lengths: list         # no-note failures, start to end
    at_start: list                # (success, length) of attempts that saw the note from their first request, with
                                  # the note's own effect taken out when note_sigma > 0
    mid_flight: list              # (success, seconds from the note being ready to the attempt's end)
    writer: list                  # the writer's seconds
    note_sigma: float = 0.        # how much one note makes all its at-start attempts faster or slower together:
                                  # each note draws a factor exp(N(0, note_sigma)) for its at-start lengths

    def note_factor(self, rng):
        return math.exp(rng.gauss(0., self.note_sigma)) if self.note_sigma else 1.

    def with_note(self, rng, factor):
        success, length = rng.choice(self.at_start)
        return success, length * factor

    @staticmethod
    def pick(rng, lengths):
        if lengths and isinstance(lengths[0], tuple):
            return rng.choices([x for x, _ in lengths], weights=[w for _, w in lengths])[0]
        return rng.choice(lengths)

    def no_note(self, rng):
        if not self.failure_lengths or self.success_lengths and rng.random() < self.p:
            return True, self.pick(rng, self.success_lengths)
        return False, self.pick(rng, self.failure_lengths)


def round_draws(pools, rng):
    """Round mode's attempts in start order: (success, length, gets the note), and the writer's seconds."""
    draws, note = [], False
    writer, factor = rng.choice(pools.writer), pools.note_factor(rng)
    for r in range(N // SLOTS):
        batch = [pools.with_note(rng, factor) if note else pools.no_note(rng) for _ in range(SLOTS)]
        draws += [(s, length, note) for s, length in batch]
        note = note or any(s for s, _ in batch)
    return draws, writer


def round_layout(draws, writer):
    """(seconds, successes) of round mode: a round's 4 start 40 s apart, the next round after all 4 ended (and the
    writer, if the round produced the group's first source)."""
    t0, ends, written = 0., [], False
    for r in range(N // SLOTS):
        batch = draws[r * SLOTS:(r + 1) * SLOTS]
        mine = [t0 + i * STAGGER + length for i, (_, length, _) in enumerate(batch)]
        ends += mine
        t0 = max(mine)
        if not written and any(s for s, _, _ in batch):
            written, t0 = True, t0 + writer
    return max(ends), sum(s for s, _, _ in draws)


def refill_layout(lengths):
    """Makespan of lengths started in order, a free slot refilled at once, 40 s between two starts."""
    running, t, last = [], 0., -math.inf
    for length in lengths:
        if len(running) == SLOTS:
            t = max(t, min(running))
            running.remove(min(running))
        t = max(t, last + STAGGER)
        running.append(t + length)
        last = t
    return max(running)


def refill_group(pools, rng, arm):
    """(seconds, successes) of one group whose free slots are refilled at once and whose note is written as soon as
    the source ends ('refill_new': it reaches only attempts that start later; 'on_finish': also running ones)."""
    note, delivered, factor = math.inf, False, pools.note_factor(rng)
    running, finished = [], []           # [end, success, start, saw_note]
    t, k, last_start = 0., 0, -math.inf
    while k < N or running:
        start_at = max(t, last_start + STAGGER) if k < N and len(running) < SLOTS else math.inf
        end_at = min(r[0] for r in running) if running else math.inf
        note_at = note if arm == 'on_finish' and not delivered else math.inf
        if note_at <= min(start_at, end_at):
            # the note is ready: every attempt still running gets it mid-flight, also one started while it was written
            t, delivered = note_at, True
            for other in running:
                if not other[3]:
                    success, rest = rng.choice(pools.mid_flight)
                    other[0], other[1], other[3] = note + rest, success, True
            continue
        if start_at <= end_at:
            t = start_at
            with_note = t >= note
            success, length = pools.with_note(rng, factor) if with_note else pools.no_note(rng)
            running.append([t + length, success, t, with_note])
            last_start, k = t, k + 1
            continue
        t = end_at
        r = min(running, key=lambda r: r[0])
        running.remove(r)
        finished.append(r)
        if note == math.inf and r[1]:
            note = t + rng.choice(pools.writer)
    return max(f[0] for f in finished), sum(f[1] for f in finished)


def group(pools, rng, arm):
    if arm in ('round', 'refill_held'):
        draws, writer = round_draws(pools, rng)
        if arm == 'round':
            return round_layout(draws, writer)
        return refill_layout([length for _, length, _ in draws]), sum(s for s, _, _ in draws)
    return refill_group(pools, rng, arm)


def simulate(pools, runs=4000, seed=0, arms=ARMS):
    """Per arm: mean seconds, mean successes, and the draws themselves (for pairing). round and refill_held use the
    same random stream, so they are the same groups laid out two ways."""
    out = {}
    for arm in arms:
        rng = random.Random(f'{seed}-{"round" if arm == "refill_held" else arm}')
        draws = [group(pools, rng, arm) for _ in range(runs)]
        out[arm] = dict(seconds=sum(d[0] for d in draws) / runs, successes=sum(d[1] for d in draws) / runs,
                        draws=draws)
    return out


def decompose(sim):
    """The time ratio of means, the extra successes, and where the time gap comes from:
    scheduling   round -> refill_held, the same attempts laid out with free slots refilled at once
    sharing      refill_held -> on_finish, the rest of the gap
    mid_flight   how much longer on_finish would take if the note reached only attempts that start after it
                 (refill_new over on_finish), and how many successes that would cost"""
    s = {arm: sim[arm]['seconds'] for arm in ARMS}
    gap = s['round'] - s['on_finish']
    shares = None if gap <= 0 else dict(scheduling=(s['round'] - s['refill_held']) / gap,
                                        sharing=(s['refill_held'] - s['on_finish']) / gap)
    return dict(ratio=s['on_finish'] / s['round'], shares=shares,
                success_gain=sim['on_finish']['successes'] - sim['round']['successes'],
                mid_flight=dict(longer=s['refill_new'] / s['on_finish'] - 1,
                                successes=sim['on_finish']['successes'] - sim['refill_new']['successes']))


def signed_rank_p(d):
    """One-sided exact Wilcoxon signed-rank p, zeros dropped, mid-ranks for ties (opus_live_round_v1's own)."""
    from opus_live_round_v1_20261109.protocol import signed_rank_p as srp
    return srp(d)


def power(sim, pairs, trials=2000, seed=1, alpha=.05):
    """Chance that the ablation passes with this many pairs: time (signed-rank on log(round/on_finish)) and successes
    (signed-rank on the difference), Holm over the two at alpha, as rsi_ladder_v2_20261110.protocol.judge."""
    rng = random.Random(seed)
    of, rd = sim['on_finish']['draws'], sim['round']['draws']
    both = time_ok = succ_ok = 0
    for _ in range(trials):
        a, b = [rng.choice(of) for _ in range(pairs)], [rng.choice(rd) for _ in range(pairs)]
        tests = dict(t=signed_rank_p([math.log(y[0] / x[0]) for x, y in zip(a, b)]),
                     s=signed_rank_p([x[1] - y[1] for x, y in zip(a, b)]))
        passed = set()
        for level, name in zip((alpha / 2, alpha), sorted(tests, key=tests.get)):
            if tests[name] > level:
                break
            passed.add(name)
        time_ok += 't' in passed
        succ_ok += 's' in passed
        both += passed == {'t', 's'}
    return dict(pairs=pairs, time=time_ok / trials, successes=succ_ok / trials, both=both / trials)

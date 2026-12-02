"""Offline. Made-up data, and the already-read groups of mechanism_model_v1's ATTEMPTS.json; nothing of the running
v3 cell is read and no request is sent."""
import itertools
import json
import math
import random
from pathlib import Path

import pytest

from method_checks_v1_20261114 import pre_note, unpaired

RESEARCH = Path(__file__).resolve().parent.parent


# ---- pre_note ---------------------------------------------------------------------------------------------------------
def attempt(k, end, status='done', note_seen=None):
    return dict(k=k, start=40. * (k - 1), end=end, status=status, note_seen=note_seen)


def group(arm, block, attempts, cell='cell'):
    return dict(effort=cell, block=block, arm=arm, attempts=attempts)


def test_the_first_wave_is_read_as_yes_no_or_cut():
    wave = pre_note.first_wave
    # a first-wave attempt done at 300 s without a note; the others noted afterwards
    assert wave(group('on_finish', 1, [attempt(1, 300.), attempt(2, 500., note_seen=320.)])) == dict(early='yes', seconds=300.)
    # done, but only after the horizon; or everyone gave up: no
    assert wave(group('round', 1, [attempt(1, 450.), attempt(2, 700., 'stopped')]))['early'] == 'no'
    assert wave(group('round', 1, [attempt(k, 600. + k, 'stopped') for k in range(1, 5)]))['early'] == 'no'
    # a later attempt (k = 5) was the source and its note reached the first wave at 350 s: not known
    cut = group('on_finish', 1, [attempt(1, 200., 'stopped'), attempt(2, 900., note_seen=350.), attempt(5, 340.)])
    assert wave(cut) == dict(early='cut', seconds=350.)
    # a 'done' that had already seen the note is not a source of its own
    assert wave(group('on_finish', 1, [attempt(1, 380., note_seen=100.)]))['early'] == 'cut'
    # an attempt outside the first wave does not count
    assert wave(group('on_finish', 1, [attempt(5, 100.)]))['early'] == 'no'


def test_mcnemar_is_exact():
    assert pre_note.mcnemar(4, 0) == dict(one_sided=1 / 16, two_sided=1 / 8)
    assert pre_note.mcnemar(0, 0) == dict(one_sided=1., two_sided=1.)
    assert pre_note.mcnemar(5, 1)['one_sided'] == pytest.approx(7 / 64)


def test_a_cell_is_summed_over_the_blocks_where_both_groups_are_known():
    yes, no = [attempt(1, 300.)], [attempt(1, 900., 'stopped')]
    cut = [attempt(1, 900., note_seen=200.)]
    groups = [group('on_finish', 1, yes), group('round', 1, no), group('on_finish', 2, yes), group('round', 2, yes),
              group('on_finish', 3, cut), group('round', 3, no), group('live', 1, yes), group('on_finish', 4, yes)]
    orders = dict(cell={1: ['none', 'original', 'on_finish', 'live', 'round'], 2: ['none', 'round', 'on_finish']})
    out = pre_note.check(groups, orders)['cells']['cell']
    assert (out['pairs'], out['cut_pairs'], out['both_yes'], out['neither']) == (2, 1, 1, 0)
    assert out['on_finish_only'] == [1] and out['round_only'] == []
    assert out['arms']['on_finish'] == dict(groups=4, yes=3, no=0, cut=1, median_seconds_when_yes=300.)
    assert out['by_what_ran_before']['round after live'] == dict(groups=1, yes=0)
    assert out['by_what_ran_before']['round after none'] == dict(groups=1, yes=1)


def test_the_already_read_groups():
    """What the README reports of the cells whose scores were read before 11/13."""
    table = json.loads((RESEARCH / 'mechanism_model_v1_20261113' / 'ATTEMPTS.json').read_text())
    lock = json.loads((RESEARCH / 'rsi_ladder_v2_20261110' / 'LOCK.json').read_text())
    cells = pre_note.check(table['groups'], pre_note.orders_of(lock, 'low'))['cells']
    low = cells['low']
    assert (low['arms']['on_finish']['yes'], low['arms']['round']['yes'], low['pairs']) == (6, 2, 6)
    assert low['on_finish_only'] == [2, 5, 7, 9] and low['round_only'] == []
    assert low['p'] == dict(one_sided=1 / 16, two_sided=1 / 8)
    assert low['by_what_ran_before']['round after live'] == dict(groups=5, yes=1)
    assert low['by_what_ran_before']['round after none'] == dict(groups=1, yes=1)
    assert cells['medium']['pairs'] + cells['medium']['cut_pairs'] == 20


# ---- unpaired ---------------------------------------------------------------------------------------------------------
def brute_p(ours, other):
    """The same p by listing every way to pick which values are ours."""
    every = list(ours) + list(other)
    ranks = unpaired.doubled_midranks(every)
    observed = sum(ranks[:len(ours)])
    sums = [sum(ranks[i] for i in pick) for pick in itertools.combinations(range(len(every)), len(ours))]
    return sum(s <= observed for s in sums) / len(sums)


def test_the_rank_sum_p_is_exact():
    assert unpaired.rank_sum_p([8, 10, 11, 12, 14, 24], [53, 173, 190]) == pytest.approx(1 / 84)
    assert unpaired.rank_sum_p([53, 173, 190], [8, 10, 11, 12, 14, 24]) == 1.
    rng = random.Random(1)
    for _ in range(40):
        a = [rng.randint(1, 9) for _ in range(rng.randint(1, 5))]          # small integers: ties are common
        b = [rng.randint(1, 9) for _ in range(rng.randint(1, 5))]
        assert unpaired.rank_sum_p(a, b) == pytest.approx(brute_p(a, b))


def test_the_ratio_and_its_interval():
    ours, other = [8., 10., 11., 12., 14., 24.], [53., 173., 190.]
    out = unpaired.ratio_interval(ours, other)
    ratios = sorted(a / b for a in ours for b in other)
    assert out['ratio'] == pytest.approx(math.exp((math.log(ratios[8]) + math.log(ratios[9])) / 2))
    # 3 against 6: P(U <= 1) = 2/84 <= 0.025 < P(U <= 2), so the interval drops one pairwise ratio at each end
    assert out['interval'] == pytest.approx([ratios[1], ratios[-2]])
    assert unpaired.ratio_interval([1., 2.], [3., 4.])['interval'] is None      # 1/6 > 0.025: no 95% interval


def part(seconds, tokens, exams=4, unscored=0):
    return dict(seconds=seconds, tokens=tokens, tokens_upper=tokens, exam_successes=exams, exam_unscored=unscored)


def blocks(original, on_finish, live):
    """Lists by block; None where the part does not count."""
    out = []
    for i, (a, b, c) in enumerate(itertools.zip_longest(original, on_finish, live), 1):
        row = dict(block=i)
        for name, value in (('original', a), ('on_finish', b), ('live', c)):
            if value is not None:
                row[name] = value
        out.append(row)
    return out


def test_a_broken_original_costs_only_itself():
    slow = [part(3000. + 100 * i, 1e7 + i, exams=2) for i in range(4)]
    fast = [part(600. + i, 3e6 + i) for i in range(8)]
    # the original counts in 4 of 8 blocks: paired, 4 pairs can never pass; unpaired, all four tests do
    cell = blocks(slow + [None] * 4, fast, [part(x['seconds'] + .5, x['tokens'] + .5) for x in fast])
    out = unpaired.both_ways(cell)
    assert out['final'] == dict(on_finish='faster_and_cheaper', live='faster_and_cheaper')
    time = out['judgments']['on_finish']['time']
    assert (time['ours'], time['original'], time['p']) == (8, 4, pytest.approx(1 / 495))
    assert out['judgments']['on_finish']['blocks_original'] == [1, 2, 3, 4]


def test_the_guards_still_hold_it_back():
    slow = [part(3000. + i, 1e7 + i, exams=2) for i in range(4)]
    fast = [part(600. + i, 3e6 + i) for i in range(8)]
    fewer = unpaired.both_ways(blocks(slow, [dict(x, exam_successes=1) for x in fast], fast))
    assert fewer['final'] == dict(on_finish='fewer_exam_successes', live='faster_and_cheaper')
    unscored = unpaired.both_ways(blocks([dict(x, exam_unscored=2) for x in slow], [dict(x, exam_successes=3) for x in fast], fast))
    assert unscored['final']['on_finish'] == 'fewer_exam_successes'             # 3 per set against 2 + 2 unscored
    assert unpaired.both_ways(blocks(slow[:2], fast, fast))['final']['on_finish'] == 'incomplete'      # 2 originals
    # tokens that pass only at the input bound do not pass
    heavy = [dict(x, tokens_upper=2e7) for x in fast]
    assert unpaired.both_ways(blocks(slow, heavy, fast))['final']['on_finish'] == 'faster_only'
    # no difference: nothing passes
    same = [part(600. + 37 * i, 3e6 + 1000 * i) for i in range(8)]
    out = unpaired.both_ways(blocks([part(610. + 37 * i, 3e6 + 1000 * i + 5) for i in range(4)], same, same))
    assert out['final'] == dict(on_finish='neither', live='neither')


def test_it_is_written_once_and_says_what_it_is(tmp_path):
    path = tmp_path / 'ANALYSIS.json'
    slow, fast = [part(3000. + i, 1e7 + i) for i in range(3)], [part(600. + i, 3e6 + i) for i in range(6)]
    path.write_text(json.dumps(dict(cell_id='cell', blocks=blocks(slow, fast, fast))))
    assert unpaired.main(path, tmp_path / 'U.json')['standing'] == 'not_the_locked_judgment'
    with pytest.raises(FileExistsError):
        unpaired.main(path, tmp_path / 'U.json')

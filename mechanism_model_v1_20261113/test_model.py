"""Offline: the layouts and estimators do what model.py and fit.py say."""
import random

from mechanism_model_v1_20261113 import fit, model


def fixed(**kw):
    base = dict(p=1., success_lengths=[300.], failure_lengths=[900.], at_start=[(True, 100.)],
                mid_flight=[(True, 50.)], writer=[10.])
    base.update(kw)
    return model.Pools(**base)


def test_refill_layout_refills_a_free_slot_and_keeps_40_s_between_starts():
    # starts 0, 40, 80, 120; then 160 (40 s after 120), 200, 240, 280; each lasts 100
    assert model.refill_layout([100.] * 8) == 380.


def test_round_layout_waits_for_the_round_and_the_writer():
    draws = [(False, 100., False)] * 8
    assert model.round_layout(draws, 10.) == (440., 0)          # 0..220, then 220..440
    draws = [(True, 100., False)] + [(False, 100., False)] * 3 + [(True, 100., True)] * 4
    assert model.round_layout(draws, 10.) == (450., 5)          # round 2 starts after the writer: 230


def test_on_finish_hands_the_note_to_running_attempts():
    # a1 ends done at 300, note ready at 310; a2-a5 (a5 started at 300, before the note) get it then: end at 360;
    # a6-a8 start with it at 360, 400, 440 and last 100
    assert model.refill_group(fixed(), random.Random(0), 'on_finish') == (540., 8)
    # the note only for attempts that start after it: a2-a4 end at 340, 380, 420 with their own 300 s; a5 (started
    # at 300, no note) at 600; a6 starts at 340 with the note ...
    seconds, successes = model.refill_group(fixed(), random.Random(0), 'refill_new')
    assert seconds == 600. and successes == 8


def test_no_note_process_censors_at_the_note():
    attempts = [dict(start=0., end=100., success=1, note_seen=None),
                dict(start=0., end=400., success=1, note_seen=50.),    # saw the note first: censored at 50
                dict(start=0., end=900., success=0, note_seen=None)]
    succ, fail = fit.no_note_process(attempts)
    assert [t for t, _ in succ] == [100.] and [t for t, _ in fail] == [900.]
    assert abs(sum(w for _, w in succ) - .5) < 1e-9 and abs(sum(w for _, w in fail) - .5) < 1e-9


def test_note_effect_keeps_every_draw_and_finds_a_group_spread():
    by_group = dict(a=[(True, 100.), (True, 110.)], b=[(True, 400.), (True, 440.)], c=[(True, 200.)])
    sigma, draws = fit.note_effect(by_group)
    assert len(draws) == 5 and sigma > .5
    flat, _ = fit.note_effect(dict(a=[(True, 100.), (True, 400.)], b=[(True, 100.), (True, 400.)]))
    assert flat == 0.

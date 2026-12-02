import json
import time

import pytest

from shared_nrp_v1_49.shutdown import StopRequested
import pressure_stale_wait_v1_20261115 as fix


class Clock:
    def __init__(self):
        self.t = 0.

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def state(path, session='s', age=0., mode='ok'):
    path.write_text(json.dumps(dict(session_id=session, epoch=time.time() - age, mode=mode)))


def test_a_stale_reading_waits_for_the_next_one(tmp_path):
    path, clock = tmp_path / 'PRESSURE.json', Clock()
    state(path, age=36)

    def sleep(s):
        clock.sleep(s)
        if clock.t >= 3:
            state(path, age=1)                       # the next frame arrives
    got = fix.patient(path, 's', timeout=1, clock=clock, sleep=sleep)
    assert got['mode'] == 'ok' and clock.t == 3
    waits = (tmp_path / 'transport' / 'PRESSURE_STALE_WAITS.jsonl').read_text().splitlines()
    assert len(waits) == 1 and json.loads(waits[0])['waited_seconds'] == 3


def test_a_reading_that_stays_stale_still_stops(tmp_path):
    path, clock = tmp_path / 'PRESSURE.json', Clock()
    state(path, age=36)
    with pytest.raises(StopRequested, match='stale'):
        fix.patient(path, 's', timeout=1, clock=clock, sleep=clock.sleep)
    assert clock.t == fix.GRACE_SECONDS


@pytest.mark.parametrize('kw, match', [(dict(session='other'), 'stale'), (dict(age=-60), 'stale'),
                                       (dict(mode='hard'), 'hard stop')])
def test_another_session_a_future_reading_or_a_hard_stop_stop_at_once(tmp_path, kw, match):
    path, clock = tmp_path / 'PRESSURE.json', Clock()
    state(path, **kw)
    with pytest.raises(StopRequested, match=match):
        fix.patient(path, 's', timeout=1, clock=clock, sleep=clock.sleep)
    assert clock.t == 0


def test_a_missing_reading_stops_at_once(tmp_path):
    with pytest.raises(StopRequested, match='missing'):
        fix.patient(tmp_path / 'PRESSURE.json', 's', timeout=1)


def test_adopt_points_the_lease_guard_at_it():
    import opus_transfer_hybrid_20261102.resources as resources
    before = resources.cached_guard
    try:
        fix.adopt()
        assert fix.adopted() and resources.cached_guard is fix.patient
    finally:
        resources.cached_guard = before

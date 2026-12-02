import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

import haiku_unknown_settle_v1_20261116 as fix


def ledger(path, rows):
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE calls(id TEXT, run_id TEXT, state TEXT, receipt TEXT)')
    for rid, state, position in rows:
        db.execute('INSERT INTO calls VALUES (?,?,?,?)', (rid, 'run', state, json.dumps(dict(position=position))))
    db.commit()
    db.close()


def runtime(tmp_path, luna=(), haiku=()):
    paths = dict(luna=tmp_path / 'luna.sqlite3', haiku=tmp_path / 'haiku.sqlite3')
    ledger(paths['luna'], luna)
    ledger(paths['haiku'], haiku)
    return SimpleNamespace(combined=SimpleNamespace(paths=paths), run_id='run', root=tmp_path, deadline=1e12,
                           position_backends={})


def checks(tmp_path):
    return [json.loads(x) for x in (tmp_path / 'LIFECYCLE.jsonl').read_text().splitlines()]


def test_the_haiku_request_that_ended_the_phase_settles_with_it(tmp_path):
    rt = runtime(tmp_path, haiku=[('h1', 'unknown', 'session')])
    fix.settle_position(rt, dict(id='b03-phase2'), lost='h1')
    got = checks(tmp_path)[-1]
    assert got['sibling_pending_allowed'] and got['haiku_settled_with_phase'] == ['h1'] and got['lost'] == 'h1'


@pytest.mark.parametrize('lost, haiku', [(None, [('h1', 'unknown', 'session')]),             # the phase named none
                                         ('h2', [('h1', 'unknown', 'session')]),             # it named another
                                         ('h1', [('h1', 'known_missing_usage', 'session')])])
def test_any_other_unsettled_haiku_request_still_stops(tmp_path, lost, haiku):
    rt = runtime(tmp_path, haiku=haiku)
    with pytest.raises(RuntimeError, match='retained'):
        fix.settle_position(rt, dict(id='b03-phase2'), lost=lost)
    assert not checks(tmp_path)[-1]['sibling_pending_allowed']


def test_luna_requests_settle_as_the_locked_step_settles_them(tmp_path):
    rt = runtime(tmp_path, luna=[('l1', 'unknown', 'b03-of-a1'), ('l2', 'pending', None)])
    fix.settle_position(rt, dict(id='b03-of-a2'))                     # another position's unknown, and a pending one
    with pytest.raises(RuntimeError, match='retained'):
        fix.settle_position(rt, dict(id='b03-of-a1'))                 # its own position, not named lost
    fix.settle_position(rt, dict(id='b03-of-a1'), lost='l1')
    (tmp_path / 'x').mkdir()
    rt = runtime(tmp_path / 'x', luna=[('l3', 'unknown', None)])
    with pytest.raises(RuntimeError, match='retained'):
        fix.settle_position(rt, dict(id='b03-of-a1'), lost='l3')     # no position on its receipt: held, as before


def test_the_original_step_and_this_one_agree_without_a_haiku_request(tmp_path):
    for name, lost in (('a', None), ('b', 'l1')):
        (tmp_path / name).mkdir()
        rt = runtime(tmp_path / name, luna=[('l1', 'unknown', 'b03-of-a1')])
        outcomes = []
        for step in (fix.ORIGINAL, fix.settle_position):
            try:
                step(rt, dict(id='b03-of-a1'), lost=lost)
                outcomes.append('passed')
            except RuntimeError:
                outcomes.append('held')
        assert outcomes[0] == outcomes[1]


def test_adopt_is_what_the_ladder_context_imports():
    import opus_hard_screen_v7_20261104.campaign as campaign
    before = campaign.settle_position
    try:
        fix.adopt()
        from opus_hard_screen_v7_20261104.campaign import settle_position
        assert fix.adopted() and settle_position is fix.settle_position
    finally:
        campaign.settle_position = before

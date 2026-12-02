"""Offline checks of the release, on a ledger file made here."""
import json
import sqlite3

import pytest

from . import release


def ledger(tmp_path):
    path = tmp_path / 'usage.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY, run_id, operation, state, reserved_usd, reserved_tokens, '
                   'estimated_usd, actual_tokens, receipt, created)')
        db.executemany('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)', [
            ('lost-1', 'run', 'generation', 'unknown', .3, 1000, None, None, '{}', 1.),
            ('lost-2', 'run', 'generation', 'unknown', .3, 1000, None, None, '{}', 2.),
            ('flying', 'run', 'generation', 'pending', .3, 1000, None, None, '{}', 3.),
            ('done', 'run', 'generation', 'known', .3, 1000, .01, 50, '{}', 4.),
            ('other', 'older', 'generation', 'unknown', .2, 500, None, None, '{}', 0.)])
    return path


def states(path):
    with sqlite3.connect(path) as db:
        return dict(db.execute('SELECT id, state FROM calls'))


def test_only_the_named_unknown_rows_change_and_their_cost_stays_booked(tmp_path):
    path = ledger(tmp_path)
    out = release(path, ['lost-1', 'lost-2'], '交给你来办', now='2026-11-11T00:00:00+00:00')
    assert [r['id'] for r in out] == ['lost-1', 'lost-2'] and all(r['was'] == 'unknown' for r in out)
    assert states(path) == {'lost-1': 'unknown_released', 'lost-2': 'unknown_released', 'flying': 'pending',
                            'done': 'known', 'other': 'unknown'}
    with sqlite3.connect(path) as db:
        total = db.execute('SELECT COUNT(*),SUM(COALESCE(estimated_usd,reserved_usd)),'
                           'SUM(COALESCE(actual_tokens,reserved_tokens)) FROM calls').fetchone()
        audits = [json.loads(x[0]) for x in db.execute('SELECT audit_json FROM capacity_releases ORDER BY request_id')]
    assert total == (5, pytest.approx(.3 * 3 + .01 + .2), 1000 * 3 + 50 + 500)
    assert [a['request_id'] for a in audits] == ['lost-1', 'lost-2']
    assert all(a['replay_prohibited'] and a['authorization'] == '交给你来办' and a['original']['state'] == 'unknown'
               for a in audits)


def test_an_audit_row_can_say_what_kind_of_release_it_is(tmp_path):
    path = ledger(tmp_path)
    release(path, ['lost-1'], 'why', extra=dict(kind='upstream_error_before_output', resent=True, replay_prohibited=False))
    release(path, ['lost-2'], 'why')
    with sqlite3.connect(path) as db:
        audits = {json.loads(x[0])['request_id']: json.loads(x[0]) for x in db.execute('SELECT audit_json FROM capacity_releases')}
    assert audits['lost-1']['kind'] == 'upstream_error_before_output' and audits['lost-1']['replay_prohibited'] is False
    assert audits['lost-1']['outcome'] == 'unknown' and audits['lost-1']['capacity_released'] is True
    assert audits['lost-2']['replay_prohibited'] is True and 'kind' not in audits['lost-2']


def test_a_pending_a_known_or_a_missing_row_refuses_the_whole_release(tmp_path):
    path = ledger(tmp_path)
    for ids in (['lost-1', 'flying'], ['done'], ['lost-1', 'nowhere']):
        with pytest.raises(RuntimeError, match='Not an unknown request'):
            release(path, ids, 'why')
    assert states(path)['lost-1'] == 'unknown'
    with pytest.raises(ValueError):
        release(path, [], 'why')
    with pytest.raises(ValueError):
        release(path, ['lost-1'], ' ')
    release(path, ['lost-1'], 'why')
    with pytest.raises(RuntimeError, match='Not an unknown request'):          # released once only
        release(path, ['lost-1'], 'why')


def test_the_watcher_releases_old_unknown_rows_of_its_run_only_and_records_it(tmp_path):
    from .watch import once
    path = ledger(tmp_path)                                    # lost-1 was created at 1 s, lost-2 at 2 s
    assert once('run', tmp_path, age=600., ledger=path, clock=lambda: 500.) == []
    assert [r['id'] for r in once('run', tmp_path, age=600., ledger=path, clock=lambda: 601.5)] == ['lost-1']
    assert states(path)['lost-2'] == 'unknown'
    assert [r['id'] for r in once('run', tmp_path, age=600., ledger=path, clock=lambda: 700.)] == ['lost-2']
    left = states(path)
    assert left['lost-1'] == left['lost-2'] == 'unknown_released'
    assert left['flying'] == 'pending' and left['other'] == 'unknown'                    # another run's row is not ours
    records = sorted(tmp_path.glob('LEDGER_RELEASE_*.json'))
    assert records and all(json.loads(r.read_text())['by'] == 'watch.py' for r in records)
    assert once('run', tmp_path, age=600., ledger=path, clock=lambda: 9999.) == []

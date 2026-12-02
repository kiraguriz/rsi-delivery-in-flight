"""Exercise the production route with scripted HTTP and temporary ledgers."""
import copy
import json
import os
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from rsi_bline_v1_20261114 import tasks
from . import budget
with patch.dict(os.environ, CLINE_CELL='mt-low-eig-a'), patch.object(tasks, 'task', return_value=dict(
        task='largest-eigenval', image='fixture', agent_seconds=900, target_inputs=())):
    from . import runner
from . import accounting, muse, muse_error_resend, muse_unknown
from muse_platform_v1_20261118 import test_muse as fake
from claude_platform_v1.client import ClaudeError
from haiku_cache_v1_20261110 import cached
from rsi_ladder_v1_20261109 import technical
from rsi_share_v33 import lanes
from rsi_share_v33.client import ROUTE

POSITION = 'b01-nw-a1'
BODY = dict(messages=[dict(role='user', content='fixture')], tools=[fake.TOOL], system='fixture system',
            max_output_tokens=32000)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    paths = {k: tmp_path / f'{k}.sqlite' for k in ('luna', 'muse', 'haiku')}
    with sqlite3.connect(paths['haiku']) as db:
        db.execute('CREATE TABLE calls(id)')
    before = paths['haiku'].read_bytes()
    monkeypatch.setattr(muse.platform, '_key', lambda _: 'offline-placeholder')
    monkeypatch.setattr(budget, 'LEDGERS', paths)
    monkeypatch.setattr(muse.platform.urllib.request, 'build_opener', lambda *_: pytest.fail('unscripted HTTP'))

    def make(replies):
        http = fake.Opener(replies)
        limits = budget.CELL_LIMITS[runner.c.CELL_ID]
        clients = runner.runtime.create_clients(tmp_path/'transport', effort='low', limit_seconds=900,
            run_id=runner.c.run_id(), limits=limits, deadline=time.time() + 5000, ledger_paths=paths,
            muse_opener=http, sleep=lambda _: None)
        return *clients, http

    yield make
    assert paths['haiku'].read_bytes() == before


def request_rows(client):
    with sqlite3.connect(client.ledger.path) as db:
        return db.execute('SELECT state, reserved_usd, estimated_usd, receipt FROM calls ORDER BY created').fetchall()


def test_production_lane_and_compaction(tmp_path, setup):
    luna, checker, combined, http = setup([fake.count(), fake.stream(), fake.count(), fake.stream()])
    rt = runner.runtime.Runtime(tmp_path, runner.c.run_id(), limits=budget.CELL_LIMITS[runner.c.CELL_ID],
        deadline=time.time()+5000, clients=(luna, checker), pressure_guard=lambda: None)
    rt.combined = combined
    lane = rt.backend(POSITION)
    assert lane.backend.verifier.client is checker
    system = 'public test system'
    user = 'public question ' + 'x' * 320000
    with lanes.scope(lane, 'assessment', POSITION, 1):
        answer = lane(model='rsi/verifier', system=system, user=user)
        history = [dict(role='user', content=user), dict(role='assistant', content=answer)]
        # Past the Haiku transport's trigger: no summary is asked for, the history stays whole and is sent on.
        lane(model='rsi/verifier', system=system, user='next', history=history)
    assert not lane.backend.fatal.is_set()
    skipped, = [json.loads(line) for path in tmp_path.rglob('COMPACTIONS_SKIPPED.jsonl')
                for line in path.read_text().splitlines()]
    assert skipped['turns'] == 2 and skipped['position'] == POSITION
    assert not list(tmp_path.rglob('COMPACTIONS.jsonl'))
    bodies = [json.loads(req.data) for req in http.calls]
    count, sent, _, second = bodies
    assert len(json.dumps(second['messages'])) > 320000 and len(second['messages']) == 3
    assert sent == cached(dict(count, max_tokens=32000, stream=True, service_tier='standard_only'))
    assert sent['model'] == 'muse-ember-1.0' and sent['output_config'] == {'effort':'high'}
    assert sent['tools'] and sent['messages'] and 'cache_control' not in count
    assert sent['cache_control'] == sent['system'][0]['cache_control'] == {'type': 'ephemeral'}
    assert set(combined.paths) == {'luna','muse'} and combined.snapshot()['requests'] == 4
    booked = request_rows(checker)
    assert booked[1][1] == pytest.approx(.348)
    assert all('offline-placeholder' not in row[-1] for row in booked)
    assert all(json.loads(row[-1])['provider'] == 'muse' and json.loads(row[-1])['lane'] == POSITION for row in booked)
    # The native Muse schema has no capacity_releases table before the first release.
    ac = accounting.ledger([runner.c.run_id()], {}, {'muse': checker.ledger.path, 'luna': luna.ledger.path})
    assert ac.checker[(runner.c.run_id(), 'b01-nw')]['requests'] == 4
    rt.close()


@pytest.mark.parametrize('status', [500, 502, 503, 529])
def test_unknown_is_local_and_held(status, tmp_path, setup):
    _, checker, combined, http = setup([fake.count()] + [fake.Response(b'{}', status) for _ in range(4)])
    token = ROUTE.set(dict(lane=POSITION, position=POSITION))
    try:
        with pytest.raises(ClaudeError) as caught:
            checker.generate(**BODY)
    finally:
        ROUTE.reset(token)
    # User, 2026-11-24: as Haiku's. Three resends, then the request ends unknown as before.
    assert (caught.value.outcome, caught.value.status) == ('unknown', status) and len(http.calls) == 5
    assert [row[:3] for row in request_rows(checker)[1:]] == [('unknown_released', .348, None)] * 4
    log = [json.loads(line) for line in (tmp_path/'transport/MUSE_ERROR_RESENDS.jsonl').read_text().splitlines()]
    assert [(r['status'], r['resent'], r['released'], r['position']) for r in log] == [
        (status, True, True, POSITION)] * 3 + [(status, False, True, POSITION)]
    with sqlite3.connect(checker.ledger.path) as db:
        audit = json.loads(db.execute('SELECT audit_json FROM capacity_releases').fetchone()[0])
    assert audit['kind'] == 'muse_error_status' and '2026-11-24' in audit['authorization']
    rt = SimpleNamespace(root=tmp_path, deadline=time.time()+100, combined=combined, run_id=checker.run_id)
    ctx = SimpleNamespace(position=lambda _: tmp_path, tally=threading.Lock(), unknown=[], schedule=tmp_path/'s.jsonl',
                          settle=lambda row, lost: muse_unknown.settle_position(rt, row, lost=lost))
    assert runner.campaign.unscored(ctx, dict(id=POSITION), caught.value) == 'interrupted_unknown'
    assert json.loads((tmp_path/'INTERRUPTED_UNKNOWN.json').read_text())['provider'] == 'muse'
    muse_unknown.settle_position(rt, dict(id='b01-nw-a2'))
    assert combined.snapshot()['estimated_plus_risk_usd'] == pytest.approx(4 * .348)


def test_error_status_resent_then_answered(tmp_path, setup):
    luna, checker, combined, http = setup([fake.count(), fake.Response(b'{}', 503), fake.stream()])
    token = ROUTE.set(dict(lane=POSITION, position=POSITION))
    try:
        result = checker.generate(**BODY)
    finally:
        ROUTE.reset(token)
    assert result.request_id and len(http.calls) == 3
    assert [row[0] for row in request_rows(checker)] == ['known', 'unknown_released', 'known']
    assert type(checker).__mro__.count(muse_error_resend.Resending) == 1
    # The group's account: the failed request counts as resent, not as unknown, at the input counted just before.
    ac = accounting.ledger([runner.c.run_id()], {}, {'muse': checker.ledger.path, 'luna': luna.ledger.path})
    group = ac.checker[(runner.c.run_id(), 'b01-nw')]
    assert (group['requests'], group['resent'], group['unknown']) == (3, 1, 0)
    failed, = [e for e in ac.events if e['kind'] == 'muse_error_503']
    assert failed['resent'] and not failed['unknown']
    counted = json.loads(request_rows(checker)[0][-1])['counted_input_tokens']
    assert group['tokens'] < 2 * counted + 2 * 32000 + 1000  # not a context window for the failed request


@pytest.mark.parametrize('reply', [fake.Response(b'{}', 504), fake.Response(b'{}', 408), TimeoutError('no answer')])
def test_other_failures_stay_unknown_without_resend(reply, tmp_path, setup):
    _, checker, combined, http = setup([fake.count(), reply])
    with pytest.raises(ClaudeError) as caught:
        checker.generate(**BODY)
    assert caught.value.outcome == 'unknown' and len(http.calls) == 2
    assert request_rows(checker)[1][:3] == ('unknown', .348, None)
    assert not (tmp_path/'transport/MUSE_ERROR_RESENDS.jsonl').exists()


def cut(open_block=False):
    events = list(fake.events())
    events[-2]['delta']['stop_reason'] = 'max_tokens'
    if open_block:
        del events[-3]
    return fake.Response(''.join(f'data: {json.dumps(e)}\n\n' for e in events).encode())


@pytest.mark.parametrize('technical_gate', [False, True])
def test_rate_limit_cap_resends_and_gate(technical_gate, setup):
    _, checker, _, http = setup([fake.Response(b'{}', 429), fake.count(), cut(True),
                                fake.count(), cut(), fake.count(), fake.stream()])
    client = technical.GateClient(checker) if technical_gate else checker
    result = client.generate(**BODY)
    assert result.text == 'OK' and not http.replies
    bodies = [json.loads(req.data) for req in http.calls]
    assert bodies[2] == bodies[4] == bodies[6]
    assert bodies[0] == bodies[1] == bodies[3] == bodies[5]
    assert bodies[2]['tool_choice']['type'] == ('none' if technical_gate else 'auto')
    assert bodies[2]['max_tokens'] == 32000
    assert [r[0] for r in request_rows(checker)] == ['rejected'] + ['known']*6
    log = [json.loads(line) for line in checker.record.read_text().splitlines()]
    assert [r['kind'] for r in log] == ['cap_truncation']*2 + ['cap_truncation_resampled']


def test_cap_exhaustion(setup):
    _, checker, _, http = setup([item for _ in range(3) for item in (fake.count(), cut())])
    with pytest.raises(muse.verifier_cap.CapTruncation) as err:
        checker.generate(**BODY)
    assert len(http.calls) == 6 and runner.campaign.known_ending(err.value)['kind'] == 'position_cap_truncated'


def test_hard_and_round_caps(setup):
    _, checker, _, http = setup([])
    with sqlite3.connect(checker.ledger.path) as db:
        db.execute("INSERT INTO calls VALUES ('old','prior','/messages','known',0,0,139.9,1,'{}',0)")
    with pytest.raises(RuntimeError, match='Muse ledger ceiling'):
        runner.muse_room(path=checker.ledger.path)
    with pytest.raises(muse.BudgetError, match='Cash budget'):
        checker.ledger.reserve(checker.run_id, '/messages', .348, 1032000)
    assert not http.calls
    use = dict(hours=0., budget_usd=16., max_requests=0, max_tokens=0, muse_usd=16., haiku_usd=0.)
    limits = budget.CELL_LIMITS[runner.c.CELL_ID]
    assert budget.room(use, limits, 2.5, 4.) == []
    assert budget.room(dict(use, muse_usd=16.01), limits, 2.5, 4.) == ['muse_usd']

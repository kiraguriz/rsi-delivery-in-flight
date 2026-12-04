"""Exercise the H owner, native Messages bodies and real SQLite admission through in-memory HTTP responses."""
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from claude_platform_v1.accounting import BudgetError
from claude_platform_v1.backend import request_scope
from haiku_cache_v1_20261110 import MARK
from muse_platform_v1_20261118 import test_muse as fake
from opus_transfer_live_20261102.mechanism import CURRENT
from rsi_share_v33.client import ROUTE
from . import accounting, budget, writer
from .test_runtime import runner
from rsi_gline_v1_20261129 import modes as frozen
from . import muse_actor as ma

POSITION = 'b01-sx-a2'
LIMITS = dict(budget_usd=17, max_tokens=100_000_000, max_requests=6250)
ASK = dict(system='system', messages=[dict(role='user', content='observation')])


def stream(name, args):
    events = list(fake.events(tool=True))
    for e in events:
        block, delta = e.get('content_block', {}), e.get('delta', {})
        if block.get('type') == 'tool_use':
            block['name'] = name
        if delta.get('type') == 'input_json_delta':
            delta['partial_json'] = json.dumps(args)
    return fake.Response(''.join(f'data: {json.dumps(e)}\n\n' for e in events).encode())


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from rsi_ours_v1_20261109 import sending
    monkeypatch.setattr(sending, 'Luna', Mock(side_effect=AssertionError('H constructed Luna')))
    monkeypatch.setattr(ma.platform, '_key', lambda *_: 'offline-placeholder-only')
    actual_decision = ma.count_decision
    def build(replies, effort='low', local=False):
        if not local:
            monkeypatch.setattr(ma, 'count_decision', lambda *args: (actual_decision(*args)[0], False))
        opener, waits = fake.Opener(replies), []
        paths = {p: tmp_path / (p + '.sqlite') for p in ('muse', 'haiku')}
        deadline = time.time() + 3000
        actor, haiku, combined = ma.clients(tmp_path/'transport', effort=effort, limit_seconds=900,
            run_id='h-fixture', limits=LIMITS, deadline=deadline, caps=dict(muse=10, haiku=4),
            ledger_paths=paths, muse_opener=opener, haiku_opener=fake.Opener([]), sleep=waits.append)
        runtime = ma.Runtime(tmp_path, 'h-fixture', clients=(actor, haiku), limits=LIMITS, deadline=deadline,
                             pressure_guard=lambda: None)
        runtime.combined = combined
        return runtime, opener, waits
    return build


def test_framework_calls_match_frozen_g_transport(setup, tmp_path, monkeypatch):
    from core.actor import build_system
    from rsi_ours_v1_20261109.attempts import configure_actor
    from rsi_ours_v1_20261109.test_ours import Bodies, ReplyStream, Clock, call, luna_client
    from rsi_ours_v1_20261109 import sending
    from opus_hybrid_calibration_20261102.transport import Luna as ReferenceBackend
    import luna_auto_reply_v1_20261113 as auto
    from opus_live_round_v1_20261109 import writer as frozen_writer

    program = dict(lang='bash', code='true')
    rt, opener, _ = setup([fake.count(), stream('program', program), fake.count(), fake.stream(),
                           fake.count(), fake.stream()])
    system = build_system(configure_actor(900))
    calls = [('Synthetic task', None), ('trace output 83', 'tool_result')]
    hook = SimpleNamespace(inject=lambda text: text+'\n\n一条固定的同伴笔记')
    def replay(backend):
        hist, token = [], CURRENT.set(hook)
        try:
            with request_scope('assessment', POSITION, 1):
                for user, _ in calls:
                    out = backend.chat('rsi/target', system, user, history=hist)
                    hist.extend([dict(role='user', content=user), dict(role='assistant', content=out)])
        finally:
            CURRENT.reset(token)
        return hist

    lane = rt.backend(POSITION)
    assert lane.backend.verifier.client is rt.haiku and lane.backend.actor.client is rt.muse
    history = replay(lane.backend)
    evidence = {'source_instruction':'开发用假记录', 'text':'trace 83'}
    writer.generate(rt, 'b01-sx', evidence)
    # A separately constructed G reference, with the same recorded framework inputs and a fake Responses stream.
    http = Bodies([ReplyStream([call('program', program)]), ReplyStream([dict(type='message', role='assistant',
                    content=[dict(type='output_text', text='OK')])]), ReplyStream([])])
    with monkeypatch.context() as ref:
        ref.setattr(sending, 'Luna', frozen.Luna)
        ref.setattr(auto.cpa.Backend, 'chat', auto.chat)
        ref.setitem(auto.STATE, 'log', None)
        ref_client = auto.adopt_client(luna_client(tmp_path, http, Clock(), 'low'))
        reference = ReferenceBackend(tmp_path/'reference', client=ref_client, lane=POSITION, run_id='g-fixture',
                                     **LIMITS, max_seconds=800)
        assert history == replay(reference)
        frozen_writer.generate(SimpleNamespace(luna=ref_client), 'b01-sx', evidence)
    native = [json.loads(r.data) for r in opener.calls if r.full_url.endswith('/messages')]
    assert len(native) == len(http.bodies) == 3
    for i, (old, new) in enumerate(zip(http.bodies, native)):
        assert new['system'] == [dict(type='text', text=old['instructions'], cache_control=MARK)]
        assert new['cache_control'] == MARK and new['max_tokens'] == ref_client.profile.output_cap == 128000
        assert 'max_output_tokens' not in old  # CPA applies the frozen cap during accounting.
        assert new['output_config']['effort'] == old['reasoning']['effort'] == ('high' if i == 2 else 'low')
        assert new.get('tools', []) == ma.native_tools(old.get('tools', []))
        if i != 1:
            assert new['messages'][-1]['content'] == old['input'][-1]['content']
        else:
            assert new['messages'][-1]['content'][0]['content'] == old['input'][-1]['output']
            assert new['messages'][1]['content'][0]['type'] == 'redacted_thinking'
            assert new['messages'][1]['content'][1]['input'] == program
    assert [t['name'] for t in native[0]['tools']] == ['program','done']
    assert native[0]['tool_choice'] == dict(type='auto', disable_parallel_tool_use=True)
    assert history[-1]['content'] == 'OK' and (tmp_path/'transport/MUSE_WITHOUT_TOOL_CALL.jsonl').is_file()
    assert all(r.full_url.startswith('https://api.meta.ai/v1/') for r in opener.calls)
    costs = accounting.ledger(['h-fixture'], {}, rt.combined.paths)
    cost = costs.muse['h-fixture', 'b01-sx']
    assert cost['requests'] == 6 and cost['input_tokens'] == 300 and cost['output_tokens'] == 60
    assert rt.combined.snapshot()['providers']['haiku']['requests'] == 0


@pytest.mark.parametrize('status', [500, 502, 503, 529])
def test_three_resends_and_four_releases(setup, status):
    rt, http, waits = setup([fake.count()] + [fake.Response(b'{}', status) for _ in range(4)])
    token = ROUTE.set(dict(position=POSITION, lane=POSITION, framework_role='target'))
    try:
        with pytest.raises(ma.MuseEnding, match='unknown'):
            rt.muse.generate(**ASK)
    finally:
        ROUTE.reset(token)
    assert waits == [10,30,60] and len(http.calls) == 5
    assert all(r.data == http.calls[1].data for r in http.calls[1:])
    rows = fake.rows(rt.muse)
    assert all(r[1:4] == ('unknown_released', budget.MUSE_RESERVE, 1_128_000) for r in rows[1:])
    stats = accounting.ledger(['h-fixture'], {}, rt.combined.paths).muse['h-fixture','b01-sx']
    assert stats['usd'] == pytest.approx(4*budget.MUSE_RESERVE)
    assert stats['resent'] == 3 and stats['unknown'] == 1
    assert rt.combined.snapshot()['occupied_slots'] == 0


@pytest.mark.parametrize('failure', ['504','timeout','broken','malformed_count'])
def test_unknown_ends_its_sender_only(setup, tmp_path, failure):
    from . import endings
    replies = [fake.Response(b'{}')] if failure == 'malformed_count' else [fake.count()]
    if failure == '504':
        replies.append(fake.Response(b'{}', 504))
    if failure == 'broken':
        replies.append(fake.stream(broken=True))
    rt, http, waits = setup(replies)
    if failure == 'timeout':
        send = http.open
        def until_timeout(request, timeout):
            if request.full_url.endswith('/messages'):
                raise TimeoutError('synthetic timeout')
            return send(request, timeout)
        http.open = until_timeout
    with request_scope('assessment', POSITION, 1), pytest.raises(ma.MuseEnding) as err:
        rt.backend(POSITION).backend.chat('rsi/target', 's', 'u')
    assert err.value.outcome == 'unknown' and not waits
    assert fake.rows(rt.muse)[-1][1] == 'unknown'
    ctx = SimpleNamespace(tally=threading.Lock(), unknown=[], position=lambda r: tmp_path/r['id'],
                          schedule=tmp_path/'schedule.jsonl', settle=Mock())
    row = dict(id=POSITION, group='b01-sx', mode='split_free', k=2)
    from .conftest import unknown_audit_fixture
    unknown_audit_fixture(ctx, row, tmp_path)
    assert endings.unscored(ctx, row, err.value) == 'interrupted_unknown'
    ctx.settle.assert_called_once_with(row, lost=err.value.request_id)
    assert json.loads((tmp_path/POSITION/'INTERRUPTED_UNKNOWN.json').read_text())['provider'] == 'muse'
    assert endings.passes(dict(provider='muse', id=err.value.request_id, state='unknown', position=POSITION),
                          dict(id='b01-sx-a3'), None)
    # A different real lane can still complete a request, while the unknown retains its original risk.
    if failure == 'timeout':
        http.open = send
    http.replies.extend([fake.count(), fake.stream()])
    with request_scope('assessment', 'b01-sx-a3', 2):
        assert rt.backend('b01-sx-a3').backend.chat('rsi/target','s','u') == 'OK'


def test_429_retries_and_technical_tool(setup):
    rt, http, waits = setup([fake.count(), fake.Response(b'{}', 429, {'retry-after':'1'}), stream('ready', {})],
                            effort='high')
    ma.technical_gate(rt)
    assert waits and len(http.calls) == 3 and http.calls[1].data == http.calls[2].data
    assert [r[1] for r in fake.rows(rt.muse)] == ['known','rejected','known']
    stats = accounting.ledger(['h-fixture'], {}, rt.combined.paths).muse_processes['h-fixture']
    assert stats['rate_limit_retries'] == stats['rate_limits'] == 1
    assert json.loads((rt.root/'technical/EFFORT_GATE.json').read_text())['requested_effort'] == 'high'


def test_input_cap_and_skipped_compaction(setup, monkeypatch):
    rt, http, _ = setup([fake.count(), fake.stream(), fake.count(budget.MUSE['input_hard_cap']+1)])
    monkeypatch.setattr(ma, 'COMPACT_AT', 0)
    lane = rt.backend(POSITION)
    with request_scope('assessment', POSITION, 1):
        assert lane.backend.chat('rsi/target','s','first') == 'OK'
        with pytest.raises(ma.MuseEnding) as err:
            lane.backend.chat('rsi/target','s','second',history=[dict(role='user',content='first'),
                                                               dict(role='assistant',content='OK')])
    assert err.value.outcome == 'input_limit_before_generation' and runner.endings.known(err.value)['provider']=='muse'
    assert len(http.calls) == 3 and http.calls[-1].full_url.endswith('/count_tokens')
    assert json.loads(http.calls[-1].data)['messages'][1]['content'][0]['type']=='redacted_thinking'
    assert len((rt.root/'transport/COMPACTIONS_SKIPPED.jsonl').read_text().splitlines()) == 2


def test_other_model_refused(setup):
    rt, http, waits = setup([fake.count(), fake.stream(model='different')])
    with pytest.raises(ma.MuseEnding, match='unexpected_model'):
        rt.muse.generate(**ASK)
    assert fake.rows(rt.muse)[-1][1] == 'known_missing_usage' and len(http.calls)==2 and not waits


def test_writer_deadline_between_count_and_generation(setup):
    rt, http, _ = setup([fake.count()])
    token = writer.wire_check.set(lambda: len(http.calls) == 1)
    try:
        with pytest.raises(ma.MuseEnding, match='not_sent'):
            writer.generate(rt,'b01-sx', {'text':'fixture'})
    finally:
        writer.wire_check.reset(token)
    assert len(http.calls) == 1 and fake.rows(rt.muse)[-1][1] == 'rejected'
    assert rt.combined.snapshot()['estimated_plus_risk_usd'] == 0


def test_muse_global_ceiling_and_parallel_bounds(setup):
    rt, _, _ = setup([])
    provider = rt.muse.ledger.inner
    assert provider.budget['ceiling_usd'] == 140
    assert rt.haiku.ledger.inner.budget['ceiling_usd'] == 185
    assert (provider.budget['max_inflight'],provider.budget['max_inflight_per_line']) == (8,5)
    provider.register('previous','opus',140,10,10,600,'fixture')
    provider.finish(provider.reserve('previous','/messages',139.6,1), 'known', {}, usd=139.6, tokens=1)
    with pytest.raises(BudgetError, match='Cash budget'):
        rt.muse.ledger.reserve('h-fixture','/messages',budget.MUSE_RESERVE,1_128_000)
    with pytest.raises(RuntimeError, match='140'):
        runner.muse_room(rt.muse.ledger.path)


def test_verifier_lane_uses_original_haiku_chain(setup, monkeypatch):
    from claude_platform_v2.client import ClaudeClient
    rt, http, _ = setup([])
    sent = {}
    class Captured(Exception):
        pass
    def capture(self, path, body, **kwargs):
        assert self is rt.haiku
        sent[path] = body
        if path.endswith('/count_tokens'):
            return 15
        raise Captured
    monkeypatch.setattr(ClaudeClient, '_request', capture)
    lane = rt.backend(POSITION)
    with request_scope('assessment', POSITION, 1), pytest.raises(Captured):
        lane.backend.chat('rsi/verifier', 'Verify the observation.', 'fixture')
    assert not http.calls and set(sent) == {'/messages/count_tokens', '/messages'}
    body = sent['/messages']
    assert body['output_config'] == {'effort':'high'} and body['model'] == rt.haiku.cfg['model']
    assert body['cache_control'] == MARK and body['max_tokens'] == 32000
    assert body['tools'] and body['system'][0]['cache_control'] == MARK


def test_fourth_haiku_reservation_waits_for_a_real_settlement(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    rt, _, _ = setup([])
    ledger = rt.haiku.ledger
    hold = lambda: ledger.reserve(rt.run_id, '/messages', 1.08, 1_032_000)
    held = [hold() for _ in range(3)]
    noticed = threading.Event()
    reserve = ledger.inner.reserve
    def observe(*args):
        try:
            return reserve(*args)
        except BudgetError:
            noticed.set()
            raise
    monkeypatch.setattr(ledger.inner, 'reserve', observe)
    with ThreadPoolExecutor(1) as pool:
        next_request = pool.submit(hold)
        try:
            assert noticed.wait(3) and not next_request.done()
        finally:
            ledger.finish(held[0], 'known', {}, usd=.01, tokens=100)
        held.append(next_request.result(timeout=3))
    assert len(set(held)) == 4
    assert rt.combined.snapshot()['estimated_plus_risk_usd'] == pytest.approx(3*1.08+.01)

def test_preflight_cannot_construct_any_backend(tmp_path):
    runtime = ma.Runtime(tmp_path, 'zero-fixture', clients=(None,None), limits=LIMITS,
                         deadline=time.time()+3000, pressure_guard=lambda: None)
    with pytest.raises(RuntimeError, match='no model clients'):
        runtime.backend('technical')
    assert not runtime.backends


@pytest.mark.parametrize('size,extra,skip', [(436000, False, True), (436001, False, False), (1000, True, False)])
def test_final_wire_byte_boundary_and_identical_body(setup, size, extra, skip, monkeypatch):
    from rsi_hline_v1_20261202.muse_actor import Client as FirstClient
    rt, http, _ = setup(([fake.count()] if not skip else []) + [fake.stream()], local=True)
    system = '中文'
    block = dict(type='fixture_unknown' if extra else 'text', text='')
    messages = [dict(role='user', content=[block])]
    kwargs = dict(messages=messages, system=system)
    body = rt.muse._body(messages, system, None)
    base = ma.count_decision(body, rt.muse.cfg, ma.OUTPUT_CAP)[0]
    block['text'] = 'a' * (size-base)
    rt.muse.generate(**kwargs)
    assert len(http.calls[-1].data) == size
    assert len(http.calls) == 2-int(skip)
    assert accounting.ledger(['h-fixture'], {}, rt.combined.paths).muse_processes['h-fixture']['count_requests'] == int(not skip)
    log = json.loads((rt.root/'transport/COUNT_SKIPPED.jsonl').read_text())
    assert (log['request_bytes'], log['kind']) == (size, 'skipped' if skip else 'counted')
    # Exercise the old generator including its cached transport, with the same synthetic opener and no HTTP.
    first = object.__new__(FirstClient)
    first.__dict__.update(rt.muse.__dict__)
    http.replies.extend([fake.count(), fake.stream()])
    first.generate(**kwargs)
    assert http.calls[-1].data == http.calls[-3].data


def test_local_unknown_upper_bound_and_receipt(setup):
    rt, http, _ = setup([fake.Response(b'{}',504)], local=True)
    with pytest.raises(ma.MuseEnding):
        rt.muse.generate(**ASK)
    assert len(http.calls)==1
    size = len(http.calls[0].data)
    ac = accounting.ledger(['h-fixture'], {}, rt.combined.paths)
    costs = ac.muse_processes['h-fixture']
    assert (costs['tokens'], costs['tokens_upper'], costs['booked_tokens']) == (size,size+128000,1128000)


def test_large_count_can_stop_before_generation(setup):
    rt, http, _ = setup([fake.count(budget.MUSE['input_hard_cap']+1)], local=True)
    with pytest.raises(ma.MuseEnding,match='input_limit_before_generation'):
        rt.muse.generate(messages=[dict(role='user', content='文'*150000)])
    assert len(http.calls)==1 and http.calls[0].full_url.endswith('/count_tokens')


def test_nested_tool_result_unknown_type_still_counts():
    assert not ma.known_content([dict(type='tool_result',content=[dict(type='image')])])


def test_opposite_ledger_can_unblock_combined_reserve(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    rt,_,_=setup([])
    combined=rt.combined
    combined.cash=1.1
    haiku=rt.haiku.ledger
    first=haiku.reserve(rt.run_id,'/messages',1.08,1032000)
    observed=threading.Event()
    snapshot=combined.snapshot
    def sample():
        value=snapshot()
        if value['requests']==1:
            observed.set()
        return value
    monkeypatch.setattr(combined, 'snapshot',sample)
    with ThreadPoolExecutor(1) as pool:
        request=pool.submit(rt.muse.ledger.reserve,rt.run_id,'/messages',budget.MUSE_RESERVE,1128000)
        try:
            assert observed.wait(3) and not request.done()
        finally:
            haiku.finish(first,'known',{},usd=.01,tokens=2)
        assert request.result(timeout=3)


def test_underlying_dispatch_excludes_remote_counts(setup, tmp_path):
    rt, opener, _ = setup([fake.count(), stream('program', dict(lang='bash', code='true'))])
    with request_scope('assessment', POSITION, 'dispatch'):
        rt.backend(POSITION).backend.chat('rsi/actor','system','task')
    log = tmp_path/'transport/MUSE_DISPATCH.jsonl'
    dispatch, = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(opener.calls)==2 and dispatch['position']==POSITION and dispatch['request_id']


def test_group_provider_guard_resets_at_next_group(setup, monkeypatch):
    rt,_,_=setup([])
    monkeypatch.setattr(budget, 'GROUP_USD', dict(muse=.5, haiku=5))
    rt.combined.begin_group()
    ledger = rt.muse.ledger
    rid = ledger.reserve(rt.run_id, '/messages', .492, 1128000)
    ledger.finish(rid,'known',{},usd=.1,tokens=20)
    with pytest.raises(BudgetError, match='Group request/token/cost guard reached'):
        ledger.reserve(rt.run_id, '/messages', .492, 1128000)
    rt.combined.begin_group()
    assert ledger.reserve(rt.run_id, '/messages', .492, 1128000)


@pytest.mark.parametrize('status', [400, 504])
def test_failed_generation_receipt_keeps_input_bound(setup, status):
    rt, opener, _ = setup([fake.Response(b'{}',status)], local=True)
    with pytest.raises(ma.MuseEnding) as failure:
        rt.muse.generate(**ASK)
    assert len(opener.calls) == 1
    assert rt.muse.ledger.receipt(failure.value.request_id)['input_bound'] == len(opener.calls[0].data)


def test_count_failure_does_not_deliver(setup, tmp_path):
    from rsi_ours_v1_20261109 import attempts
    from rsi_ours_v1_20261109.test_ours import material
    from . import review
    rt, opener, _ = setup([fake.Response(b'{}',504)])
    pos = tmp_path/'positions'/POSITION
    note = dict(material('fixture', 'b01-sx', 'source'), ready_epoch=time.time()-1)
    hook = attempts.Delivery(dict(id=POSITION, group='b01-sx', arm='split_free'), pos,
                             SimpleNamespace(view=lambda p:(note, [], time.time())), time.time()-2, early=False)
    token = CURRENT.set(hook)
    try:
        with request_scope('assessment', POSITION, 1), pytest.raises(ma.MuseEnding):
            rt.backend(POSITION).backend.chat('rsi/actor','system','task')
    finally:
        CURRENT.reset(token)
    assert len(opener.calls) == 1 and opener.calls[0].full_url.endswith('/count_tokens')
    assert not review.delivery_row(pos, note['ready_epoch'])['received']


def test_group_denial_frozen_at_reservation(setup, monkeypatch, tmp_path):
    rt, _, _ = setup([])
    rt.combined.begin_group()
    monkeypatch.setattr(budget, 'GROUP_TOKENS', 1)
    with pytest.raises(BudgetError):
        rt.muse.ledger.reserve(rt.run_id, '/messages', .1, 2)
    frozen = json.loads((tmp_path/'transport/ADMISSION_REFUSAL.json').read_text())
    assert (frozen['level'], frozen['ledger'], frozen['item']) == ('group','muse','tokens')


@pytest.mark.parametrize('guard', ['combined', 'muse'])
@pytest.mark.parametrize('holders', ['own', 'foreign', 'mixed', 'mixed_pending'])
def test_lane_refusal_identifies_all_holders(setup, guard, holders):
    rt, _, _ = setup([])
    # Muse limits the Opus line to five. A sixth slot on Haiku fills the combined guard.
    providers = [rt.muse] * 5 + ([rt.haiku] if guard == 'combined' else [])
    for client in set(providers):
        client.ledger.inner.register('older-leg', 'opus', 1, 10, 100, 600, 'fixture')
    for index, client in enumerate(providers):
        foreign = holders == 'foreign' or holders.startswith('mixed') and index == len(providers)-1
        owner = 'older-leg' if foreign else rt.run_id
        ledger = client.ledger.inner
        rid = ledger.reserve(owner, '/messages', 0, 1)
        if not (foreign and holders == 'mixed_pending'):
            ledger.finish(rid, 'unknown', {})
    with pytest.raises(BudgetError, match='Shared request lanes'):
        rt.muse.ledger.reserve(rt.run_id, '/messages', 0, 1)
    refusal = json.loads((rt.combined.output/'ADMISSION_REFUSAL.json').read_text())
    expected = 'group' if holders == 'own' else 'shared_lanes'
    assert (refusal['level'], refusal['ledger'], refusal['item']) == (expected, guard, 'lanes')


@pytest.mark.parametrize('constraint, expected', [('cash', 'ledger_hard_cap'), ('screen', 'screen'), ('round', 'round')])
def test_refusal_at_provider_transaction(tmp_path, constraint, expected):
    root = tmp_path/'transport'
    paths = {p: tmp_path/(p+'.sqlite') for p in ('muse','haiku')}
    actor, _, combined = ma.clients(root, run_id='fixture', effort='low', limit_seconds=90,
        ledger_paths=paths, limits=LIMITS, deadline=time.time()+100, caps=dict(muse=.5,haiku=4),
        cash_levels=dict(muse=constraint), muse_opener=fake.Opener([]), haiku_opener=fake.Opener([]))
    if constraint == 'cash':
        actor.ledger.inner.budget['ceiling_usd'] = .2
    with pytest.raises(BudgetError):
        actor.ledger.reserve('fixture','/messages',.6,100)
    refusal = json.loads((root/'ADMISSION_REFUSAL.json').read_text())
    assert [refusal[k] for k in ('level','ledger','item')] == [expected, 'muse', 'usd']


def test_screen_technical_calls_count_toward_group(tmp_path, monkeypatch):
    run = 'rsi-hline2-hs-low-qopt-1-1'
    paths = {p: tmp_path/(p+'.sqlite') for p in ('muse','haiku')}
    actor, _, combined = ma.clients(tmp_path/'transport', run_id=run, effort='low', limit_seconds=90,
        ledger_paths=paths, limits=LIMITS, deadline=time.time()+100, caps=dict(muse=.5,haiku=4))
    monkeypatch.setattr(budget, 'GROUP_USD', dict(muse=.5, haiku=5))
    rid = actor.ledger.reserve(run, '/messages', .15, 1)
    actor.ledger.finish(rid, 'known', {}, usd=.15, tokens=1)
    combined.begin_group()
    with pytest.raises(BudgetError):
        actor.ledger.reserve(run, '/messages', .4, 1)
    assert json.loads((combined.output/'ADMISSION_REFUSAL.json').read_text())['level'] == 'group'


def test_unknown_dispatched_generation_delivers_once(setup, tmp_path):
    from rsi_ours_v1_20261109 import attempts
    from rsi_ours_v1_20261109.test_ours import material
    from . import review
    rt, opener, _ = setup([fake.count(), fake.Response(b'{}',504)])
    folder = tmp_path/'positions'/POSITION
    note = dict(material('fixture', 'b01-sx', 'source'), ready_epoch=time.time()-1)
    hook = attempts.Delivery(dict(id=POSITION, group='b01-sx', arm='split_free'), folder,
        SimpleNamespace(view=lambda _: (note, [], time.time())), time.time()-2, early=False)
    token = CURRENT.set(hook)
    try:
        with request_scope('assessment', POSITION, 1), pytest.raises(ma.MuseEnding):
            rt.backend(POSITION).backend.chat('rsi/actor','system','task')
    finally:
        CURRENT.reset(token)
    assert len(opener.calls) == 2 and opener.calls[-1].full_url.endswith('/messages')
    row = review.delivery_row(folder, note['ready_epoch'])
    assert row['received'] and row['delivery_request'] == 1
    dispatch = json.loads((tmp_path/'transport/MUSE_DISPATCH.jsonl').read_bytes())
    receipt = json.loads((folder/'DELIVERED.json').read_bytes())
    assert dispatch['epoch'] == receipt['epoch'] == row['receipt_epoch']
    assert dispatch['request_id'] == receipt['request_id']


@pytest.mark.parametrize('name, args', [
    ('done', dict(checks='[{"desc": "d", "probe": "p"}]')),  # the array sent as a JSON string (gitweb-1, 12/03)
    ('program', dict(lang='perl', code='true')),
    ('program', dict(code='true')),
])
def test_schema_mismatch_ends_only_its_attempt(setup, tmp_path, name, args):
    from core.actor import build_system
    from rsi_ours_v1_20261109.attempts import configure_actor
    from . import endings
    endings.adopt()
    system = build_system(configure_actor(900))
    rt, http, waits = setup([fake.count(), stream(name, args)])
    with request_scope('assessment', POSITION, 1), pytest.raises(ma.MuseEnding) as err:
        rt.backend(POSITION).backend.chat('rsi/target', system, 'u')
    assert err.value.outcome == 'tool_protocol' and err.value.request_id and not waits
    known = endings.known(err.value)
    assert known == dict(kind='muse_tool_protocol', provider='muse', request_ids=[err.value.request_id])
    from rsi_ladder_v1_20261109 import campaign
    assert campaign.known_ending(err.value) == known and known['kind'] in campaign.KNOWN
    log = [json.loads(line) for line in (tmp_path/'transport/MUSE_TOOL_PROTOCOL.jsonl').read_text().splitlines()]
    assert [(e['request_id'], e['function']) for e in log] == [(err.value.request_id, name)]
    assert 'detail' in log[0] and 'checks' not in json.dumps(log) and 'true' not in json.dumps(log)
    # The reply was booked as a known Muse result; another lane still completes a request.
    assert fake.rows(rt.muse)[-1][1] != 'unknown'
    http.replies.extend([fake.count(), fake.stream()])
    with request_scope('assessment', 'b01-sx-a3', 2):
        assert rt.backend('b01-sx-a3').backend.chat('rsi/target', 's', 'u') == 'OK'


@pytest.mark.parametrize('name, args', [('stop', dict(reason='x')), ('program', dict(lang='bash', code='   '))])
def test_other_decoder_errors_still_stop(setup, name, args):
    from core.actor import build_system
    from rsi_ours_v1_20261109.attempts import configure_actor
    from model_providers_v2.native_tools import ToolProtocolError
    system = build_system(configure_actor(900))
    rt, http, waits = setup([fake.count(), stream(name, args)])
    with request_scope('assessment', POSITION, 1):
        if name == 'stop':
            with pytest.raises(ToolProtocolError, match='unknown function'):
                rt.backend(POSITION).backend.chat('rsi/target', system, 'u')
        else:  # The unchanged dry-turn path for an empty program.
            assert json.loads(rt.backend(POSITION).backend.chat('rsi/target', system, 'u')) == dict(program=args)

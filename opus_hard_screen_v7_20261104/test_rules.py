import json
import sqlite3
import time
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, campaign, cpa_refusal
from .test_screen import ScreenFixtureRuntime, jsonl
from opus_git_stagger_v1_20261103 import verifier_cap
from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
from model_providers_v2.http import Broken


# ---- CPA's own refusals: waited out and sent again; every other ambiguous reply stays unknown ----------

# The replies CPA gave opus-hard-screen2 (CPA_PROXY_EVIDENCE_20261104.txt): one forwarded and cut upstream, three refused.
REFUSAL = ('auth_unavailable: no auth available (providers=codex, model=gpt-6-luna; last upstream error: '
           'upstream connect error or disconnect/reset before headers. reset reason: connection termination)')
UPSTREAM = 'upstream connect error or disconnect/reset before headers. reset reason: connection termination'


def cpa_reply(message=REFUSAL, retry_after='59', elapsed=.009, status=503):
    from model_providers_v2.http import Reply
    headers = {'content-type': 'application/json'} | ({'retry-after': retry_after} if retry_after is not None else {})
    return Reply(status=status, headers=headers, text=None, elapsed=elapsed,
                 body=dict(error=dict(message=message, type='server_error', code='internal_server_error')))


class LunaStream:
    status = 200

    def events(self):
        yield dict(type='response.created', response=dict(id='resp_fake'))
        yield dict(type='response.completed', response=dict(
            id='resp_fake', model='gpt-6-luna', status='completed',
            output=[dict(type='message', role='assistant', content=[dict(type='output_text', text='ok')])],
            usage=dict(input_tokens=100, output_tokens=20, input_tokens_details=dict(cached_tokens=0),
                       output_tokens_details=dict(reasoning_tokens=2))))

    def interrupt(self):
        pass

    def close(self):
        pass


class Scripted:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def call(self, *args, **kwargs):
        self.calls += 1
        return self.replies.pop(0)


class Clock:
    def __init__(self):
        self.now, self.slept = 1_000_000., []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def luna(tmp_path):
    def make(replies, *, seconds=3600, guard=lambda: None):
        clock, http = Clock(), Scripted(replies)
        client = cpa_refusal.Luna(run_id='offline-cpa', line='opus', budget_usd=2, max_requests=20,
                                  max_tokens=30_000_000, max_seconds=seconds, ledger_path=tmp_path/'luna.sqlite',
                                  profile=p.ROOT/'opus_transfer_hybrid_20261102/luna-cpa.toml', http=http,
                                  clock=clock, sleep=clock.sleep, guard=guard, refusals=tmp_path/'CPA_REFUSALS.jsonl')
        return client, http, clock
    return make


def luna_rows(tmp_path):
    with sqlite3.connect(tmp_path/'luna.sqlite') as db:
        return [(state, tokens, usd, json.loads(receipt)) for state, tokens, usd, receipt in
                db.execute('SELECT state,actual_tokens,estimated_usd,receipt FROM calls ORDER BY rowid')]


def ask(client):
    return client.generate(system='s', items=[dict(role='user', content='hi')])


def test_a_cpa_refusal_is_booked_rejected_and_sent_again_after_retry_after(tmp_path, luna):
    client, http, clock = luna([cpa_reply(retry_after='59'), cpa_reply(retry_after='57'), LunaStream()])
    assert ask(client).text == 'ok' and http.calls == 3 and sum(clock.slept) == 60+58
    rows = luna_rows(tmp_path)
    assert [r[0] for r in rows] == ['rejected', 'rejected', 'known']
    assert all(r[1] == 0 and r[2] == 0 and r[3]['failure_type'] == 'CPARefused' and r[3]['provably_not_sent']
               for r in rows[:2])
    log = jsonl(tmp_path/'CPA_REFUSALS.jsonl')
    assert [(x['attempt'], x['retry_after'], x['wait_seconds'], x['final']) for x in log] == [(1, 59, 60, False),
                                                                                           (2, 57, 58, False)]
    assert [x['request_id'] for x in log] == [r[3]['request_id'] for r in rows[:2]]


@pytest.mark.parametrize('reply', [
    cpa_reply(UPSTREAM, retry_after=None, elapsed=64.4),   # forwarded and cut upstream (opus-hard-screen2)
    cpa_reply(retry_after=None), cpa_reply(elapsed=6.), cpa_reply(retry_after='soon'), cpa_reply(retry_after='0'),
    cpa_reply(status=502), cpa_reply(UPSTREAM)])
def test_every_other_ambiguous_reply_stays_unknown_and_is_never_resent(tmp_path, luna, reply):
    client, http, clock = luna([reply, LunaStream()])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'unknown' and http.calls == 1 and not clock.slept
    assert [r[0] for r in luna_rows(tmp_path)] == ['unknown'] and not (tmp_path/'CPA_REFUSALS.jsonl').exists()
    assert cpa_refusal.lost(caught.value) == caught.value.request_id


def test_a_long_retry_after_is_a_known_refusal_that_is_not_waited_out(tmp_path, luna):
    client, http, clock = luna([cpa_reply(retry_after=str(p.CPA_RETRY_AFTER_MAX+1)), LunaStream()])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and http.calls == 1 and not clock.slept
    assert [r[0] for r in luna_rows(tmp_path)] == ['rejected'] and cpa_refusal.lost(caught.value) is None
    log = jsonl(tmp_path/'CPA_REFUSALS.jsonl')
    assert len(log) == 1 and log[0]['final'] is True and log[0]['wait_seconds'] == 0


def test_refusals_end_known_after_the_last_attempt(tmp_path, luna):
    n = p.CPA_REFUSALS_PER_REQUEST+1
    client, http, clock = luna([cpa_reply() for _ in range(n)])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and http.calls == n
    assert [r[0] for r in luna_rows(tmp_path)] == ['rejected']*n
    log = jsonl(tmp_path/'CPA_REFUSALS.jsonl')
    assert len(log) == n and log[-1]['final'] and log[-1]['wait_seconds'] == 0 and not any(x['final'] for x in log[:-1])


def test_a_wait_past_the_run_deadline_ends_without_another_attempt(tmp_path, luna):
    client, http, clock = luna([cpa_reply(retry_after='59'), LunaStream()], seconds=30)
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and http.calls == 1 and not clock.slept
    assert jsonl(tmp_path/'CPA_REFUSALS.jsonl')[0]['final'] is True


def test_a_stop_during_the_wait_ends_it_before_another_attempt(tmp_path, luna):
    class Stop(Exception):
        pass
    start = []

    def guard():
        if start and clock.now-start[0] > 5:
            raise Stop()
    client, http, clock = luna([cpa_reply(), LunaStream()], guard=guard)
    start.append(clock.now)
    with pytest.raises(Stop):
        ask(client)
    assert http.calls == 1 and 5 < sum(clock.slept) <= 7 and [r[0] for r in luna_rows(tmp_path)] == ['rejected']


def test_clients_wait_out_refusals_and_cap_the_verifier_on_the_opus_line(tmp_path):
    paths = dict(luna=tmp_path/'luna.sqlite', haiku=tmp_path/'haiku.sqlite')
    luna, haiku, combined = cpa_refusal.create_clients(tmp_path/'transport', run_id='offline-line', limits=p.LIMITS,
                                                       deadline=time.time()+60, ledger_paths=paths)
    assert type(luna) is cpa_refusal.Luna and luna.refusals == tmp_path/'transport/CPA_REFUSALS.jsonl'
    assert type(luna.http) is cpa_refusal.RefusalAwareHTTP and luna.http.inner is None
    assert luna.http.streams == tmp_path/'transport/LUNA_STREAMS.jsonl'
    assert type(haiku) is verifier_cap.Client and haiku.record == tmp_path/'transport/CAP_TRUNCATIONS.jsonl'
    assert set(combined.paths) == {'luna', 'haiku'}
    for path in paths.values():
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT line,cash_limit FROM runs WHERE id='offline-line'").fetchall() == [('opus', 20.)]


# ---- an unknown Luna request ends only the position it was sent for ----------------------------------

def actor_losing(rt, lost=(), stray=None):
    """Each position books one Luna request; a lost position's stays unknown and its Actor fails with it."""
    def actor(row):
        rid = row['id']+'-luna-1'
        if row['id'] in lost:
            rt.insert(rid, 'unknown', dict(position=row['id'], provider='luna'))
            raise CPAError('unknown', rid)
        if stray and row['id'] == stray[0]:
            rt.insert(rid+'-stray', 'unknown', stray[1], provider=stray[2])
        rt.insert(rid, 'known', dict(position=row['id']))
    return actor


def run(rt, actor, rows, graded):
    return campaign.run(rt, images={}, actor=actor, lock=lambda *a: dict(scores_read=False),
                        grade=lambda rt_, row, positions: graded.append(row['id']), stagger=.01, rows=rows)


def test_an_unknown_luna_request_ends_only_its_own_position(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); graded = []
    rows = p.positions()[:8]; lost = ['make-mips-interpreter-1', 'path-tracing-2']
    try:
        result = run(rt, actor_losing(rt, lost), rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i not in lost], interrupted_known=[], interrupted_unknown=lost)
        assert campaign.accounted(result, rows) and not rt.stop.is_set() and sorted(graded) == sorted(set(ids)-set(lost))
        for position in lost:
            record = p.read(tmp_path/'positions'/position/'INTERRUPTED_UNKNOWN.json')
            assert record['request_id'] == position+'-luna-1' and record['scored'] is False and record['replay_prohibited']
        checks = [e for e in jsonl(tmp_path/'LIFECYCLE.jsonl') if e['kind'] == 'position_return_check']
        assert len(checks) == 8 and all(e['sibling_pending_allowed'] for e in checks)
        assert {e['position']: e['lost'] for e in checks if e['lost']} == {x: x+'-luna-1' for x in lost}
        assert [e['request_id'] for e in jsonl(tmp_path/'SCHEDULE.jsonl') if e['kind'] == 'position_unknown'] == \
            [x+'-luna-1' for x in lost]
    finally:
        rt.close()


def test_a_third_unknown_position_stops_the_run(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); graded = []
    lost = [r['id'] for r in p.positions()[:3]]
    try:
        with pytest.raises(RuntimeError, match='third position'):
            run(rt, actor_losing(rt, lost), p.positions(), graded)
        assert rt.stop.is_set() and len(list(tmp_path.glob('positions/*/INTERRUPTED_UNKNOWN.json'))) == 2
    finally:
        rt.close()


@pytest.mark.parametrize('stray', [
    (dict(provider='luna'), 'luna'),                                    # an unknown that names no position
    (dict(position='path-tracing-1', provider='haiku'), 'haiku'),        # a Verifier unknown
    (dict(position='path-tracing-1', provider='luna'), 'luna')])         # the position's own, while its Actor ended
def test_any_other_unknown_still_stops_the_run(tmp_path, stray):
    rt = ScreenFixtureRuntime(tmp_path); graded = []
    try:
        with pytest.raises(RuntimeError, match='Unknown or missing usage retained'):
            run(rt, actor_losing(rt, stray=('path-tracing-1',)+stray), p.positions()[:4], graded)
        assert rt.stop.is_set() and 'path-tracing-1' not in graded
    finally:
        rt.close()


def test_lost_names_only_an_unknown_luna_request_through_wrapping():
    def wrapped(inner):
        try:
            raise inner
        except CPAError:
            try:
                raise RuntimeError('framework wrapper')
            except RuntimeError as outer:
                return outer
    assert cpa_refusal.lost(CPAError('unknown', 'r1')) == 'r1' and cpa_refusal.lost(wrapped(CPAError('unknown', 'r2'))) == 'r2'
    assert cpa_refusal.lost(CPAError('not_sent', 'r3')) is None and cpa_refusal.lost(RuntimeError('x')) is None
    assert cpa_refusal.lost(verifier_cap.CapTruncation('r4', ['r4'])) is None and cpa_refusal.lost(CPAError('unknown')) is None


def test_plan_states_both_rules_and_keeps_the_screen_unchanged():
    plan = p.plan()
    assert plan['run_id'] == 'opus-hard-screen7' and plan['follows']['run_id'] == 'opus-hard-screen5'
    assert plan['observation_trim']['keep_chars'] == 20000 and 'never sent' in plan['input_bound']['rule']
    assert plan['luna_recovery']['per_position'] == 1 and plan['actor_stop']['tool'] == 'stop'
    assert plan['technical_gate']['generation_cap'] == 6 and '放宽吧' in plan['authorization']
    assert plan['luna_stall']['seconds'] == 300 and 'incomplete' in plan['luna_incomplete']['rule']
    assert plan['cpa_local_refusal']['message_prefix'] == 'auth_unavailable: no auth available'
    assert plan['cpa_local_refusal']['attempts_max'] == 11 and plan['luna_unknown']['positions_max'] == 2
    v2 = json.loads((p.ROOT/'opus_hard_screen_v2_20261104/PLAN.json').read_text())
    for key in ('positions', 'tasks', 'limits', 'work_seconds', 'cleanup_seconds', 'verifier_cap', 'vm'):
        assert plan[key] == v2[key], key
    assert '加两条再重跑' in plan['authorization'] and '做 v4 再重跑' in plan['authorization'] and '一二层' in plan['authorization']


# ---- v4: a known-incomplete reply ends only its own position; a stall ends a request after 300 s --------

def test_a_known_incomplete_reply_ends_only_its_own_position(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); graded = []
    rows = p.positions()[:8]

    def actor(row):
        rid = row['id']+'-luna-1'
        rt.insert(rid, 'known', dict(position=row['id']))
        if row['id'] == 'path-tracing-1':
            raise KnownIncompleteAssessment(rid, row['id'])
    try:
        result = run(rt, actor, rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i != 'path-tracing-1'], interrupted_known=['path-tracing-1'],
                              interrupted_unknown=[])
        assert campaign.accounted(result, rows) and not rt.stop.is_set() and 'path-tracing-1' not in graded
        record = p.read(tmp_path/'positions/path-tracing-1/INTERRUPTED_KNOWN.json')
        assert record['request_ids'] == ['path-tracing-1-luna-1'] and 'incomplete' in record['reason']
        assert [e['request_id'] for e in jsonl(tmp_path/'SCHEDULE.jsonl') if e['kind'] == 'position_incomplete'] == \
            ['path-tracing-1-luna-1']
    finally:
        rt.close()


def test_incomplete_names_only_a_known_incomplete_reply():
    assert cpa_refusal.incomplete(KnownIncompleteAssessment('r1', 'path-tracing-1')) == 'r1'
    assert cpa_refusal.incomplete(CPAError('unknown', 'r2')) is None and cpa_refusal.lost(KnownIncompleteAssessment('r3', 'x')) is None


class Recording(Scripted):
    def __init__(self, replies):
        super().__init__(replies); self.timeouts = []

    def call(self, *args, **kwargs):
        self.timeouts.append(kwargs['timeout'])
        reply = super().call(*args, **kwargs)
        if isinstance(reply, BaseException):
            raise reply
        return reply


def streams_log(tmp_path):
    return jsonl(tmp_path/'LUNA_STREAMS.jsonl')


@pytest.fixture
def timed(tmp_path, luna):
    def make(replies, **kwargs):
        client, http, clock = luna([], **kwargs)
        http = Recording(replies)
        client.http = cpa_refusal.RefusalAwareHTTP(client.profile, http, streams=tmp_path/'LUNA_STREAMS.jsonl', clock=clock)
        return client, http, clock
    return make


@pytest.mark.parametrize('seconds,bound', [(3600, p.CPA_STALL_SECONDS), (100, 100)])
def test_every_wait_for_bytes_is_bounded_by_the_stall_limit(tmp_path, timed, seconds, bound):
    client, http, clock = timed([LunaStream()], seconds=seconds)
    assert ask(client).text == 'ok' and http.timeouts == [bound]
    log = streams_log(tmp_path)
    assert len(log) == 1 and log[0]['outcome'] == 'response.completed' and log[0]['events'] == 2
    assert log[0]['error'] is None and log[0]['header_seconds'] == 0 and log[0]['max_gap_seconds'] == 0


def test_a_stall_before_the_headers_ends_the_request_unknown(tmp_path, timed):
    client, http, clock = timed([Broken('TimeoutError: timed out')])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'unknown' and cpa_refusal.lost(caught.value) == caught.value.request_id
    assert [r[0] for r in luna_rows(tmp_path)] == ['unknown'] and http.calls == 1
    log = streams_log(tmp_path)
    assert len(log) == 1 and log[0]['outcome'] == 'no_reply' and log[0]['error'] == 'Broken'


class SilentStream(LunaStream):
    """Starts, then the socket read times out (no byte for the stall limit)."""
    def events(self):
        yield dict(type='response.created', response=dict(id='resp_fake'))
        raise Broken('stream read failed: TimeoutError: timed out')


class KeepaliveStream(LunaStream):
    """Starts, then sends nothing but keepalives, 100 s apart."""
    def __init__(self, clock):
        self.clock = clock

    def events(self):
        yield dict(type='response.created', response=dict(id='resp_fake'))
        for _ in range(10):
            self.clock.now += 100
            yield dict(type='keepalive')


def test_a_silent_or_keepalive_only_stream_ends_unknown_and_is_never_resent(tmp_path, timed):
    client, http, clock = timed([SilentStream()])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'unknown' and http.calls == 1
    client, http, clock = timed([])
    http.replies.append(KeepaliveStream(clock))
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'unknown' and http.calls == 1
    log = streams_log(tmp_path)
    assert [(x['outcome'], x['error'], x['events']) for x in log] == [('response.created', 'Broken', 1),
                                                                      ('response.created', 'Broken', 1)]
    assert log[1]['max_gap_seconds'] == 100 and [r[0] for r in luna_rows(tmp_path)] == ['unknown', 'unknown']


# ---- v6: an action-less incomplete reply gets one corrective turn; an Actor may stop honestly ----------

import copy as _copy
import threading
from rsi_share_v33 import lanes
from rsi_share_v33.client import ROUTE
from opus_transfer_live_20261102.mechanism import CURRENT
from model_providers_v2 import responses
from model_providers_v2.native_tools import definitions
from .test_screen import ScreenFixtureRuntime as _ScreenRuntime, OwnDrainBackend, tracked, grade_fixture, IMAGES

ACTOR_ROUTE = dict(lane='path-tracing-1', phase='assessment', position='path-tracing-1', framework_role='target')
LOOP = [dict(type='reasoning', id='rs_%d' % i, encrypted_content='opaque', summary=[]) for i in range(3)] + \
    [dict(type='message', role='assistant', content=[dict(type='output_text', text='Not ready yet.')])]


def call(name, arguments, call_id='call_1'):
    return dict(type='function_call', name=name, call_id=call_id, arguments=json.dumps(arguments), status='completed')


class ReplyStream(LunaStream):
    """A finished reply with the given output; 'incomplete' (max_messages) when asked."""
    def __init__(self, output, incomplete=False):
        self.output, self.incomplete = output, incomplete

    def events(self):
        yield dict(type='response.created', response=dict(id='resp_fake'))
        status = 'incomplete' if self.incomplete else 'completed'
        yield dict(type='response.'+status, response=dict(
            id='resp_fake', model='gpt-6-luna', status=status,
            incomplete_details=dict(reason='max_messages') if self.incomplete else None, output=_copy.deepcopy(self.output),
            usage=dict(input_tokens=100, output_tokens=20, input_tokens_details=dict(cached_tokens=0),
                       output_tokens_details=dict(reasoning_tokens=2))))


class Bodies(Scripted):
    def __init__(self, replies):
        super().__init__(replies); self.bodies = []

    def call(self, *args, **kwargs):
        self.bodies.append(_copy.deepcopy(args[2]))
        return super().call(*args, **kwargs)


@pytest.fixture
def actor(tmp_path):
    made = []

    def make(replies, route=ACTOR_ROUTE):
        clock, http = Clock(), Bodies(replies)
        client = cpa_refusal.Luna(run_id='offline-cpa', line='opus', budget_usd=2, max_requests=20,
                                  max_tokens=30_000_000, max_seconds=3600, ledger_path=tmp_path/'luna.sqlite',
                                  profile=p.ROOT/'opus_transfer_hybrid_20261102/luna-cpa.toml', http=http,
                                  output=tmp_path/'luna', clock=clock, sleep=clock.sleep,
                                  recoveries=tmp_path/'LUNA_RECOVERIES.jsonl', stops=tmp_path/'ACTOR_STOPS.jsonl')
        made.append(ROUTE.set(dict(route)))
        return client, http
    yield make
    for token in reversed(made):
        ROUTE.reset(token)


def act(client, tools=None):
    return client.generate(system='s', items=[responses.message('user', 'observation')],
                           tools=definitions('actor') if tools is None else tools)


def test_actor_turns_offer_stop_and_other_turns_do_not(tmp_path, actor):
    client, http = actor([ReplyStream([call('program', dict(lang='bash', code='true'))])])
    act(client)
    assert [t['name'] for t in http.bodies[0]['tools']] == ['program', 'done', 'stop']
    assert http.bodies[0]['tools'][-1]['description'] == p.STOP_DESCRIPTION
    client, http = actor([ReplyStream([call('program', dict(lang='bash', code='true'))])],
                         route=dict(ACTOR_ROUTE, framework_role='verifier'))
    act(client)
    assert [t['name'] for t in http.bodies[0]['tools']] == ['program', 'done']
    client, http = actor([LunaStream()])
    client.generate(system='s', items=[responses.message('user', 'summarize')])
    assert 'tools' not in http.bodies[0]


def test_a_stop_call_is_recorded_and_raised_never_executed(tmp_path, actor):
    client, http = actor([ReplyStream([call('stop', dict(reason='The similarity threshold remains unmet.'))])])
    with pytest.raises(cpa_refusal.ActorStop) as caught:
        act(client)
    assert caught.value.reason == 'The similarity threshold remains unmet.' and caught.value.position == 'path-tracing-1'
    assert cpa_refusal.stopped(caught.value) is caught.value and http.calls == 1
    log = jsonl(tmp_path/'ACTOR_STOPS.jsonl')
    assert len(log) == 1 and log[0]['executed'] is False and log[0]['request_id'] == caught.value.request_id
    assert [r[0] for r in luna_rows(tmp_path)] == ['known']


def test_an_action_less_incomplete_reply_gets_one_corrective_turn_per_position(tmp_path, actor):
    client, http = actor([ReplyStream(LOOP, incomplete=True), ReplyStream([call('program', dict(lang='bash', code='ls'))])])
    result = act(client)
    assert [o['name'] for o in result.output if o['type'] == 'function_call'] == ['program'] and http.calls == 2
    assert http.bodies[1]['input'][-1] == responses.message('user', p.RECOVERY_NOTE)
    assert http.bodies[1]['input'][:-1] == http.bodies[0]['input'] and http.bodies[1]['tools'] == http.bodies[0]['tools']
    log = jsonl(tmp_path/'LUNA_RECOVERIES.jsonl')
    assert len(log) == 1 and log[0]['items'] == {'reasoning': 3, 'message': 1} and log[0]['position'] == 'path-tracing-1'
    assert [r[0] for r in luna_rows(tmp_path)] == ['known', 'known']
    http.replies.append(ReplyStream(LOOP, incomplete=True))
    with pytest.raises(KnownIncompleteAssessment):
        act(client)
    assert http.calls == 3 and len(jsonl(tmp_path/'LUNA_RECOVERIES.jsonl')) == 1


def test_an_incomplete_reply_that_called_a_tool_is_not_recovered(tmp_path, actor):
    client, http = actor([ReplyStream([call('program', dict(lang='bash', code='ls'))], incomplete=True)])
    with pytest.raises(KnownIncompleteAssessment):
        act(client)
    assert http.calls == 1 and not (tmp_path/'LUNA_RECOVERIES.jsonl').exists()


class StopBackend(OwnDrainBackend):
    def chat(self, **kwargs):
        if kwargs['model'] != 'rsi/verifier' and self.position in self.runtime.stopping:
            CURRENT.get().inject(kwargs['user'])   # the request went out as usual; its reply was a stop call
            raise cpa_refusal.ActorStop(self.position+'-stop', self.position, 'The threshold remains unmet.')
        return super().chat(**kwargs)


class StopRuntime(_ScreenRuntime):
    def __init__(self, root):
        super().__init__(root); self.stopping = {'path-tracing-1'}

    def backend(self, position):
        b = StopBackend(self, position)
        with self.mutex: self.backends.append(b); self.position_backends[position] = b
        lane = lanes.Lane(position, b.chat); lane.backend = b; lane.fatal = threading.Event(); return lane


def test_a_stopped_actor_is_locked_and_graded_as_is(tmp_path):
    from llm.client import install_transport
    rt = StopRuntime(tmp_path); positions, _ = tracked(rt); observed = []
    rows = p.positions()[:4]
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=positions, grade=grade_fixture(tmp_path, observed), stagger=.01,
                              rows=rows)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=ids, interrupted_known=[], interrupted_unknown=[]) and not rt.stop.is_set()
        assert 'path-tracing-1' in observed
        saved = p.read(tmp_path/'positions/path-tracing-1/actor/result.json')
        assert saved['status'] == 'stopped' and saved['stop_request'] == 'path-tracing-1-stop'
        lock = p.read(tmp_path/'positions/path-tracing-1/PUBLIC_LOCK.json')
        assert lock['outcome'] == dict(state='actor_ended', actor_status='stopped', stop_request='path-tracing-1-stop')
    finally:
        rt.close(); install_transport(None)


# ---- v7: oversized observations are trimmed only when a request would not fit; a request still too large ends only its position

def big_history(text):
    return [responses.message('user', 'TASK: build it.'),
            dict(type='function_call', name='program', call_id='c1', arguments=json.dumps(dict(lang='bash', code='make'))),
            dict(type='function_call_output', call_id='c1', output=text)]


def test_an_oversized_observation_is_trimmed_only_when_the_request_would_not_fit(tmp_path, actor):
    keep = p.OBSERVATION_KEEP_CHARS
    client, http = actor([ReplyStream([call('program', dict(lang='bash', code='true'))]),
                          ReplyStream([call('program', dict(lang='bash', code='true'))])])
    client.trims = tmp_path/'OBSERVATION_TRIMS.jsonl'
    small = 'ok\n'*1000
    client.generate(system='s', items=big_history(small), tools=definitions('actor'))
    assert http.bodies[0]['input'][2]['output'] == small and not client.trims.exists()
    huge = 'A'*30000+'X'*600000+'Z'*30000
    client.generate(system='s', items=big_history(huge), tools=definitions('actor'))
    sent = http.bodies[1]['input'][2]['output']
    assert sent.startswith('A'*keep) and sent.endswith('Z'*keep) and 'X' not in sent
    assert p.OBSERVATION_NOTE.format(omitted=len(huge)-2*keep) in sent
    assert http.bodies[1]['input'][:2] == big_history(huge)[:2]
    log = jsonl(tmp_path/'OBSERVATION_TRIMS.jsonl')
    assert len(log) == 1 and log[0]['trims'] == [dict(index=2, kind='function_call_output', original_chars=len(huge),
                                                      omitted_chars=len(huge)-2*keep)]
    assert log[0]['bound_before'] > log[0]['cap'] >= log[0]['bound_after'] and log[0]['position'] == 'path-tracing-1'


def test_a_request_too_large_even_after_trimming_is_never_sent(tmp_path, actor):
    client, http = actor([ReplyStream([call('program', dict(lang='bash', code='true'))])])
    with pytest.raises(CPAError) as caught:
        client.generate(system='S'*300000, items=big_history('ok'), tools=definitions('actor'))
    assert caught.value.outcome == 'local_input_bound_exceeded' and cpa_refusal.too_large(caught.value)
    assert http.calls == 0 and luna_rows(tmp_path) == [] and cpa_refusal.lost(caught.value) is None
    assert not cpa_refusal.too_large(CPAError('unknown', 'r1')) and not cpa_refusal.too_large(RuntimeError('x'))


def test_a_request_too_large_to_send_ends_only_its_own_position(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); graded = []
    rows = p.positions()[:8]

    def actor(row):
        rt.insert(row['id']+'-luna-1', 'known', dict(position=row['id']))
        if row['id'] == 'make-mips-interpreter-1':
            raise CPAError('local_input_bound_exceeded')
    try:
        result = run(rt, actor, rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i != 'make-mips-interpreter-1'],
                              interrupted_known=['make-mips-interpreter-1'], interrupted_unknown=[])
        assert campaign.accounted(result, rows) and not rt.stop.is_set() and 'make-mips-interpreter-1' not in graded
        record = p.read(tmp_path/'positions/make-mips-interpreter-1/INTERRUPTED_KNOWN.json')
        assert record['request_ids'] == [] and 'never sent' in record['reason']
        assert [e['position'] for e in jsonl(tmp_path/'SCHEDULE.jsonl') if e['kind'] == 'position_input_bound'] == \
            ['make-mips-interpreter-1']
    finally:
        rt.close()

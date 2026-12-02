import io
import json
import sqlite3
import threading
import time
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, verifier_cap, mechanism, campaign, runner, analyze, runtime as stagger_runtime
from opus_static_value_20261102.test_lifecycle import FixtureRuntime, FixtureFactory, FixtureVM, fixture_archive
from opus_transfer_live_20261102.mechanism import CURRENT, Board, Delivery
from rsiagent_return_v3.records import claim, event
from rsiagent_return_v3.tests.test_adapters import Trace
from rsi_share_v33 import lanes
from llm.client import install_transport


def jsonl(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# ---- plan ---------------------------------------------------------------------------------

def test_plan_three_blocks_each_arm_once_per_start_slot_and_caps_cover_reservations():
    blocks = p.blocks()
    rows = p.positions()
    assert len(blocks) == 3 and len(rows) == 12 and len({r['id'] for r in rows}) == 12
    for b in blocks:
        source, *receivers = b['rows']
        assert source['arm'] == 'source' and source['start_after'] == 0 and source['task'] == p.SOURCE_TASK
        assert sorted(r['arm'] for r in receivers) == ['L', 'N', 'O'] and all(r['task'] == p.TASK for r in receivers)
        assert [r['start_after'] for r in receivers] == [240, 260, 280]
    for slot in range(1, 4):
        assert sorted(b['rows'][slot]['arm'] for b in blocks) == ['L', 'N', 'O']
    haiku_risk = 1.0+p.VERIFIER_OUTPUT_CAP*2.5/1e6
    assert p.LIMITS['budget_usd'] >= 4*(haiku_risk+.306)+.306+3
    assert p.LIMITS['max_tokens'] >= 4*(1_000_000+p.VERIFIER_OUTPUT_CAP+1_178_000)+1_178_000+25_000_000
    assert p.VERIFIER_OUTPUT_CAP >= 4*7763 and p.CAP_RESAMPLES == 2
    plan = p.plan()
    json.dumps(plan)
    assert plan['primary']['comparison'] == 'L vs O' and plan['no_automatic_additions']
    exclusions = json.dumps(p.read(p.ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json'))
    assert p.TASK not in exclusions and p.SOURCE_TASK not in exclusions
    assert not p.OUTPUT.exists()


# ---- provider-ended cap truncation --------------------------------------------------------

def sse(events):
    return ''.join('data: '+json.dumps(e)+'\n\n' for e in events).encode()


def start(mid):
    return [dict(type='message_start', message=dict(id=mid, model='claude-haiku-5-5', type='message', role='assistant',
                                                    content=[], usage=dict(input_tokens=32782))),
            dict(type='content_block_start', index=0, content_block=dict(type='thinking', thinking='', signature='')),
            dict(type='content_block_delta', index=0, delta=dict(type='signature_delta', signature='sig')),
            dict(type='content_block_stop', index=0)]


def cap_events(*, stop='max_tokens', close_tool=False, end=True, usage=True):
    ev = start('msg_cap')+[
        dict(type='content_block_start', index=1, content_block=dict(type='tool_use', id='toolu_cap', name='program', input={})),
        dict(type='content_block_delta', index=1, delta=dict(type='input_json_delta', partial_json='{"lang": "verifier-report"')),
        dict(type='ping')]
    if close_tool:
        ev.append(dict(type='content_block_stop', index=1))
    delta = dict(type='message_delta', delta=dict(stop_reason=stop))
    if usage:
        delta['usage'] = dict(input_tokens=32782, output_tokens=p.VERIFIER_OUTPUT_CAP,
                              cache_read_input_tokens=0, cache_creation_input_tokens=0)
    ev.append(delta)
    if end:
        ev.append(dict(type='message_stop'))
    return ev


def tool_events(args):
    return start('msg_ok')+[
        dict(type='content_block_start', index=1, content_block=dict(type='tool_use', id='toolu_ok', name='program', input={})),
        dict(type='content_block_delta', index=1, delta=dict(type='input_json_delta', partial_json=json.dumps(args))),
        dict(type='content_block_stop', index=1),
        dict(type='message_delta', delta=dict(stop_reason='tool_use'),
             usage=dict(input_tokens=32782, output_tokens=500, cache_read_input_tokens=0, cache_creation_input_tokens=0)),
        dict(type='message_stop')]


class Response(io.BytesIO):
    status = 200

    def __init__(self, raw, rid):
        super().__init__(raw)
        self.headers = {'request-id': rid}


class Opener:
    def __init__(self, replies):
        self.replies, self.bodies = list(replies), []

    def open(self, request, **kwargs):
        if request.full_url.endswith('count_tokens'):
            return Response(b'{"input_tokens":10}', 'req_count')
        self.bodies.append(json.loads(request.data))
        return Response(sse(self.replies.pop(0)), 'req_'+str(len(self.bodies)))


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    import claude_platform_v2.client as shared
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'FAKE_KEY_TEST_ONLY')
    monkeypatch.setattr(shared, 'assemble', shared.assemble)  # restored after the test

    def make(replies):
        client = shared.ClaudeClient(run_id='offline-cap', line='opus', budget_usd=6, max_requests=8, max_tokens=8_000_000,
                                     max_seconds=100, config=p.ROOT/'opus_transfer_hybrid_20261102/haiku-5-5.toml',
                                     ledger_path=tmp_path/'ledger.sqlite', opener=Opener(replies))
        return verifier_cap.adopt(client, tmp_path/'CAP_TRUNCATIONS.jsonl')
    return make


def ledger_rows(tmp_path):
    with sqlite3.connect(tmp_path/'ledger.sqlite') as db:
        return db.execute("SELECT state,actual_tokens FROM calls WHERE operation='/messages' ORDER BY rowid").fetchall()


def test_only_the_provider_ended_cap_case_becomes_a_message():
    from claude_platform_v1.client import _events, assemble
    events = lambda raw: list(_events(io.BytesIO(raw), float('inf'), lambda: 0))
    message = verifier_cap.provider_cap_end(events(sse(cap_events())))
    assert message['stop_reason'] == 'max_tokens' and message['content'] == [] and message['cap_truncated_block'] == 'tool_use'
    assert message['usage']['output_tokens'] == p.VERIFIER_OUTPUT_CAP
    for case in (dict(stop='end_turn'), dict(end=False), dict(usage=False), dict(close_tool=True)):
        with pytest.raises(ValueError, match='Incomplete message lifecycle'):
            verifier_cap.provider_cap_end(events(sse(cap_events(**case))))
    wrapped = verifier_cap.cap_aware(assemble)
    assert wrapped(iter(events(sse(cap_events()))))['cap_truncated_block'] == 'tool_use'
    with pytest.raises(ValueError, match='Stream ended before message_stop'):
        wrapped(iter(events(sse(cap_events(end=False)))))
    with pytest.raises(json.JSONDecodeError):
        wrapped(iter(events(sse(cap_events(close_tool=True)))))


def test_cut_off_reply_is_booked_known_and_the_identical_request_resampled(tmp_path, make_client):
    client = make_client([cap_events(), tool_events(dict(lang='verifier-report', code='VERDICT: PASS'))])
    result = client.generate(messages=[dict(role='user', content='Synthetic verifier turn')],
                             max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert result.message['stop_reason'] == 'tool_use' and result.tool_calls[0]['id'] == 'toolu_ok'
    assert ledger_rows(tmp_path) == [('known', 32782+p.VERIFIER_OUTPUT_CAP), ('known', 32782+500)]
    bodies = client.opener.bodies
    assert len(bodies) == 2 and bodies[0] == bodies[1] and bodies[0]['max_tokens'] == p.VERIFIER_OUTPUT_CAP
    kinds = [e['kind'] for e in jsonl(tmp_path/'CAP_TRUNCATIONS.jsonl')]
    assert kinds == ['cap_truncation', 'cap_truncation_resampled']


def test_three_cut_off_replies_end_with_cap_truncation_all_known(tmp_path, make_client):
    from claude_platform_v1.client import ClaudeError
    client = make_client([cap_events()]*3)
    with pytest.raises(ClaudeError) as err:
        client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert isinstance(err.value, verifier_cap.CapTruncation) and err.value.outcome == 'known_cap_truncation'
    assert len(err.value.attempts) == 3 and err.value.request_id == err.value.attempts[-1]
    assert ledger_rows(tmp_path) == [('known', 32782+p.VERIFIER_OUTPUT_CAP)]*3
    assert [e['kind'] for e in jsonl(tmp_path/'CAP_TRUNCATIONS.jsonl')][-1] == 'cap_truncation_exhausted'


def test_a_stream_without_the_provider_end_stays_unknown_and_is_never_resent(tmp_path, make_client):
    from claude_platform_v1.client import ClaudeError
    client = make_client([cap_events(end=False), tool_events(dict(lang='bash', code='true'))])
    with pytest.raises(ClaudeError) as err:
        client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert err.value.outcome == 'unknown' and not isinstance(err.value, verifier_cap.CapTruncation)
    assert ledger_rows(tmp_path) == [('unknown', None)] and len(client.opener.bodies) == 1


def test_verifier_history_stays_append_only_after_a_resample(tmp_path, make_client):
    from opus_hybrid_calibration_20261102.transport import Haiku
    from core.verifier_runtime import agentic_verifier_system_for
    from claude_platform_v1.backend import request_scope
    client = make_client([cap_events(), tool_events(dict(lang='verifier-report', code='VERDICT: PASS\nSynthetic observation.'))])
    backend = Haiku(tmp_path/'haiku', client=client, run_id='offline-cap', lane='b1-L', budget_usd=6, max_requests=8,
                    max_tokens=8_000_000, max_seconds=100, output_cap=p.VERIFIER_OUTPUT_CAP)
    with request_scope('assessment', 'b1-L', 1):
        out = backend.chat('rsi/verifier', agentic_verifier_system_for('effect_isolated'), 'Check only supplied public evidence.')
    assert json.loads(out)['program']['lang'] == 'verifier-report'
    bodies = client.opener.bodies
    assert bodies[0] == bodies[1] and bodies[0]['max_tokens'] == p.VERIFIER_OUTPUT_CAP
    [state] = [json.loads(f.read_text()) for f in backend.private.glob('*.json')]
    assert [m['role'] for m in state['messages']] == ['user', 'assistant'] and not state['failed']
    assert state['messages'][0] == bodies[0]['messages'][0]
    assert state['messages'][1]['content'][-1]['id'] == 'toolu_ok'
    assert len(list((tmp_path/'haiku/requests').glob('*/OUTCOME.json'))) == 1


def test_cap_truncation_is_found_through_wrapping():
    try:
        try:
            raise verifier_cap.CapTruncation('rid', ['a', 'b', 'rid'])
        except Exception as inner:
            raise RuntimeError('framework wrapper') from inner
    except RuntimeError as outer:
        assert verifier_cap.cause(outer).attempts == ['a', 'b', 'rid']
    assert verifier_cap.cause(RuntimeError('other')) is None


def test_runtime_caps_every_position_verifier(monkeypatch):
    from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime
    lane = SimpleNamespace(backend=SimpleNamespace(verifier=SimpleNamespace(output_cap=128000)))
    monkeypatch.setattr(LiveRuntime, 'backend', lambda self, position: lane, raising=False)
    rt = object.__new__(stagger_runtime.Runtime)
    assert rt.backend('b1-L') is lane and lane.backend.verifier.output_cap == p.VERIFIER_OUTPUT_CAP


# ---- delivery -----------------------------------------------------------------------------

def test_L_gets_notes_as_published_O_only_after_source_end_N_never(tmp_path):
    board = Board(tmp_path/'board')
    board.append('Observed: sshd needed /run/sshd before start; service restart worked without systemd.', dict(checkpoint='fault_fix'))
    d = {arm: mechanism.StaggerDelivery(dict(id=arm, arm=arm), tmp_path/arm, board) for arm in 'LON'}
    first = {arm: d[arm].inject('turn') for arm in 'LON'}
    assert 'service restart' in first['L'] and first['O'] == first['N'] == 'turn'
    assert first['L'] == Delivery(dict(id='L', arm='L'), tmp_path/'parent', board).inject('turn')  # live2's wire
    board.append('Observed: a push can succeed while deployment fails; read hook output and fetch the page.', dict(checkpoint='fault_fix'))
    second = {arm: d[arm].inject('turn') for arm in 'LON'}
    assert 'hook output' in second['L'] and 'service restart' not in second['L'] and second['O'] == 'turn'
    board.finish()
    third = {arm: d[arm].inject('turn') for arm in 'LON'}
    assert third['L'] == 'turn' and third['N'] == 'turn'
    assert 'service restart' in third['O'] and 'hook output' in third['O']
    events = jsonl(tmp_path/'O'/'DELIVERY.jsonl')
    assert [e['note_ids'] for e in events] == [[], [], ['n1', 'n2']] and [e['source_ended'] for e in events] == [False, False, True]


def lock_files(root, arm, carried):
    folder = root/'positions'/('b1-'+arm)
    claim(folder/'PUBLIC_LOCK.json', dict(scores_read=False, public_artifacts={}))
    claim(folder/'PUBLIC_DELIVERY_LOCK.json', dict(note_ids_received=sorted({n for e in carried for n in e['note_ids']})))
    (folder/'DELIVERY.jsonl').write_text('\n'.join(json.dumps(dict(kind='actor_request', **e)) for e in carried))
    claim(folder/'candidate/BEFORE_GRADING.json', dict(fixture_only=True))


@pytest.mark.parametrize('arm,carried,refused', [
    ('O', [dict(note_ids=['n1'], source_ended=False)], 'O received a note before its source ended'),
    ('N', [dict(note_ids=['n1'], source_ended=True)], 'N may not receive notes'),
    ('O', [dict(note_ids=[], source_ended=False), dict(note_ids=['n1'], source_ended=True)], None)])
def test_lock_enforces_the_arm_delivery_rule(tmp_path, arm, carried, refused):
    lock_files(tmp_path, arm, carried)
    rt = SimpleNamespace(root=tmp_path, combined=None, run_id='offline')
    row = dict(id='b1-'+arm, arm=arm, block='b1')
    if refused:
        with pytest.raises(RuntimeError, match=refused):
            campaign.lock_position(rt, row, None)
    else:
        assert campaign.lock_position(rt, row, None)['scores_read'] is False


# ---- staggered blocks through the original framework loop (local replies) ------------------

class SourceVM(FixtureVM):
    def run_script(self, lang, code, **kwargs):
        if 'FAILSTEP' in code:
            return Trace(stdout='curl: (22) The requested URL returned error: 403 Forbidden', exit_code=22, secs=0, timed_out=False)
        return super().run_script(lang, code, **kwargs)


class BlockFactory(FixtureFactory):
    def create(self, image, **kwargs):
        vm = super().create(image, **kwargs)
        if self.position.endswith('-source'):
            vm.__class__ = SourceVM
        return vm


DONE = dict(done=dict(checks=[dict(desc='Public process witness', probe='ps -eo pid,comm | head -n 5 && echo PASS')]))


class BlockBackend:
    def __init__(self, rt, position):
        self.rt, self.position, self.counts = rt, position, {}
        self.fatal = threading.Event()

    def chat(self, **kwargs):
        role = 'verifier' if kwargs['model'] == 'rsi/verifier' else 'actor'
        n = self.counts.get(role, 0)+1; self.counts[role] = n
        rid = f'{self.position}-{role}-{n}'
        self.rt.insert(rid, 'pending')
        try:
            block, arm = self.position.split('-')
            if role == 'verifier':
                if self.position in self.rt.truncate:
                    raise verifier_cap.CapTruncation(rid, [rid+'-a', rid+'-b', rid])
                answer = dict(program=dict(lang='bash', code='printf independent')) if n == 1 else \
                    dict(program=dict(lang='verifier-report', code='VERDICT: PASS\nSynthetic public observation only.'))
                return json.dumps(answer)
            board = self.rt.boards[block]
            if arm == 'O' and n == 3 and not self.rt.wait(lambda: board.source_ended):
                raise AssertionError('Source never ended')
            user = CURRENT.get().inject(kwargs['user'])
            event(self.rt.root/'FIXTURE_WIRE.jsonl', 'local_request', position=self.position, ordinal=n, user=user, epoch=time.time())
            if arm == 'source':
                if n == 3 and not self.rt.wait(lambda: self.rt.second_requests.get(block, 0) == 3):
                    raise AssertionError('Receivers never reached their second request')
                steps = {1: dict(program=dict(lang='bash', code='FAILSTEP')), 2: dict(program=dict(lang='bash', code='printf fixed'))}
            else:
                if n == 2:
                    with self.rt.mutex:
                        self.rt.second_requests[block] = self.rt.second_requests.get(block, 0)+1
                steps = {1: dict(program=dict(lang='bash', code='printf receiver-one')),
                         2: dict(program=dict(lang='bash', code='printf receiver-two'))}
            return json.dumps(steps.get(n) or DONE)
        finally:
            self.rt.finish(rid, 'known')

    def drain(self, budget=0):
        with sqlite3.connect(self.rt.paths['luna']) as db:
            db.execute("UPDATE calls SET state='known' WHERE id='background-settlement' AND state='pending'")
            pending = db.execute("SELECT COUNT(*) FROM calls WHERE id LIKE ? AND state='pending'", (self.position+'-%',)).fetchone()[0]
        return pending == 0

    def request_drain(self):
        pass


class BlockRuntime(FixtureRuntime):
    def __init__(self, root):
        super().__init__(root)
        self.position_backends, self.boards, self.second_requests, self.truncate = {}, {}, {}, set()

    def wait(self, condition, seconds=10):
        end = time.time()+seconds
        while not condition():
            if time.time() > end:
                return False
            time.sleep(.01)
        return True

    def factory(self, position, **kwargs):
        f = BlockFactory(self, position)
        with self.mutex: self.factories.append(f)
        return f

    def backend(self, position):
        b = BlockBackend(self, position)
        with self.mutex: self.backends.append(b); self.position_backends[position] = b
        lane = lanes.Lane(position, b.chat); lane.backend = b; lane.fatal = b.fatal
        return lane


def fake_generate(block, calls):
    def generate(evidence):
        calls.append((block, evidence['trigger']['kind']))
        note = f'Observed in {block}: deployment returned 403 until web-root permissions were corrected.' \
            if evidence['trigger']['kind'] == 'fault_fix' else ''
        return json.dumps(dict(note=note)), dict(fake=True), f'fake-{block}-{len(calls)}'
    return generate


def small_blocks(n=2, offset=.5):
    out = []
    for b in p.blocks()[:n]:
        rows = [dict(r, start_after=0 if r['arm'] == 'source' else round(offset+(r['slot']-1)*.05, 2)) for r in b['rows']]
        out.append(dict(b, rows=rows))
    return out


def test_staggered_blocks_deliver_by_arm_and_a_cut_off_verifier_ends_only_its_position(tmp_path):
    rt = BlockRuntime(tmp_path); calls = []; graded = []
    rt.truncate = {'b2-N'}
    tasks = {p.TASK: dict(instruction='Run a public check.', actor_seconds=20, image='synthetic'),
             p.SOURCE_TASK: dict(instruction='Run a public source check.', actor_seconds=20, image='synthetic')}

    def positions(block):
        actor = mechanism.BlockPositions(rt, block, archive=fixture_archive, generate=fake_generate(block['id'], calls), tasks=tasks)
        rt.boards[block['id']] = actor.board
        return actor

    def grade(r, row, actor):
        assert p.read(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json')['scores_read'] is False
        claim(tmp_path/'positions'/row['id']/'SYNTHETIC_SCORE.json', dict(real_native_grade=False)); graded.append(row['id'])

    blocks = small_blocks()
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, positions=positions, grade=grade, blocks=blocks)
        ids = [r['id'] for b in blocks for r in b['rows']]
        assert result == dict(completed=[i for i in ids if i != 'b2-N'], interrupted_known=['b2-N'])
        assert campaign.accounted(result, [r for b in blocks for r in b['rows']]) and not rt.stop.is_set()
        assert sorted(graded) == sorted(i for i in ids if not i.endswith(('-source', 'b2-N')))
        record = p.read(tmp_path/'positions/b2-N/INTERRUPTED_KNOWN.json')
        assert record['scored'] is False and len(record['request_ids']) == 3
        assert not (tmp_path/'position_locks/b2-N').exists() and rt.resources.snapshot()['leases'] == []
        starts = {e['position']: e for e in jsonl(tmp_path/'SCHEDULE.jsonl') if e['kind'] == 'position_start'}
        for b in blocks:
            for r in b['rows'][1:]:
                assert starts[r['id']]['after_source'] >= r['start_after']
        wire = jsonl(tmp_path/'FIXTURE_WIRE.jsonl')
        for b in blocks:
            note = f'Observed in {b["id"]}:'
            other = f'Observed in {"b2" if b["id"] == "b1" else "b1"}:'
            L, O, N = (b['id']+'-'+a for a in 'LON')
            start = p.read(tmp_path/'positions'/L/'START.json')
            assert start['note_ids_published'] == ['n1'] and not start['source_ended']
            l_requests = [w for w in wire if w['position'] == L]
            assert note in l_requests[0]['user'] and sum(note in w['user'] for w in l_requests) == 1
            delivery = [e for e in jsonl(tmp_path/'positions'/O/'DELIVERY.jsonl') if e['kind'] == 'actor_request']
            assert all(e['source_ended'] for e in delivery if e['note_ids']) and delivery[-1]['note_ids'] == ['n1']
            assert not any(note in w['user'] for w in wire if w['position'] in (N, b['id']+'-source'))
            assert not any(other in w['user'] for w in wire if w['position'].startswith(b['id']))
            assert p.read(tmp_path/'blocks'/b['id']/'AUTO_NOTES.json')['notes'][0]['provenance']['checkpoint'] == 'fault_fix'
        assert sorted(calls) == sorted([('b1', 'fault_fix'), ('b1', 'source_end'), ('b2', 'fault_fix'), ('b2', 'source_end')])
        assert not any((tmp_path/'positions'/(b['id']+'-source')/'RESULT.json').exists() for b in blocks)
    finally:
        rt.close(); install_transport(None)


def test_any_other_position_failure_stops_the_run(tmp_path):
    rt = BlockRuntime(tmp_path)

    class Broken:
        board = Board(tmp_path/'unused')
        vms = {}
        def __call__(self, row):
            if row['arm'] == 'L':
                raise RuntimeError('Synthetic infrastructure failure')
            time.sleep(.05)
    try:
        with pytest.raises(RuntimeError, match='Synthetic infrastructure failure'):
            campaign.run(rt, positions=lambda block: Broken(), blocks=small_blocks(1, .05),
                         lock=lambda *a: dict(scores_read=False), grade=lambda *a: 1)
        assert rt.stop.is_set()
    finally:
        rt.close()


# ---- decision -----------------------------------------------------------------------------

def rows_for(L, O, N, rewards=None):
    rewards = rewards or {}
    out = []
    for i, block in enumerate(('b1', 'b2', 'b3')):
        for arm, values in (('L', L), ('O', O), ('N', N)):
            out.append(dict(block=block, arm=arm, tokens=values[i], reward=rewards.get((block, arm), 1)))
    return out


@pytest.mark.parametrize('L,O,rewards,passed,lower', [
    ([300_000]*3, [700_000]*3, {}, True, 3),
    ([600_000]*3, [700_000]*3, {}, False, 3),                       # L plus writer above 90% of O
    ([300_000]*3, [700_000]*3, {('b2', 'L'): 0}, False, 3),         # fewer L successes
    ([200_000, 200_000, 900_000], [700_000]*3, {}, True, 2),
    ([200_000, 900_000, 900_000], [3_000_000, 700_000, 700_000], {}, False, 1)])     # low total, one block only
def test_primary_rule(L, O, rewards, passed, lower):
    result = analyze.decision(rows_for(L, O, [650_000]*3, rewards), {'b1': 70_000, 'b2': 70_000, 'b3': 70_000})
    assert result['complete'] and result['primary']['passed'] is passed and result['primary']['blocks_lower'] == lower


def test_incomplete_round_has_no_comparison():
    rows = rows_for([300_000]*3, [700_000]*3, [650_000]*3)
    rows[4]['reward'] = None
    result = analyze.decision(rows, {})
    assert not result['complete'] and result['primary']['passed'] is False and 'Incomplete' in result['primary']['reason']


# ---- runner -------------------------------------------------------------------------------

def prepared(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'OUTPUT', tmp_path/'run'); monkeypatch.setattr(p, 'ADMISSION_ROOT', tmp_path/'admission')
    locks = [tmp_path/'l1', tmp_path/'l2']
    for f in locks: f.write_text('')
    monkeypatch.setattr(runner, 'LOCKS', locks); monkeypatch.setattr(runner, 'verify_package', lambda: 'frozen')
    monkeypatch.setattr(runner, 'ledger_state', lambda: {k: dict(own_calls=0, unresolved=[], historical=[]) for k in p.LEDGERS})
    auth = tmp_path/'auth.json'
    auth.write_text(json.dumps(dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'),
        freeze_sha256='frozen', user_approval_text='synthetic', accepted_retained_unknown_ids=[])))
    return auth


def test_noisy_host_leaves_the_run_identity_unused(monkeypatch, tmp_path):
    import opus_resource_admission_v2_20261103.admission as pressure
    auth = prepared(monkeypatch, tmp_path)
    monkeypatch.setattr(runner.subprocess, 'run', lambda args, **k: SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running'))
    def noisy(*a, **k): raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
    monkeypatch.setattr(pressure, 'host_baseline', noisy)
    assert runner.main(auth) == 1 and not (tmp_path/'run').exists()


def test_new_unknown_needs_explicit_acceptance():
    ledger = {'luna': dict(own_calls=0, unresolved=[]),
              'haiku': dict(own_calls=0, unresolved=[dict(id='12e67b01aca34f449a1dcb8f42987452', state='unknown')])}
    auth = dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'), freeze_sha256='f',
                user_approval_text='synthetic', accepted_retained_unknown_ids=[])
    with pytest.raises(RuntimeError, match='explicit review'):
        runner.validate_approval(auth, 'f', ledger)
    runner.validate_approval(dict(auth, accepted_retained_unknown_ids=['12e67b01aca34f449a1dcb8f42987452']), 'f', ledger)
    with pytest.raises(RuntimeError, match='already used'):
        runner.validate_approval(auth, 'f', dict(ledger, luna=dict(own_calls=1, unresolved=[])))


def test_owner_path_adopts_the_cap_client_and_runs_three_blocks(monkeypatch, tmp_path):
    import opus_resource_admission_v2_20261103.admission as pressure
    from . import preflight, technical, diagnostics
    auth = prepared(monkeypatch, tmp_path)
    calls = []
    def shell(args, **k):
        calls.append(tuple(args))
        if args[1] == 'status': return SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running')
        if args[1] == 'list': return SimpleNamespace(returncode=0, stdout=json.dumps(dict(name='tb2', status='Running', memory=6*1024**3, cpus=6)), stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(runner.subprocess, 'run', shell)
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *a, **k: SimpleNamespace(terminate=lambda: None, wait=lambda **k: None))
    monkeypatch.setattr(runner.signal, 'signal', lambda *a: None)
    monkeypatch.setattr(pressure, 'host_baseline', lambda *a, **k: {'passed': True})
    monkeypatch.setattr(pressure, 'PressureMonitor', lambda *a: SimpleNamespace(start=lambda: None, close=lambda: None, settle=lambda *a: {'passed': True}))
    def make(*args, **kw):
        rt = FixtureRuntime(args[0]); rt.finish('background-settlement', 'known'); return rt
    monkeypatch.setattr(stagger_runtime, 'Runtime', make)
    monkeypatch.setattr(preflight, 'run', lambda rt: (claim(rt.root/'PREFLIGHT.json', dict(passed=True)), dict(id='sha256:source'))[1])
    created = []
    def clients(*a, **k):
        created.append(k); return SimpleNamespace(), SimpleNamespace(opener=None), None
    monkeypatch.setattr(verifier_cap, 'create_clients', clients)
    monkeypatch.setattr(diagnostics, 'install', lambda *a: None)
    monkeypatch.setattr(technical, 'run', lambda rt: None)
    seen = {}
    def run(rt, positions=None):
        actors = [positions(b) for b in p.blocks()]
        seen['images'] = actors[0].images
        seen['boards'] = sorted(str(a.board.root.relative_to(rt.root)) for a in actors)
        return dict(completed=[r['id'] for r in p.positions()], interrupted_known=[])
    monkeypatch.setattr(campaign, 'run', run)
    assert runner.main(auth) == 0
    assert created and created[0]['run_id'] == p.RUN_ID
    assert seen['images'] == {p.TASK: p.IMAGE, p.SOURCE_TASK: 'sha256:source'}
    assert seen['boards'] == ['blocks/b1', 'blocks/b2', 'blocks/b3']
    terminal = p.read(tmp_path/'run/TERMINAL.json')
    assert terminal['all_positions_accounted'] and p.read(tmp_path/'run/CLEANUP.json')['passed'] and any(c[1] == 'stop' for c in calls)

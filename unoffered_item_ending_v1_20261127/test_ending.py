"""The reply of rsi-eline1-e1-low-chess-1 b05-sp-a1 (2026-11-27 17:53:22Z), read by the locked endings and the new one."""
import json
import threading
from types import SimpleNamespace

import pytest

from model_providers_v2.native_tools import ToolProtocolError, decode
from rsi_ladder_v1_20261109 import campaign
import unoffered_item_ending_v1_20261127 as fix

CALL = dict(type='function_call', id='fc_1', call_id='call_1', name='program', status='completed',
            arguments=json.dumps(dict(language='python', code='print(1)')))
IMAGE = dict(type='image_generation_call', id='ig_1', status='completed', result='AAAA')


def refused(output, request='req-1'):
    """The error as the transport raises it: `result` is a local of the frame that calls the decoder."""
    result = SimpleNamespace(request_id=request, output=output)
    try:
        decode(result.output, 'actor')
    except ToolProtocolError as exc:
        return exc
    raise AssertionError('decoded')


@pytest.fixture
def adopted(monkeypatch):
    monkeypatch.setattr(campaign, 'KNOWN', campaign.KNOWN)
    monkeypatch.setattr(campaign, 'known_ending', campaign.known_ending)
    fix.adopt()
    assert fix.adopted()


def test_the_locked_endings_did_not_know_it():
    assert fix.LOCKED(refused([IMAGE, CALL])) is None


def test_reply_with_an_unoffered_item_is_a_known_ending(adopted):
    ending = campaign.known_ending(refused([IMAGE, CALL], 'req-9'))
    assert ending == dict(kind='position_unoffered_item', request_ids=['req-9'],
                          item_types=['function_call', 'image_generation_call'])
    assert 'AAAA' not in json.dumps(ending)
    try:
        raise RuntimeError('attempt failed') from refused([IMAGE, CALL], 'req-9')
    except RuntimeError as wrapped:
        assert campaign.known_ending(wrapped)['request_ids'] == ['req-9']


def test_other_errors_still_stop_the_leg(adopted):
    with pytest.raises(ToolProtocolError) as two:
        decode([CALL, dict(CALL, id='fc_2', call_id='call_2')], 'actor')
    assert str(two.value) != fix.DETAIL and campaign.known_ending(two.value) is None
    assert campaign.known_ending(ValueError(fix.DETAIL)) is None
    assert campaign.known_ending(RuntimeError('other')) is None


def test_locked_endings_keep_their_order(adopted, monkeypatch):
    from opus_hard_screen_v7_20261104.cpa_refusal import KnownIncompleteAssessment
    cut = KnownIncompleteAssessment('b01-sp-a1', 'req-cut')
    assert campaign.known_ending(cut) == fix.LOCKED(cut) and fix.LOCKED(cut)['kind'] == 'position_incomplete'
    exc = refused([IMAGE, CALL])
    monkeypatch.setattr(campaign, 'lost_request', lambda e: 'req-lost')
    assert campaign.known_ending(exc) is None
    monkeypatch.setattr(campaign, 'lost_request', lambda e: None)
    monkeypatch.setattr(campaign, 'docker_failure', lambda e: 'container gone')
    assert campaign.known_ending(exc) is None


def test_attempt_ends_alone_and_is_graded_as_is(adopted, tmp_path, monkeypatch):
    calls = []

    class Attempts:
        boards, modes, vms = {'b05-sp': None}, {'b05-sp': None}, {'b05-sp-a1': 'vm'}

        def __call__(self, row):
            (tmp_path / row['id']).mkdir(parents=True)
            (tmp_path / row['id'] / 'PUBLIC_LOCK.json').write_text('{}')
            (tmp_path / row['id'] / 'DELIVERY.jsonl').write_text('')
            raise refused([IMAGE, CALL], 'req-9')

    class Ctx:
        tally, schedule, attempts = threading.Lock(), tmp_path / 'SCHEDULE.jsonl', Attempts()
        runtime = SimpleNamespace(root=tmp_path)

        def position(self, row):
            return tmp_path / row['id']

        def settle(self, row, lost=None):
            calls.append(('settle', row['id'], lost))

        def grade(self, vm, folder, lock):
            calls.append(('grade', folder.name))
            return dict(rewards=dict(reward=0))

        def stopping(self, exc):
            return False

        def close(self, row):
            calls.append(('close', row['id']))

    monkeypatch.setattr(campaign.delivery, 'audit', lambda *a: dict(audit_passed=True))
    row = dict(id='b05-sp-a1', group='b05-sp', mode='split', k=1)
    assert campaign.attempt(Ctx(), row) == 'interrupted_known'
    record = json.loads((tmp_path / 'b05-sp-a1' / 'INTERRUPTED_KNOWN.json').read_text())
    assert record['kind'] == fix.KIND and record['reason'] == fix.REASON and record['scored'] is True
    assert record['request_ids'] == ['req-9'] and record['item_types'] == ['function_call', 'image_generation_call']
    assert calls == [('settle', 'b05-sp-a1', None), ('grade', 'grading'), ('grade', 'grading2'), ('close', 'b05-sp-a1')]
    result = json.loads((tmp_path / 'b05-sp-a1' / 'RESULT.json').read_text())
    assert result['state'] == 'scored' and result['ending'] == 'interrupted_known'
    kinds = [json.loads(line)['kind'] for line in (tmp_path / 'SCHEDULE.jsonl').read_text().splitlines()]
    assert kinds == [fix.KIND, 'graded', 'position_scored']

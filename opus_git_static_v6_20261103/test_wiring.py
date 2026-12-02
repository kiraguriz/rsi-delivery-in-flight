import json
import sqlite3
import pytest
from . import protocol as p,diagnostics
from opus_static_value_20261102.position import FixedDelivery
from opus_transfer_live_20261102.mechanism import CURRENT
from opus_transfer_live_20261102.test_offline import FakeClient
from opus_transfer_live_repair_20261102.backend import CorrectedBackend
from opus_transfer_hybrid_20261102.recording import RecordedOpener
from opus_transfer_hybrid_20261102.budget import ACTIVE_REQUEST
from rsi_share_v33 import lanes
from core.actor import build_system
from opus_transfer_hybrid_20261102.runtime import configure_actor

@pytest.mark.parametrize('arm',['N','M'])
def test_real_native_wire_gets_exact_frozen_material_only_in_M(tmp_path,arm):
    material=p.read(p.HERE/'MATERIAL.json');client=FakeClient()
    backend=CorrectedBackend(tmp_path/'transport',client=client,run_id='offline',**p.LIMITS,max_seconds=60,lane=arm)
    delivery=FixedDelivery(dict(id=arm,arm=arm),tmp_path/'delivery',material)
    token=CURRENT.set(delivery)
    try:
        lane=lanes.Lane(arm,backend.chat)
        with lanes.scope(lane,'assessment',arm,1):
            lane(model='rsi/target',system=build_system(configure_actor()),user='public task',history=[])
    finally:CURRENT.reset(token)
    wire=json.dumps(client.calls[0]['items'],ensure_ascii=False)
    assert (material['text'] in wire.replace('\\n','\n'))==(arm=='M')
    assert 'Reply with ONE JSON object:' not in wire
    assert 'NATIVE FUNCTION ACTION CHANNEL' in client.calls[0]['system']

@pytest.mark.parametrize('kind',['complete','truncated'])
def test_observer_outside_private_raw_recorder_keeps_native_accounting(tmp_path,monkeypatch,kind):
    from claude_platform_v2.client import ClaudeClient
    from claude_platform_v1.client import ClaudeError
    from verifier_stream_diagnostics_20261102.test_observer import Opener,stream,PRIVATE
    monkeypatch.setenv('ANTHROPIC_API_KEY','FAKE_KEY_TEST_ONLY')
    client=ClaudeClient(run_id='offline-wiring',line='opus',budget_usd=3,max_requests=4,max_tokens=4000000,
        max_seconds=100,config=p.ROOT/'opus_transfer_hybrid_20261102/haiku-5-5.toml',
        ledger_path=tmp_path/'ledger.sqlite',opener=Opener(kind))
    class LocalIdentity:
        def __init__(self,inner):self.inner=inner
        def __getattr__(self,key):return getattr(self.inner,key)
        def reserve(self,*args):
            rid=self.inner.reserve(*args);ACTIVE_REQUEST.set(('haiku',rid));return rid
    client.ledger=LocalIdentity(client.ledger)
    client.opener=RecordedOpener(client.opener,tmp_path/'raw');diagnostics.install(client,tmp_path)
    token=ACTIVE_REQUEST.set(None)
    try:
        if kind=='complete':client.generate(system='Synthetic public instruction',messages=[dict(role='user',content='Fixture')])
        else:
            with pytest.raises(ClaudeError):client.generate(system='Synthetic public instruction',messages=[dict(role='user',content='Fixture')])
    finally:ACTIVE_REQUEST.reset(token)
    raw=list((tmp_path/'raw/requests').glob('*/HTTP_RESPONSE.raw'))
    assert len(raw)==2 and any(x.read_bytes()==stream(kind) for x in raw)
    meta=list((tmp_path/'STREAM_EVENTS').glob('*.json'));assert len(meta)==1
    assert PRIVATE not in meta[0].read_text() and 'FAKE_KEY' not in meta[0].read_text()
    with sqlite3.connect(tmp_path/'ledger.sqlite') as db:
        states=[x[0] for x in db.execute('SELECT state FROM calls ORDER BY created')]
    assert states==['known','known' if kind=='complete' else 'unknown']

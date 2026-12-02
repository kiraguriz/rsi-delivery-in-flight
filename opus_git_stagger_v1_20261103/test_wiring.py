import json
import pytest
from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p
from .mechanism import StaggerDelivery
from opus_transfer_live_20261102.mechanism import CURRENT, Board
from opus_transfer_live_20261102.test_offline import FakeClient
from opus_transfer_live_repair_20261102.backend import CorrectedBackend
from rsi_share_v33 import lanes
from core.actor import build_system
from opus_transfer_hybrid_20261102.runtime import configure_actor


@pytest.mark.parametrize('arm,ended,carries', [('L', False, True), ('O', False, False), ('O', True, True),
                                               ('N', True, False), ('source', False, False)])
def test_native_wire_carries_the_note_by_arm(tmp_path, arm, ended, carries):
    board = Board(tmp_path/'board')
    board.append('Observed: a post-receive hook deployed pushes; fix web-root read permissions on 403.', dict(checkpoint='fault_fix'))
    if ended:
        board.finish()
    client = FakeClient()
    backend = CorrectedBackend(tmp_path/'transport', client=client, run_id='offline', **p.LIMITS, max_seconds=60, lane=arm)
    token = CURRENT.set(StaggerDelivery(dict(id=arm, arm=arm), tmp_path/'delivery', board))
    try:
        lane = lanes.Lane(arm, backend.chat)
        with lanes.scope(lane, 'assessment', arm, 1):
            lane(model='rsi/target', system=build_system(configure_actor()), user='public task', history=[])
    finally:
        CURRENT.reset(token)
    wire = json.dumps(client.calls[0]['items'], ensure_ascii=False)
    assert ('post-receive hook deployed pushes' in wire) is carries
    assert 'Reply with ONE JSON object:' not in wire
    assert 'NATIVE FUNCTION ACTION CHANNEL' in client.calls[0]['system']

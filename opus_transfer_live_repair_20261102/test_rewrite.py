import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from rsiagent_return_v3.bootstrap import activate
activate()
from core.actor import trace_message
from rsi_share_v33 import lanes
from opus_transfer_live_20261102.runner import InjectBackend
from opus_transfer_live_20261102.mechanism import Board,Delivery,CURRENT
from opus_transfer_live_20261102.test_offline import FakeClient
from opus_transfer_live_20261102 import protocol as p
from .backend import CorrectedBackend


class Rewrite(unittest.TestCase):
    def run_chain(self,kind):
        with tempfile.TemporaryDirectory() as d:
            board=Board(Path(d)/'notes')
            row=next(x for x in p.positions() if x['arm']=='L')
            delivery=Delivery(row,Path(d)/'position',board)
            client=FakeClient();backend=kind(Path(d)/'transport',client=client,run_id='offline',**p.LIMITS,max_seconds=60,lane=row['id'])
            lane=lanes.Lane(row['id'],backend.chat)
            token=CURRENT.set(delivery)
            try:
                with lanes.scope(lane,'assessment',row['id'],1):
                    a=lane(model='rsi/target',system='SYSTEM',user='public task',history=[])
                    history=[dict(role='user',content='public task'),dict(role='assistant',content=a)]
                    board.append('Observed source fact; check applicability.',{})
                    trace=SimpleNamespace(stdout='public observed result',exit_code=0,secs=.1,timed_out=False)
                    user=trace_message(trace)
                    a=lane(model='rsi/target',system='SYSTEM',user=user,history=history)
                    history += [dict(role='user',content=user),dict(role='assistant',content=a)]
                    lane(model='rsi/target',system='SYSTEM',user='next public observation',history=history)
            finally:CURRENT.reset(token)
            outputs=[x['output'] for x in client.calls[1]['items'] if x.get('type')=='function_call_output']
            return outputs[-1],client.calls[2]['items']

    def test_original_reproduces_incremental_json_tail_conflict(self):
        text,_=self.run_chain(InjectBackend)
        self.assertIn('Reply with ONE JSON object:',text)
        self.assertIn('Observed source fact',text)

    def test_correction_keeps_native_contract_notes_and_next_turn_history(self):
        text,history=self.run_chain(CorrectedBackend)
        self.assertNotIn('Reply with ONE JSON object:',text)
        self.assertIn('NATIVE FUNCTION ACTION CHANNEL',text)
        self.assertIn('Observed source fact',text)
        self.assertIn('Observed source fact',json.dumps(history))


if __name__=='__main__':unittest.main()

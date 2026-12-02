"""Offline: tool_choice auto on requests with tools; a reply without a tool call reaches the framework as a turn."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from rsiagent_return_v3.bootstrap import activate
activate()
from model_providers_v2.native_tools import ToolProtocolError
from rsi_share_v33 import protocol as p, transport, lanes
from rsi_share_v33.client import Client, Result
import rsi_share_v33.backend as cpa
import luna_auto_reply_v1_20261113 as auto


def action():
    return dict(type='function_call', call_id='call_' + uuid.uuid4().hex, name='done',
                arguments=json.dumps(dict(checks=[])), status='completed')


def message(text=None, refusal=False):
    part = dict(type='refusal', refusal='no') if refusal else dict(type='output_text', text=text)
    return dict(type='message', role='assistant', content=[part])


class Fake:
    body = Client.body

    def __init__(self, outputs):
        self.profile, self.cfg, self.calls, self.outputs = p.PROFILE, dict(max_output_tokens=128000), [], list(outputs)

    def generate(self, *, system, items, tools=None, operation='generation', cache_key=None):
        self.calls.append(dict(items=copy.deepcopy(items), tools=tools))
        out = [dict(type='reasoning', encrypted_content='PRIVATE', summary=[])] + self.outputs.pop(0)
        rid = uuid.uuid4().hex
        response = dict(id='resp_fake', model='gpt-6-luna', status='completed', output=out,
                        usage=dict(input_tokens=100, output_tokens=20, input_tokens_details=dict(cached_tokens=0),
                                   output_tokens_details=dict(reasoning_tokens=2)))
        return Result(rid, dict(request_id=rid, cost=dict(amount=0.0001), operation=operation,
                                normalized_usage=dict(input=100, output=20)), response)


ARGS = dict(run_id='offline', budget_usd=1, max_requests=20, max_tokens=20000000, max_seconds=1200)


class AutoReply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / 'WITHOUT_TOOL.jsonl'
        auto.adopt_backend(self.log)

    def tearDown(self):
        cpa.Backend.chat = auto.ORIGINAL_CHAT
        auto.STATE['log'] = None
        self.tmp.cleanup()

    def turns(self, outputs, users):
        client = Fake(outputs)
        backend = transport.Backend(Path(self.tmp.name) / 'luna', client=client, **ARGS)
        hist, returned = [], []
        with lanes.scope(lanes.Lane('same', backend.chat), 'phase1-practice', 'ep001', 1):
            for user in users:
                text = backend.chat('rsi/actor', 'SYSTEM', user, history=hist)
                hist += [dict(role='user', content=user), dict(role='assistant', content=text)]
                returned.append(text)
        return client, returned

    def test_body_offers_tools_without_requiring_one(self):
        class Base:
            def body(self, system, items, tools=None, *, cache_key=None):
                out = dict(input=items)
                if tools:
                    out.update(tools=tools, tool_choice='required')
                return out
        client = auto.adopt_client(auto.adopt_client(Base()))
        self.assertEqual(type(client).__mro__.count(auto.Auto), 1)
        self.assertEqual(client.body('s', [], [dict(name='program')])['tool_choice'], 'auto')
        self.assertNotIn('tool_choice', client.body('s', []))

    def test_words_then_the_framework_nudge_then_a_tool_call(self):
        client, returned = self.turns([[message('Memory reconciliation is complete.')], [action()]],
                                      ['observation', 'NUDGE: reply with one action'])
        self.assertEqual(returned[0], 'Memory reconciliation is complete.')
        self.assertEqual(json.loads(returned[1]), {'done': {'checks': []}})
        second = client.calls[1]['items']
        self.assertEqual(second[-1]['type'], 'message')
        self.assertEqual(second[-1]['role'], 'user')
        self.assertFalse(any(x.get('type') == 'function_call_output' for x in second))
        self.assertEqual([x['type'] for x in second[-3:-1]], ['reasoning', 'message'])
        rows = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual([(r['kind'], r['framework_sees'], r['text_chars']) for r in rows],
                         [('luna_reply_without_tool_call', 'text', 34)])

    def test_an_action_written_as_text_or_no_text_is_never_run(self):
        _, returned = self.turns([[message(json.dumps({'program': {'lang': 'bash', 'code': 'echo hi'}}))], []],
                                 ['observation', 'NUDGE'])
        self.assertEqual(returned, [auto.MARKER, auto.MARKER])

    def test_a_refusal_is_still_a_known_bad_reply(self):
        with self.assertRaises(ToolProtocolError):
            self.turns([[message(refusal=True)]], ['observation'])

    def test_a_tool_call_goes_through_as_before(self):
        client, returned = self.turns([[action()], [action()]], ['observation', 'next'])
        self.assertTrue(all(json.loads(r) == {'done': {'checks': []}} for r in returned))
        self.assertEqual(client.calls[1]['items'][-2]['type'], 'function_call_output')
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()

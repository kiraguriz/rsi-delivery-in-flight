"""Offline: a Haiku request answered with HTTP 500/502/503/529 is booked as failed, its slot freed, and sent again."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from claude_platform_v1 import ClaudeClient, ClaudeError
from claude_platform_v1.tests.test_claude import Opener, Response, count, stream
import haiku_error_resend_v1_20261113 as resend


class ErrorResend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-fake-secret'})
        self.env.start()
        self.log = Path(self.tmp.name) / 'HAIKU_ERROR_RESENDS.jsonl'
        self.waits = []

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def client(self, replies, max_seconds=3600):
        opener = Opener(replies)
        client = ClaudeClient(run_id='test', line='codex', budget_usd=10, max_requests=20, max_tokens=10000000,
                              max_seconds=max_seconds, ledger_path=Path(self.tmp.name) / 'ledger.sqlite3',
                              opener=opener, sleep=self.waits.append)
        return resend.adopt(client, self.log), opener

    def call(self, client):
        return client.generate(messages=[dict(role='user', content='hello')])

    def states(self):
        with sqlite3.connect(Path(self.tmp.name) / 'ledger.sqlite3') as db:
            return [r[0] for r in db.execute('SELECT state FROM calls ORDER BY created')]

    def rows(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_a_503_on_a_generation_is_booked_freed_and_sent_again(self):
        client, opener = self.client([count(), Response(b'{"error":{"type":"api_error"}}', 503), stream()])
        result = self.call(client)
        self.assertTrue(result.request_id)
        self.assertEqual(len(opener.calls), 3)
        self.assertEqual(self.states(), ['known', 'unknown_released', 'known'])
        self.assertEqual(self.waits, [10])
        rows = self.rows()
        self.assertEqual([(r['status'], r['resent'], r['released'], r['operation']) for r in rows],
                         [(503, True, True, '/messages')])
        with sqlite3.connect(Path(self.tmp.name) / 'ledger.sqlite3') as db:
            audit = json.loads(db.execute('SELECT audit_json FROM capacity_releases').fetchone()[0])
        self.assertEqual((audit['kind'], audit['status'], audit['resent']), ('haiku_error_status', 503, True))
        self.assertIn('能', audit['authorization'])

    def test_a_529_on_a_count_is_sent_again(self):
        client, opener = self.client([Response(b'{"error":{"type":"overloaded_error"}}', 529), count(), stream()])
        self.call(client)
        self.assertEqual(self.states(), ['unknown_released', 'known', 'known'])
        self.assertEqual([(r['status'], r['operation']) for r in self.rows()], [(529, '/messages/count_tokens')])

    def test_after_three_resends_the_request_ends_unknown_as_before(self):
        replies = [count()] + [Response(b'overloaded', 503) for _ in range(4)]
        client, opener = self.client(replies)
        with self.assertRaises(ClaudeError) as caught:
            self.call(client)
        self.assertEqual((caught.exception.outcome, caught.exception.status), ('unknown', 503))
        self.assertEqual(len(opener.calls), 5)
        self.assertEqual(self.states(), ['known'] + ['unknown_released'] * 4)
        self.assertEqual(self.waits, [10, 30, 60])
        self.assertEqual([r['resent'] for r in self.rows()], [True, True, True, False])

    def test_other_failures_are_not_touched(self):
        for reply in (Response(b'timeout', 504), TimeoutError('no answer'), Response(b'{"error":{}}', 408)):
            with self.subTest(reply=reply):
                self.setUp()
                client, opener = self.client([count(), reply])
                with self.assertRaisesRegex(ClaudeError, 'unknown'):
                    self.call(client)
                self.assertEqual(len(opener.calls), 2)
                self.assertEqual(self.states(), ['known', 'unknown'])
                self.assertEqual(self.rows(), [])
                self.tearDown()
        self.setUp()

    def test_no_resend_when_the_wait_would_pass_the_run_clock(self):
        client, opener = self.client([count(), Response(b'overloaded', 503), stream()], max_seconds=5)
        with self.assertRaisesRegex(ClaudeError, 'unknown'):
            self.call(client)
        self.assertEqual(len(opener.calls), 2)
        self.assertEqual(self.states(), ['known', 'unknown_released'])
        self.assertEqual([(r['resent'], r['released']) for r in self.rows()], [(False, True)])

    def test_adopt_once(self):
        client, _ = self.client([])
        resend.adopt(client, self.log)
        self.assertEqual(type(client).__mro__.count(resend.Resending), 1)


if __name__ == '__main__':
    unittest.main()

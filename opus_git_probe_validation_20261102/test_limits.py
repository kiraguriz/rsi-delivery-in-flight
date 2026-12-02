import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import subprocess
from . import run


class Limits(unittest.TestCase):
    def setUp(self):
        base=run.HERE/'offline_raw';base.mkdir(exist_ok=True)
        self.root=Path(tempfile.mkdtemp(dir=base))
        self.budget=run.Budget(self.root)

    def test_two_total_creations_not_only_two_concurrent(self):
        result=subprocess.CompletedProcess([],0,b'guest',b'')
        with patch.object(run.subprocess,'run',return_value=result) as call:
            self.budget.command(['fake-create'],container=True)
            self.budget.command(['fake-remove'])
            self.budget.command(['fake-create'],container=True)
            with self.assertRaisesRegex(RuntimeError,'Cumulative'):
                self.budget.command(['fake-create'],container=True)
            self.assertEqual(call.call_count,3)

    def test_original_clock_reserves_five_minutes_for_cleanup(self):
        self.budget.start=time.time()-601
        self.budget.work_end=self.budget.start+600
        self.budget.total_end=self.budget.start+900
        with self.assertRaises(TimeoutError):self.budget.allowance(10)
        self.budget.cleanup=True
        self.assertGreater(self.budget.allowance(500),290)
        self.assertLess(self.budget.allowance(500),300)
        with self.assertRaisesRegex(RuntimeError,'Cumulative'):
            self.budget.command(['fake-create'],container=True)

    def test_failed_command_keeps_both_raw_streams(self):
        result=subprocess.CompletedProcess([],7,b'partial',b'failure')
        with patch.object(run.subprocess,'run',return_value=result):
            with self.assertRaisesRegex(RuntimeError,'Control command failed'):
                self.budget.command(['fake-failure'],data=b'input')
        root=self.root/'COMMANDS'/'0001'
        self.assertEqual((root/'STDOUT.raw').read_bytes(),b'partial')
        self.assertEqual((root/'STDERR.raw').read_bytes(),b'failure')
        self.assertEqual((root/'STDIN.raw').read_bytes(),b'input')
        self.assertEqual(json.loads((root/'RESULT.json').read_text())['returncode'],7)

    def test_timeout_is_retained_and_not_retried(self):
        failure=subprocess.TimeoutExpired(['fake'],2,output=b'partial',stderr=b'timeout')
        with patch.object(run.subprocess,'run',side_effect=failure) as call:
            with self.assertRaises(subprocess.TimeoutExpired):self.budget.command(['fake'])
            self.assertEqual(call.call_count,1)
        root=self.root/'COMMANDS'/'0001'
        self.assertEqual((root/'STDOUT.raw').read_bytes(),b'partial')
        self.assertEqual(json.loads((root/'ERROR.json').read_text())['type'],'TimeoutExpired')

    def test_expired_total_clock_cannot_spawn_cleanup_command(self):
        self.budget.cleanup=True;self.budget.total_end=time.time()-1
        with patch.object(run.subprocess,'run') as call:
            with self.assertRaises(TimeoutError):self.budget.command(['fake'])
            call.assert_not_called()

    def test_zero_model_clients_are_explicit(self):
        self.assertEqual(run.ZERO,dict(budget_usd=0,max_requests=0,max_tokens=0))
        with patch.object(run,'OUTPUT',self.root/'unused'):
            self.assertFalse(run.OUTPUT.exists())


if __name__=='__main__':unittest.main()

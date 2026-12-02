import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experiment_optimization_20261101 import budget


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.start = root / 'WORK_START.json'
        self.ledger = root / 'usage.sqlite3'
        with sqlite3.connect(self.ledger) as db:
            db.execute('CREATE TABLE calls (run_id,state,actual_tokens,reserved_tokens,estimated_usd,reserved_usd)')
        self.patches = [patch.object(budget, 'RUNTIME', root),
                        patch.object(budget, 'WORK_START_FILE', self.start),
                        patch.object(budget, 'LEDGER_FILE', self.ledger),
                        patch.dict('os.environ', SHARED_NRP_RUN_ID='opus-screen3')]
        for item in self.patches:
            item.start()
        self.start.write_text(json.dumps(dict(work_deadline=2000)))

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def call(self, name, state='known', tokens=100, usd=0.1):
        with sqlite3.connect(self.ledger) as db:
            db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?)',
                       (name, state, tokens if state == 'known' else None, 1000,
                        usd if state == 'known' else None, 0.3))

    def test_repair_ids_accumulate_and_other_runs_are_excluded(self):
        self.call('opus-screen3')
        self.call('opus-screen3r1', usd=0.2)
        self.call('opus-budget2', usd=9)
        state = budget.snapshot()
        self.assertEqual(state['total']['requests'], 2)
        self.assertAlmostEqual(state['phases']['screening']['usd'], 0.3)

    def test_pending_risk_is_retained_and_unknown_stops_admission(self):
        self.call('opus-screen3', state='pending')
        self.assertEqual(budget.snapshot()['total']['tokens'], 1000)
        self.call('opus-screen3r1', state='unknown')
        with patch.object(budget.time, 'time', return_value=1000):
            with self.assertRaises(budget.CycleBudgetError):
                budget.guard()

    def test_absolute_deadline_cannot_be_refreshed(self):
        with patch.object(budget.time, 'time', return_value=2000):
            with self.assertRaises(budget.CycleBudgetError):
                budget.guard()
        with self.assertRaises(budget.CycleBudgetError):
            budget.begin()

    def test_phase_limit_applies_across_repair_ids(self):
        self.call('opus-screen3', usd=2)
        self.call('opus-screen3r1', usd=0.5)
        with patch.object(budget.time, 'time', return_value=1000):
            with self.assertRaises(budget.CycleBudgetError):
                budget.guard()

    def test_guard_requires_registered_identity(self):
        with patch.object(budget.time, 'time', return_value=1000):
            budget.guard()
            with patch.dict('os.environ', SHARED_NRP_RUN_ID='unrelated'):
                with self.assertRaises(budget.CycleBudgetError):
                    budget.guard()

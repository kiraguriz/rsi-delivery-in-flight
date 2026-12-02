import unittest

from experiment_optimization_20261101 import admit, budget
import json


class Allocation(unittest.TestCase):
    def test_repair_must_use_remaining_phase_allocation(self):
        plan = json.loads(budget.PLAN_FILE.read_text())
        usage = dict(total=dict(usd=1, requests=100, tokens=1000, unresolved=0),
                     phases={'screening': dict(usd=1, requests=100, tokens=1000,
                                               runs=['opus-screen3'])})
        approval = dict(run_id='opus-screen3r1', cpa_limits=dict(
            budget_usd=2.5, max_requests=2400, max_tokens=80000000))
        with self.assertRaises(RuntimeError):
            admit.validate_allocation(approval, plan, usage)
        approval['cpa_limits'] = dict(budget_usd=1.5, max_requests=2300, max_tokens=79999000)
        self.assertEqual(admit.validate_allocation(approval, plan, usage), 'screening')

    def test_unknown_or_consumed_identity_is_not_replayed(self):
        plan = json.loads(budget.PLAN_FILE.read_text())
        usage = dict(total=dict(usd=0.3, requests=1, tokens=1000, unresolved=1),
                     phases={'screening': dict(usd=0.3, requests=1, tokens=1000,
                                               runs=['opus-screen3'])})
        approval = dict(run_id='opus-screen3r1', cpa_limits=dict(
            budget_usd=1, max_requests=100, max_tokens=10000))
        with self.assertRaises(RuntimeError):
            admit.validate_allocation(approval, plan, usage)
        usage['total']['unresolved'] = 0
        approval['run_id'] = 'opus-screen3'
        with self.assertRaises(RuntimeError):
            admit.validate_allocation(approval, plan, usage)

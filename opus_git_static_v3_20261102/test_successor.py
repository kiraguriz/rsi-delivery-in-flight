import copy
import json
from pathlib import Path
import pytest
from . import protocol as p,runner,runtime,preflight,technical,analyze
from opus_git_probe_fix_20261102 import runtime as fixed
from opus_git_static_ready_20261102 import protocol as old


def test_fresh_identity_cannot_consume_old_authorization_or_positions():
    state={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS}
    with pytest.raises(RuntimeError,match='User launch'):
        runner.validate_approval(old.read(old.HERE/'AUTHORIZATION.json'),'frozen',state)
    assert p.RUN_ID!=old.RUN_ID and p.OUTPUT!=old.OUTPUT and p.SEED!=old.SEED
    assert preflight.p is p and technical.p is p
    assert not p.OUTPUT.exists()


def test_bound_runtime_uses_real_accepted_fixed_probe():
    assert runtime.Runtime is fixed.Runtime
    assert runtime.Verifier is fixed.Verifier
    assert preflight.execute_probe is fixed.execute_probe
    proof=p.read(p.PROBE_ACCEPTANCE)
    assert proof['passed'] and proof['cumulative_successful_containers']==2
    assert proof['model_http']==proof['native_scores']==0


def test_prior_failed_spend_sensitivity_is_stricter_without_relaxing_primary():
    rows=[dict(r,reward=1,native_original_candidate=True,tokens=1000000 if r['arm']=='N' else 500000) for r in p.positions()]
    args=dict(accounting_complete=True,cleanup_passed=True)
    primary=analyze.decision(rows,1030571,10000,**args)
    sensitivity=analyze.decision(rows,1030571+p.PRIOR_INTERRUPTED_TOKENS,10000,**args)
    assert primary['passed'] and not sensitivity['passed']
    assert primary['full_cost_saving']>sensitivity['full_cost_saving']
    plan=p.plan()
    assert plan['historical_failure_cost']['tokens']==396446
    assert plan['gate']==old.plan()['gate']

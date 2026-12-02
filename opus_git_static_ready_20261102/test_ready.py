import copy
import hashlib
import json
from pathlib import Path
import threading
from types import SimpleNamespace
import pytest

from . import protocol as p,runner,campaign,analyze
from opus_static_value_20261102.test_lifecycle import FixtureRuntime,fixture_archive
from opus_static_value_20261102.position import Positions
from rsi_share_v33 import lanes
from llm.client import install_transport
from rsiagent_return_v3.records import claim

def test_original_whole_note_and_source_receipts_bound():
    original=p.read(p.SOURCE/'AUTO_NOTES.json');m=p.read(p.HERE/'MATERIAL.json');s=p.read(p.HERE/'PROVENANCE.json')
    assert m['text']==original['text'] and m['sha256']==hashlib.sha256(m['text'].encode()).hexdigest()
    assert s['source_tokens']==sum(r['tokens'] for r in s['source_rows'])==1030571
    assert s['source_http']==61
    for path,h in s['inputs'].items():assert p.sha(path)==h

def test_pending_approval_cannot_start_or_reset_clock(monkeypatch):
    fake={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS}
    with pytest.raises(RuntimeError,match='User launch'):runner.validate_approval(p.read(p.HERE/'APPROVAL_REQUEST.json'),'frozen',fake)
    assert not p.OUTPUT.exists()

def approved():
    return dict(approved_by_user=True,run_id=p.RUN_ID,user_approval_text='synthetic authorization, local test only',
                plan_sha256=p.sha(p.HERE/'PLAN.json'),freeze_sha256='frozen',accepted_retained_unknown_ids=[])

def test_new_unknown_requires_explicit_acceptance_and_is_never_rewritten():
    state={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS};ident=p.UNKNOWN_IDS['haiku']
    state['haiku']['unresolved']=[dict(id=ident,state='unknown',reserved_tokens=1128000,reserved_usd=1.32)]
    before=copy.deepcopy(state);auth=approved()
    with pytest.raises(RuntimeError,match='explicit review'):runner.validate_approval(auth,'frozen',state)
    auth['accepted_retained_unknown_ids']=[ident];runner.validate_approval(auth,'frozen',state)
    assert state==before
    state['haiku']['unresolved'][0]['state']='pending'
    with pytest.raises(RuntimeError,match='Unexpected'):runner.validate_approval(auth,'frozen',state)

def test_run_id_cannot_reuse_prior_calls():
    state={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS};state['luna']['own_calls']=1
    with pytest.raises(RuntimeError,match='already used'):runner.validate_approval(approved(),'frozen',state)

def test_full_six_positions_real_framework_simulated_model_vm_and_grades(tmp_path):
    runtime=FixtureRuntime(tmp_path)
    actor=Positions(runtime,{p.TASK:dict(instruction='Run a public process check.',actor_seconds=10)},
                    {p.TASK:'synthetic-image'},material=p.read(p.HERE/'MATERIAL.json'),archive=fixture_archive)
    observed=[]
    def grade(rt,row,positions):
        assert not positions.vms[row['id']].closed
        lock=tmp_path/'pairs'/str(row['pair'])/'PUBLIC_LOCK.json'
        assert p.read(lock)['scores_read'] is False
        claim(tmp_path/'positions'/row['id']/'SYNTHETIC_SCORE.json',dict(real_native_grade=False))
        observed.append(row['id'])
    install_transport(lanes.Router())
    try:
        result=campaign.run(runtime,actor=actor,grade=grade)
        assert set(result)=={r['id'] for r in p.positions()} and len(observed)==6
        assert runtime.resources.snapshot()['leases']==[]
        assert not runtime.stop.is_set()
        wire=[json.loads(x) for x in (tmp_path/'FIXTURE_WIRE.jsonl').read_text().splitlines()]
        for r in p.positions():
            first=next(x for x in wire if x['position']==r['id'] and x['ordinal']==1)
            assert (p.read(p.HERE/'MATERIAL.json')['text'] in first['user'])==(r['arm']=='M')
    finally:runtime.close();install_transport(None)
    assert runtime.resources.snapshot()['runs']==[]

def test_pair_failure_prevents_remaining_pairs_and_keeps_failure(tmp_path):
    runtime=FixtureRuntime(tmp_path);started=[]
    def fail(row):started.append(row['id']);raise RuntimeError('synthetic first pair failure')
    try:
        with pytest.raises(RuntimeError,match='synthetic'):campaign.run(runtime,actor=fail)
        assert all(x.startswith('p1-') for x in started) and runtime.stop.is_set()
    finally:runtime.close()

def test_first_failure_stops_admission_before_waiting_for_sibling(tmp_path):
    runtime=FixtureRuntime(tmp_path);ready=threading.Event();stopped=threading.Event()
    def actor(row):
        if row['arm']=='N':
            assert ready.wait(2)
            raise RuntimeError('synthetic unknown admission stop')
        ready.set()
        assert runtime.stop.wait(2),'Sibling was joined before admission stopped'
        stopped.set()
    try:
        with pytest.raises(RuntimeError,match='synthetic unknown'):campaign.run(runtime,actor=actor)
        assert stopped.is_set()
    finally:runtime.close()

def successful_rows():
    return [dict(r,reward=1,native_original_candidate=True,tokens=1000000 if r['arm']=='N' else 500000) for r in p.positions()]

@pytest.mark.parametrize('failure',['none','failure','missing','risk','cleanup','cost','one_pair'])
def test_complete_cost_gate_does_not_reward_failure_or_incompleteness(failure):
    rows=successful_rows();source=1030571;technical=10000
    if failure=='failure':rows[1]['reward']=0
    if failure=='missing':rows.pop()
    if failure=='cost':source=2000000
    if failure=='one_pair':rows[1]['tokens']=1100000
    result=analyze.decision(rows,source,technical,accounting_complete=failure!='risk',cleanup_passed=failure!='cleanup')
    assert result['passed'] is (failure=='none')
    assert result['historical_source_once']==source

def test_exact_six_positions_and_no_new_source_or_live():
    plan=p.plan();assert len(plan['positions'])==6
    assert {x['arm'] for x in plan['positions']}=={'N','M'}
    assert plan['actor_parallel']==2 and plan['planned_container_peak']==3
    assert plan['no_live'] and plan['no_automatic_additions']

def test_unknown_position_cost_is_null_with_explicit_reserved_risk():
    calls=[dict(state='known',actual_tokens=30,estimated_usd=.01,reserved_tokens=100,reserved_usd=.1),
           dict(state='unknown',actual_tokens=None,estimated_usd=None,reserved_tokens=1128000,reserved_usd=1.32)]
    cost=analyze.position_cost(calls)
    assert cost['tokens'] is None and cost['estimated_usd'] is None
    assert cost['known_tokens']==30 and cost['tokens_plus_risk']==1128030
    assert cost['usd_plus_risk']==pytest.approx(1.33)
    rows=successful_rows();rows[1]['tokens']=None
    gate=analyze.decision(rows,1030571,0,accounting_complete=False,cleanup_passed=True)
    assert gate['M_tokens'] is None and gate['complete_M_pipeline_tokens'] is None
    assert gate['full_cost_saving'] is None and not gate['passed']

def test_disk_receipt_is_required_to_match_durable_ledger(monkeypatch,tmp_path):
    import sqlite3
    db=tmp_path/'ledger.sqlite';root=tmp_path/'run';receipt=dict(state='known',usage=dict(total_tokens=7))
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE calls (id TEXT,run_id TEXT,receipt TEXT)')
        conn.execute('INSERT INTO calls VALUES (?,?,?)',('one',p.RUN_ID,json.dumps(receipt)))
    monkeypatch.setattr(p,'LEDGERS',dict(haiku=db));monkeypatch.setattr(p,'OUTPUT',root)
    disk=root/'transport/haiku/requests/one/CLIENT_RECEIPT.json';disk.parent.mkdir(parents=True)
    disk.write_text(json.dumps(receipt));finance=dict(providers=dict(haiku=dict(rows=[dict(id='one')])))
    assert len(analyze.reconcile_disk_receipts(finance))==1
    disk.write_text(json.dumps(dict(state='unknown')))
    with pytest.raises(RuntimeError,match='mismatch'):analyze.reconcile_disk_receipts(finance)

@pytest.mark.parametrize('text_first',[True,False])
def test_actual_hybrid_haiku_technical_branch_is_required(tmp_path,text_first):
    from verifier_evidence_20261102.tests.test_protocol import Client
    from . import technical
    runtime=FixtureRuntime(tmp_path);runtime.haiku=Client(text=text_first);runtime.haiku.verdict='PASS'
    runtime.finish('background-settlement','known')
    install_transport(lanes.Router())
    try:
        if text_first:
            technical.run(runtime)
            assert p.read(tmp_path/'technical/RESULT.json')['passed'] is True
        else:
            with pytest.raises(RuntimeError,match='transport gate failed'):technical.run(runtime)
            assert p.read(tmp_path/'technical/RESULT.json')['passed'] is False
    finally:runtime.close();install_transport(None)

def test_archive_failure_retains_original_candidate_until_explicit_local_cleanup(tmp_path):
    from .runtime import Runtime
    class FakeOwnedRuntime(Runtime,FixtureRuntime):
        __init__=FixtureRuntime.__init__
        factory=FixtureRuntime.factory
        backend=FixtureRuntime.backend
        guard=FixtureRuntime.guard
    rt=FakeOwnedRuntime(tmp_path)
    def fail_archive(*args):raise RuntimeError('synthetic export failure')
    actor=Positions(rt,{p.TASK:dict(instruction='Run a public process check.',actor_seconds=10)},
        {p.TASK:'synthetic'},material=p.read(p.HERE/'MATERIAL.json'),archive=fail_archive)
    install_transport(lanes.Router())
    try:
        with pytest.raises(RuntimeError,match='export failure'):campaign.run(rt,actor=actor)
        assert rt.resources.snapshot()['leases']
        assert all(getattr(f,'preserve_scene',False) for f in rt.factories)
        with pytest.raises(RuntimeError,match='preserved'):rt.close()
        assert rt.resources.snapshot()['leases']
    finally:
        for f in rt.factories:f.preserve_scene=False
        rt.close();install_transport(None)

def test_preflight_scripted_model_reaches_original_verifier_program_boundary(tmp_path):
    from .preflight import framework_probe
    from verifier_evidence_20261102.technical import VM,Executor
    from core.verifier_runtime import _trace
    class ProbeExecutor(Executor):
        def _run_isolated(self,interpreter,extension,code,timeout):
            assert code=='rsi-calibration-probe \'{"op":"git_workflow"}\''
            self.vm.factory.probe_count+=1
            return _trace('Synthetic public workload response')
    class ProbeVM(VM):
        def make_verifier_executor(self,vm,**kwargs):return ProbeExecutor(vm,**kwargs)
    vm=ProbeVM(tmp_path);vm.factory=SimpleNamespace(probe_count=0)
    install_transport(lanes.Router())
    try:framework_probe(vm,tmp_path/'framework')
    finally:install_transport(None)
    assert p.read(tmp_path/'framework/RESULT.json')['passed'] is True

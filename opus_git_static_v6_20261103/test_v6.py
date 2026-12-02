import copy
import hashlib
import json
import sqlite3
import threading
import time
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p,runner,campaign,analyze,runtime as v6runtime
from opus_static_value_20261102.test_lifecycle import FixtureRuntime,FixtureBackend,fixture_archive
from opus_static_value_20261102.position import Positions
from opus_transfer_hybrid_20261102.resources import resource_role
from rsi_share_v33 import lanes
from llm.client import install_transport
from rsiagent_return_v3.records import claim


class OwnDrainBackend(FixtureBackend):
    def drain(self,budget=0):
        with sqlite3.connect(self.runtime.paths['luna']) as db:
            db.execute("UPDATE calls SET state='known' WHERE id='background-settlement' AND state='pending'")
            pending=db.execute("SELECT COUNT(*) FROM calls WHERE id LIKE ? AND state='pending'",(self.position+'-%',)).fetchone()[0]
        return pending==0


class ConcurrentFixtureRuntime(FixtureRuntime):
    def __init__(self,root):
        super().__init__(root);self.position_backends={}
    def backend(self,position):
        b=OwnDrainBackend(self,position)
        with self.mutex:self.backends.append(b);self.position_backends[position]=b
        lane=lanes.Lane(position,b.chat);lane.backend=b;lane.fatal=threading.Event();return lane


def tracked(runtime,tmp_path,*,material=True,archive=fixture_archive,first_wave=None):
    state=dict(active=0,peak=0,starts=[]);lock=threading.Lock()
    class TrackedPositions(Positions):
        def __call__(self,row):
            with lock:
                state['active']+=1;state['peak']=max(state['peak'],state['active']);state['starts'].append((row['id'],time.monotonic()))
                wave=first_wave if first_wave and len(state['starts'])<=first_wave.parties else None
            try:
                if wave:wave.wait(5)  # first four must truly overlap; a fifth would raise the peak
                time.sleep(.05)
                return super().__call__(row)
            finally:
                with lock:state['active']-=1
    actor=TrackedPositions(runtime,{p.TASK:dict(instruction='Run a public process check.',actor_seconds=10)},
        {p.TASK:'synthetic-image'},material=p.read(p.HERE/'MATERIAL.json') if material else None,archive=archive)
    return actor,state


def grade_fixture(tmp_path,observed):
    def grade(rt,row,positions):
        assert not positions.vms[row['id']].closed
        assert p.read(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json')['scores_read'] is False
        claim(tmp_path/'positions'/row['id']/'SYNTHETIC_SCORE.json',dict(real_native_grade=False))
        observed.append(row['id'])
    return grade


def test_original_whole_note_and_source_receipts_bound():
    original=p.read(p.SOURCE/'AUTO_NOTES.json');m=p.read(p.HERE/'MATERIAL.json');s=p.read(p.HERE/'PROVENANCE.json')
    assert m['text']==original['text'] and m['sha256']==hashlib.sha256(m['text'].encode()).hexdigest()
    assert s['source_tokens']==sum(r['tokens'] for r in s['source_rows'])==1030571
    assert sum(r['tokens'] for r in s['source_rows'] if r['role']=='writer')==p.WRITER_TOKENS
    for path,h in s['inputs'].items():assert p.sha(path)==h


def approved(**extra):
    return dict(approved_by_user=True,run_id=p.RUN_ID,user_approval_text='synthetic authorization, local test only',
                plan_sha256=p.sha(p.HERE/'PLAN.json'),freeze_sha256='frozen',accepted_retained_unknown_ids=[],**extra)


def test_unapproved_or_mismatched_package_cannot_start():
    fake={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS}
    with pytest.raises(RuntimeError,match='User launch'):runner.validate_approval(dict(approved_by_user=False),'frozen',fake)
    auth=approved();auth['plan_sha256']='other'
    with pytest.raises(RuntimeError,match='User launch'):runner.validate_approval(auth,'frozen',fake)
    runner.validate_approval(approved(),'frozen',fake)


def test_new_unknown_requires_explicit_acceptance_and_run_id_is_single_use():
    state={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS}
    state['haiku']['unresolved']=[dict(id='new-unknown',state='unknown',reserved_tokens=1128000,reserved_usd=1.32)]
    before=copy.deepcopy(state)
    with pytest.raises(RuntimeError,match='explicit review'):runner.validate_approval(approved(),'frozen',state)
    runner.validate_approval(dict(approved(),accepted_retained_unknown_ids=['new-unknown']),'frozen',state)
    assert state==before
    state['haiku']['unresolved'][0]['state']='pending'
    with pytest.raises(RuntimeError,match='Unexpected'):runner.validate_approval(approved(),'frozen',state)
    used={k:dict(own_calls=0,unresolved=[]) for k in p.LEDGERS};used['luna']['own_calls']=1
    with pytest.raises(RuntimeError,match='already used'):runner.validate_approval(approved(),'frozen',used)


def test_six_positions_four_at_once_frozen_order_and_material_only_in_M(tmp_path):
    rt=ConcurrentFixtureRuntime(tmp_path);actor,state=tracked(rt,tmp_path,first_wave=threading.Barrier(4));observed=[]
    install_transport(lanes.Router())
    try:
        result=campaign.run(rt,actor=actor,grade=grade_fixture(tmp_path,observed),stagger=.02)
        assert result==[r['id'] for r in p.positions()] and sorted(observed)==sorted(result)
        assert state['peak']==4
        assert [x[0] for x in state['starts']]==[r['id'] for r in p.positions()]
        times=[x[1] for x in state['starts']]
        assert all(b-a>=.02 for a,b in zip(times,times[1:]))
        assert rt.resources.snapshot()['leases']==[] and not rt.stop.is_set()
        wire=[json.loads(x) for x in (tmp_path/'FIXTURE_WIRE.jsonl').read_text().splitlines()]
        for r in p.positions():
            first=next(x for x in wire if x['position']==r['id'] and x['ordinal']==1)
            assert (p.read(p.HERE/'MATERIAL.json')['text'] in first['user'])==(r['arm']=='M')
        schedule=[json.loads(x) for x in (tmp_path/'SCHEDULE.jsonl').read_text().splitlines()]
        assert [x['position'] for x in schedule if x['kind']=='position_start']==[r['id'] for r in p.positions()]
    finally:rt.close();install_transport(None)
    assert rt.resources.snapshot()['runs']==[]


def test_position_failure_stops_unstarted_positions_and_keeps_failure(tmp_path):
    rt=ConcurrentFixtureRuntime(tmp_path);started=[]
    def actor(row):
        started.append(row['id'])
        if row['id']=='p1-N':raise RuntimeError('synthetic first position failure')
        while not rt.stop.is_set():time.sleep(.01)
        raise RuntimeError('Original run deadline/stop reached')
    try:
        with pytest.raises(RuntimeError,match='synthetic'):campaign.run(rt,actor=actor,stagger=.01)
        assert rt.stop.is_set() and 'p3-M' not in started and len(started)<=4
    finally:rt.close()


def test_score_failure_stops_run_after_lock(tmp_path):
    rt=ConcurrentFixtureRuntime(tmp_path);actor,_=tracked(rt,tmp_path);graded=[]
    def fail_grade(r,row,positions):
        assert p.read(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json')['scores_read'] is False
        graded.append(row['id']);raise RuntimeError('synthetic original grading failure')
    install_transport(lanes.Router())
    try:
        with pytest.raises(RuntimeError,match='grading failure'):campaign.run(rt,actor=actor,grade=fail_grade,stagger=.01)
        assert rt.stop.is_set() and 1<=len(graded)<=4
        assert rt.resources.snapshot()['leases']==[]
    finally:rt.close();install_transport(None)


def test_archive_failure_retains_original_candidate(tmp_path):
    class Owned(v6runtime.Runtime,ConcurrentFixtureRuntime):
        __init__=ConcurrentFixtureRuntime.__init__
        factory=FixtureRuntime.factory
        backend=ConcurrentFixtureRuntime.backend
        guard=FixtureRuntime.guard
    rt=Owned(tmp_path)
    def fail_archive(*args):raise RuntimeError('synthetic export failure')
    actor,_=tracked(rt,tmp_path,archive=fail_archive)
    install_transport(lanes.Router())
    try:
        with pytest.raises(RuntimeError,match='export failure'):campaign.run(rt,actor=actor,stagger=.01,rows=p.positions()[:1])
        assert rt.resources.snapshot()['leases']
        assert all(getattr(f,'preserve_scene',False) for f in rt.factories)
        with pytest.raises(RuntimeError,match='preserved'):rt.close()
    finally:
        for f in rt.factories:f.preserve_scene=False
        rt.close();install_transport(None)


def test_start_gate_keeps_order_and_spacing_with_out_of_order_threads():
    clock=[0.];gate=campaign.StartGate(3,40,clock=lambda:clock[0],sleep=lambda s:clock.__setitem__(0,clock[0]+s))
    order=[]
    def go(i):gate.wait(i,lambda:None);order.append((i,clock[0]))
    threads=[threading.Thread(target=go,args=(i,)) for i in (2,1,0)]
    for t in threads:t.start()
    for t in threads:t.join(5)
    assert [i for i,_ in order]==[0,1,2]
    assert all(b-a>=40 for (_,a),(_,b) in zip(order,order[1:]))


def test_resources_admit_four_actors_and_four_verifiers_only(tmp_path):
    res=v6runtime.Resources(tmp_path/'r.sqlite','cap-test',pressure_guard=lambda:None)
    res.register('cap-test','opus')
    leases=[]
    with resource_role('actor'):
        for i in range(4):leases.append(res.acquire('cap-test',f'a{i}',2048,timeout=0))
        with pytest.raises(TimeoutError):res.acquire('cap-test','a5',2048,timeout=0)
    with resource_role('verifier'):
        for i in range(4):leases.append(res.acquire('cap-test',f'v{i}',2048,timeout=0))
        with pytest.raises(TimeoutError):res.acquire('cap-test','v5',2048,timeout=0)
    with resource_role('actor'):
        with pytest.raises(ValueError):res.acquire('cap-test','bad',1024,timeout=0)
    assert 4*v6runtime.RESERVATION_MB['actor']+4*v6runtime.RESERVATION_MB['verifier']<=v6runtime.VM_GIB*1024-v6runtime.SYSTEM_MB
    for lease in leases:res.release(lease)
    assert res.snapshot()['leases']==[]


def rows_with(n=1000000,m=500000):
    return [dict(r,reward=1,native_original_candidate=True,tokens=n if r['arm']=='N' else m,
                 actor_tokens=(n if r['arm']=='N' else m)//2) for r in p.positions()]

KW=dict(writer_tokens=p.WRITER_TOKENS,source_tokens=1030571,technical_tokens=20000,accounting_complete=True,cleanup_passed=True)

@pytest.mark.parametrize('case',['none','failure','missing','risk','cleanup','one_pair','small'])
def test_receiver_gate_does_not_reward_failure_or_incompleteness(case):
    rows=rows_with();kw=dict(KW)
    if case=='failure':rows[1]['reward']=0
    if case=='missing':rows.pop()
    if case=='risk':kw['accounting_complete']=False
    if case=='cleanup':kw['cleanup_passed']=False
    if case=='one_pair':rows[1]['tokens']=1100000
    if case=='small':rows=rows_with(1000000,900000)
    result=analyze.decision(rows,**kw)
    assert result['passed'] is (case=='none')


def test_primary_excludes_old_source_but_secondary_reports_it():
    gate=analyze.decision(rows_with(700000,350000),**KW)
    assert gate['passed'] and gate['receiver_saving']==pytest.approx(1-(1050000+p.WRITER_TOKENS)/2100000)
    full=gate['secondary']['full_cost_saving_including_source_once']
    assert full==pytest.approx(1-(1050000+1030571+20000)/2100000) and gate['secondary']['full_cost_10pct'] is False
    assert gate['secondary']['break_even_receivers_for_source']==pytest.approx(1030571/350000)
    assert gate['secondary']['actor_only_tokens']=={'N':1050000,'M':525000}
    sens=analyze.decision(rows_with(700000,350000),prior_interrupted_tokens=p.PRIOR_INTERRUPTED_TOKENS,**KW)
    assert sens['secondary']['prior_interruption_sensitivity_saving']<full


def test_unknown_position_cost_is_null_with_explicit_reserved_risk():
    calls=[dict(provider='luna',state='known',actual_tokens=30,estimated_usd=.01,reserved_tokens=100,reserved_usd=.1),
           dict(provider='haiku',state='unknown',actual_tokens=None,estimated_usd=None,reserved_tokens=1128000,reserved_usd=1.32)]
    cost=analyze.position_cost(calls)
    assert cost['tokens'] is None and cost['actor_tokens'] is None and cost['known_tokens']==30
    assert cost['tokens_plus_risk']==1128030 and cost['usd_plus_risk']==pytest.approx(1.33)
    rows=rows_with();rows[1]['tokens']=None
    gate=analyze.decision(rows,**dict(KW,accounting_complete=False))
    assert gate['M_tokens'] is None and gate['receiver_saving'] is None and not gate['passed']


def test_disk_receipt_is_required_to_match_durable_ledger(monkeypatch,tmp_path):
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


def test_plan_fixes_six_positions_four_at_once_and_budget_covers_reservations():
    plan=p.plan();assert len(plan['positions'])==6 and {x['arm'] for x in plan['positions']}=={'N','M'}
    assert plan['concurrent_positions']==4 and plan['verifier_per_position'] and plan['no_live']
    worst=4*max(1.32,.306)
    assert p.LIMITS['budget_usd']>=worst+1 and p.LIMITS['max_tokens']>=4*1178000+6000000
    assert p.LIMITS['max_requests']==600 and p.RUN_ID=='opus-git-static6' and not p.OUTPUT.exists()


def owner_setup(monkeypatch,tmp_path,*,admission_ok=True,vm_memory=6,failure='none'):
    import opus_transfer_hybrid_20261102.transport as providers
    import opus_resource_admission_v2_20261103.admission as pressure
    from . import preflight,technical,diagnostics
    root=tmp_path/'run';monkeypatch.setattr(p,'OUTPUT',root);monkeypatch.setattr(p,'ADMISSION_ROOT',tmp_path/'admission')
    locks=[tmp_path/'lock1',tmp_path/'lock2']
    for f in locks:f.write_text('')
    monkeypatch.setattr(runner,'LOCKS',locks);monkeypatch.setattr(runner,'verify_package',lambda:'frozen')
    state={k:dict(own_calls=0,unresolved=[],historical=[]) for k in p.LEDGERS}
    monkeypatch.setattr(runner,'ledger_state',lambda:state)
    auth=tmp_path/'approved.json';auth.write_text(json.dumps(approved()))
    def baseline(*a,**k):
        if not admission_ok:raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
        return {'passed':True}
    monkeypatch.setattr(pressure,'host_baseline',baseline)
    calls=[];constructed=[];scientific=[]
    def shell(args,**kwargs):
        calls.append(tuple(args))
        if args[1]=='status':return SimpleNamespace(returncode=1,stdout='',stderr='tb2 not running')
        if args[1]=='list':return SimpleNamespace(returncode=0,stdout=json.dumps(dict(name='tb2',status='Running',memory=vm_memory*1024**3,cpus=6)),stderr='')
        return SimpleNamespace(returncode=0,stdout='',stderr='')
    monkeypatch.setattr(runner.subprocess,'run',shell)
    monkeypatch.setattr(runner.subprocess,'Popen',lambda *a,**k:SimpleNamespace(terminate=lambda:None,wait=lambda **k:None))
    monkeypatch.setattr(runner.signal,'signal',lambda *a:None)
    monkeypatch.setattr(pressure,'PressureMonitor',lambda *a:SimpleNamespace(start=lambda:None,close=lambda:None,settle=lambda *a:{'passed':True}))
    def make(*args,**kw):
        rt=FixtureRuntime(args[0]);rt.finish('background-settlement','known');return rt
    monkeypatch.setattr(v6runtime,'Runtime',make)
    def qualify(rt):
        if failure=='preflight':raise RuntimeError('synthetic preflight failure')
        claim(rt.root/'PREFLIGHT.json',dict(passed=True,synthetic=True))
    monkeypatch.setattr(preflight,'run',qualify)
    monkeypatch.setattr(providers,'create_clients',lambda *a,**k:(constructed.append(True),SimpleNamespace(opener=None),None))
    monkeypatch.setattr(diagnostics,'install',lambda *a:None)
    def transport(rt):
        if failure=='technical':raise RuntimeError('synthetic transport failure')
    monkeypatch.setattr(technical,'run',transport)
    def run(rt):scientific.append(True);return [x['id'] for x in p.positions()]
    monkeypatch.setattr(campaign,'run',run)
    return auth,root,calls,constructed,scientific


def test_noisy_host_leaves_run_identity_unused(monkeypatch,tmp_path):
    auth,root,calls,constructed,scientific=owner_setup(monkeypatch,tmp_path,admission_ok=False)
    assert runner.main(auth)==1
    assert not root.exists() and not constructed and not scientific
    assert all(c[1]=='status' for c in calls)
    failures=list((tmp_path/'admission').glob('*/FAILURE.json'))
    assert len(failures)==1 and p.read(failures[0])['run_identity_unused'] is True


@pytest.mark.parametrize('failure,vm_memory',[('none',6),('preflight',6),('technical',6),('vm',10)])
def test_owner_cleanup_and_model_boundary(monkeypatch,tmp_path,failure,vm_memory):
    auth,root,calls,constructed,scientific=owner_setup(monkeypatch,tmp_path,vm_memory=vm_memory,failure=failure)
    code=runner.main(auth)
    assert code==(0 if failure=='none' else 1)
    assert bool(constructed)==(failure not in ('preflight','vm'))
    assert bool(scientific)==(failure=='none')
    assert any(x[1]=='stop' for x in calls) and p.read(root/'CLEANUP.json')['passed'] is True
    assert p.read(root/'WORK_START.json')['host_admission']['result']=={'passed':True}
    starts=[c for c in calls if c[1]=='start'];assert starts and starts[0][-4:]==('--cpu','6','--memory','6')


def test_technical_gate_uses_receiving_task_image_not_excluded_marker_image():
    from . import technical
    exclusions=p.read(p.ROOT/'cleanup_followup_20261103/TASK_EXCLUSIONS.json')
    excluded={t for k in ('security','bio') for t in exclusions[k]['tasks']}
    assert technical.IMAGE==p.IMAGE and p.TASK not in excluded
    src=(p.HERE/'technical.py').read_text()
    assert 'dd4e118d9bc6' not in src and "mkdir -p /app && cat > '+MARKER_PATH" in src

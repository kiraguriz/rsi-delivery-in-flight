"""Full original Actor/Verifier loop with deterministic local replies and VM seam.

No network, real VM, hidden grading or experimental-model calls. Real resource
leases, SQLite request state, public locks, phase barrier and cleanup are used.
Synthetic grading is explicitly marked and never reported as a task score.
"""
import hashlib
from contextlib import nullcontext
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from opus_transfer_hybrid_20261102.runtime import Runtime
from opus_transfer_hybrid_20261102.resources import resource_role
from opus_transfer_live_20261102.mechanism import CURRENT
from rsiagent_return_v3.tests.test_adapters import FakeVM
from rsiagent_return_v3.records import claim, event
from rsi_share_v33 import lanes
from llm.client import install_transport
from . import lifecycle
from .position import Positions,FixedDelivery

LIMITS=dict(budget_usd=3,max_requests=400,max_tokens=4000000)
ROWS=[dict(id=n,arm=n if n!='source' else 'source',task='fixture',seed_label=101)
      for n in ('source','N','M')]


class FixtureVM(FakeVM):
    def __init__(self,factory,lease):super().__init__(factory);self.lease=lease
    def close(self):
        if not self.closed:self.factory.runtime.resources.release(self.lease)
        super().close()


class FixtureFactory:
    def __init__(self,runtime,position):self.runtime,self.position=runtime,position;self.vms=[]
    def create(self,image,**kwargs):
        with resource_role('actor'):
            lease=self.runtime.resources.acquire(self.runtime.run_id,'fixture-'+self.position,2048,timeout=0)
        vm=FixtureVM(self,lease);self.vms.append(vm);return vm
    def close(self):
        for vm in self.vms:vm.close()


class FixtureBackend:
    def __init__(self,runtime,position):self.runtime,self.position=runtime,position;self.counts={}
    def chat(self,**kwargs):
        role='verifier' if kwargs['model']=='rsi/verifier' else 'actor'
        n=self.counts.get(role,0)+1;self.counts[role]=n
        rid=self.position+'-'+role+'-'+str(n)
        self.runtime.insert(rid,'pending')
        if role=='actor':
            delivery=CURRENT.get();user=delivery.inject(kwargs['user'])
            event(self.runtime.root/'FIXTURE_WIRE.jsonl','local_request',position=self.position,
                ordinal=n,user=user,actual_http=False)
            if self.position=='N' and n==1:
                self.runtime.sibling_pending.set()
                if not self.runtime.source_finished.wait(5):raise AssertionError('Source did not finish while sibling pending')
            if self.position=='source' and n==1:
                if not self.runtime.sibling_pending.wait(5):raise AssertionError('No concurrent sibling request')
            if n==1:answer=dict(program=dict(lang='bash',code='printf fixture'))
            else:answer=dict(done=dict(checks=[dict(desc='Public process witness',probe='ps -eo pid,comm | head -n 5 && echo PASS')]))
        else:
            if n==1:answer=dict(program=dict(lang='bash',code='printf independent'))
            else:answer=dict(program=dict(lang='verifier-report',code='VERDICT: PASS\nSynthetic public observation only.'))
        self.runtime.finish(rid,'known')
        return json.dumps(answer)
    def drain(self,budget=0):
        with sqlite3.connect(self.runtime.paths['luna']) as db:
            db.execute("UPDATE calls SET state='known' WHERE id='background-settlement' AND state='pending'")
        event(self.runtime.root/'LIFECYCLE.jsonl','fixture_backend_drained',position=self.position)
        return not any(x['state']=='pending' for x in lifecycle.unresolved(self.runtime))


class FixtureRuntime(Runtime):
    def __init__(self,root):
        super().__init__(root,'fixture-only',limits=LIMITS,deadline=time.time()+30,
            clients=(None,None),pressure_guard=lambda:None)
        self.paths={p:Path(root)/(p+'.sqlite') for p in ('luna','haiku')}
        for path in self.paths.values():
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE calls(id TEXT PRIMARY KEY,run_id TEXT,state TEXT,reserved_tokens INTEGER,reserved_usd REAL)')
        self.combined=SimpleNamespace(paths=self.paths)
        self.sibling_pending=threading.Event();self.source_finished=threading.Event()
        self.insert('background-settlement','pending')
    def insert(self,rid,state):
        with sqlite3.connect(self.paths['luna']) as db:
            db.execute('INSERT INTO calls VALUES(?,?,?,?,?)',(rid,self.run_id,state,1178000,.306))
    def finish(self,rid,state):
        with sqlite3.connect(self.paths['luna']) as db:db.execute('UPDATE calls SET state=? WHERE id=?',(state,rid))
    def factory(self,position):
        f=FixtureFactory(self,position)
        with self.mutex:self.factories.append(f)
        return f
    def backend(self,position):
        b=FixtureBackend(self,position)
        with self.mutex:self.backends.append(b)
        lane=lanes.Lane(position,b.chat);lane.backend=b;lane.fatal=threading.Event();return lane


def fixture_archive(vm,root,label):
    assert not vm.closed
    claim(root/(label+'.json'),dict(fixture_only=True,live_vm_open=True,real_filesystem_archive=False))


class LifecycleTests(unittest.TestCase):
    def execute(self,root,*,unknown=False,grade_failure=False,archive_failure=False,bad_lock=False,
                bad_state='unknown',false_drain=False):
        rt=FixtureRuntime(root);text='Observed source evidence, not a target answer.'
        material=dict(text=text,sha256=hashlib.sha256(text.encode()).hexdigest(),frozen_at=time.time()-1)
        def archive(*args):
            if archive_failure:raise RuntimeError('Synthetic archive failure')
            fixture_archive(*args)
        actor=Positions(rt,{'fixture':dict(instruction='Run the public fixture command and verify its process.',actor_seconds=10)},
            {'fixture':'synthetic-image'},material=material,archive=archive)
        scores=[];before=lifecycle.position_finished
        def completed(runtime):
            try:
                if unknown and (runtime.root/'positions/source/PUBLIC_LOCK.json').exists():
                    runtime.finish('background-settlement',bad_state)
                before(runtime)
            finally:
                if (runtime.root/'positions/source/PUBLIC_LOCK.json').exists():runtime.source_finished.set()
        def public(outcomes):
            assert not lifecycle.unresolved(rt)
            assert set(outcomes)=={'source','N','M'}
            assert all(x==dict(state='actor_ended',actor_status='done') for x in outcomes.values())
            lock=dict(scores_read=bad_lock,fixture_only=True)
            claim(rt.root/'PUBLIC_REVIEW.json',lock);return lock
        def grade(row,outcome):
            assert not lifecycle.unresolved(rt)
            assert (rt.root/'PUBLIC_REVIEW.json').exists() and not actor.vms[row['id']].closed
            assert (rt.root/'positions'/row['id']/'PUBLIC_LOCK.json').exists()
            if grade_failure:raise RuntimeError('Synthetic grading failure')
            scores.append(row['id']);claim(rt.root/'positions'/row['id']/'SYNTHETIC_SCORE.json',dict(fixture_only=True))
            return dict(fixture_only=True)
        install_transport(lanes.Router())
        try:
            drain_patch=patch.object(FixtureBackend,'drain',lambda self,budget:True) if false_drain else nullcontext()
            with patch.object(lifecycle,'position_finished',completed),drain_patch:
                result=lifecycle.run_phase(rt,ROWS,actor,public,grade,workers=3)
            return rt,result,scores
        finally:
            rt.source_finished.set();install_transport(None)

    def test_full_framework_pending_then_drain_public_lock_grade_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);rt,result,scores=self.execute(root)
            self.assertEqual(scores,['N','M']);self.assertEqual(lifecycle.unresolved(rt),[])
            events=[json.loads(x) for x in (root/'LIFECYCLE.jsonl').read_text().splitlines()]
            checks=[x for x in events if x['kind']=='position_return_check']
            self.assertTrue(any(x['sibling_pending_allowed'] and any(r['id']=='N-actor-1' and r['state']=='pending' for r in x['unresolved']) for x in checks))
            kinds=[x['kind'] for x in events]
            self.assertLess(kinds.index('drain_started'),kinds.index('public_locked'))
            self.assertLess(kinds.index('public_locked'),kinds.index('graded'))
            self.assertEqual(rt.resources.snapshot()['leases'],[]);self.assertEqual(rt.resources.snapshot()['runs'],[])
            wire=[json.loads(x) for x in (root/'FIXTURE_WIRE.jsonl').read_text().splitlines()]
            first={x['position']:x['user'] for x in wire if x['ordinal']==1}
            self.assertIn('Observed source evidence',first['M']);self.assertNotIn('Observed source evidence',first['N'])
            self.assertTrue(all(vm.closed for f in rt.factories for vm in f.vms))
    def test_unknown_retains_risk_prevents_scores_and_cleans_resources(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(RuntimeError,'Unknown or missing usage'):self.execute(root,unknown=True)
            self.assertFalse(list(root.rglob('SYNTHETIC_SCORE.json')))
            c=json.loads((root/'CLEANUP.json').read_text());self.assertTrue(c['resource_cleanup_passed'])
            with sqlite3.connect(root/'luna.sqlite') as db:
                row=db.execute("SELECT state,reserved_tokens,reserved_usd FROM calls WHERE id='background-settlement'").fetchone()
            self.assertEqual(row,('unknown',1178000,.306))
    def test_native_grade_failure_is_retained_and_cleanup_runs(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(RuntimeError,'Synthetic grading failure'):self.execute(root,grade_failure=True)
            self.assertTrue(json.loads((root/'CLEANUP.json').read_text())['resource_cleanup_passed'])
            self.assertEqual(json.loads((root/'FAILURE.json').read_text())['detail'],'Synthetic grading failure')
    def test_score_already_read_cannot_pass_public_lock(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(RuntimeError,'Public lock must precede scoring'):self.execute(root,bad_lock=True)
            self.assertFalse(list(root.rglob('SYNTHETIC_SCORE.json')))
    def test_backend_drain_claim_cannot_hide_durable_pending(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(RuntimeError,'Durable requests remain unresolved'):self.execute(root,false_drain=True)
            self.assertFalse(list(root.rglob('SYNTHETIC_SCORE.json')))
            self.assertTrue(json.loads((root/'CLEANUP.json').read_text())['resource_cleanup_passed'])
            self.assertFalse(json.loads((root/'DRAIN.json').read_text())['passed'])
    def test_missing_usage_stops_grading_without_rewriting_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(RuntimeError,'Unknown or missing usage'):self.execute(root,unknown=True,bad_state='known_missing_usage')
            self.assertFalse(list(root.rglob('SYNTHETIC_SCORE.json')))
            with sqlite3.connect(root/'luna.sqlite') as db:
                self.assertEqual(db.execute("SELECT state FROM calls WHERE id='background-settlement'").fetchone()[0],'known_missing_usage')
    def test_archive_failure_still_closes_all_resources(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(RuntimeError,'Synthetic archive failure'):self.execute(root,archive_failure=True)
            self.assertFalse(list(root.rglob('SYNTHETIC_SCORE.json')))
            self.assertTrue(json.loads((root/'CLEANUP.json').read_text())['resource_cleanup_passed'])
    def test_memory_cannot_be_injected_after_request_and_relabelled_as_early(self):
        with tempfile.TemporaryDirectory() as d:
            material=dict(text='initial note',sha256=hashlib.sha256(b'initial note').hexdigest(),frozen_at=time.time()-1)
            delivery=FixedDelivery(dict(id='M',arm='M'),Path(d),material)
            body=delivery.inject('task')
            material.update(text='late note',sha256=hashlib.sha256(b'late note').hexdigest())
            delivery.program(1,'public program','bash')
            self.assertIn('initial note',body);self.assertNotIn('late note',body)
            decision=json.loads((Path(d)/'DECISIONS.jsonl').read_text())
            self.assertEqual(decision['available_from_prior_request'],[hashlib.sha256(b'initial note').hexdigest()])
            self.assertNotIn('late note',delivery.inject('observation'))


if __name__=='__main__':unittest.main()

import copy
import json
from pathlib import Path
import tempfile
import unittest
from . import validator as v
from .telemetry import save,host_delta

PLAN=v.load(v.HERE/'PLAN.json')

def frame(n=0,available=3000000,pressure=1,swap=0,oom=0):
    return {'monotonic':n*5,'host':{'valid':True,'page_size':16384,'pages':{'Swapins':swap,'Swapouts':0},'pressure_level':pressure},
        'guest':{'valid':True,'meminfo_kB':{'MemAvailable':available},'vmstat':{'oom_kill':0},'memory_psi':{'full':{'avg10':0}},
            'containers':[{'id':str(i),'name':'capacity-v1-fake-'+str(i),'memory.current':1048576000,
            'memory.peak':1048576000,'memory.events':{'oom':oom,'oom_kill':0}} for i in range(8)]}}

def stages(slowdown=1.1):
    result=[]
    for group in PLAN['cpu_sequence']:
        slots=range(8) if group=='all' else range(4) if group=='a' else range(4,8)
        result.append({'mode':'cpu','group':group,'workers':{str(i):{'units_per_s':100/slowdown if group=='all' else 100} for i in slots}})
    for target in PLAN['memory_targets_mib']:
        result.append({'mode':'memory','target_mib':target,'workers':{str(i):{'rss_bytes':target*1048576} for i in range(8)}})
    return result

def spec(name='capacity-v1-test-0',run='capacity-probe01'):
    return {'Name':'/'+name,'Config':{'Labels':{v.LABEL:run}},
        'HostConfig':{'Memory':2147483648,'NanoCpus':1000000000,'MemorySwap':2147483648,'NetworkMode':'none'}}

class Gates(unittest.TestCase):
    def test_between_opus_groups_is_not_handover(self):
        s={'stage':'running','runs':{'opus-s4':{'state':'running'}},'request_resources':{'slots':0},'containers':{'leases':[],'runs':[]}}
        with self.assertRaises(RuntimeError):v.idle_status(s)
    def test_closed_but_inflight_is_not_handover(self):
        s={'stage':'closed','finished_utc':'now','runs':{'opus-s4':{'state':'finished'}},'request_resources':{'slots':1},'containers':{}}
        with self.assertRaises(RuntimeError):v.idle_status(s)
    def test_closed_and_quiescent(self):
        v.idle_status({'stage':'closed','finished_utc':'now','runs':{'opus-s4':{'state':'finished'}},'request_resources':{'slots':0},'containers':{}})
    def test_profile_specific_stopped_message(self):
        self.assertTrue(v.stopped({'returncode':1,'stdout':'','stderr':'colima [profile=tb2] is not running'}))
        self.assertFalse(v.stopped({'returncode':1,'stdout':'','stderr':'connection timeout'}))
    def test_native_limits_not_lowered(self):
        s=spec();v.inspect_spec(s,'capacity-probe01');s['HostConfig']['Memory']=256*1048576
        with self.assertRaises(RuntimeError):v.inspect_spec(s,'capacity-probe01')
    def test_single_query_failure_does_not_abort(self):
        bad={'host':{'valid':False},'guest':{'valid':False}}
        self.assertIsNone(v.abort_reason([frame(),bad],PLAN))
        self.assertEqual(v.abort_reason([bad,bad,bad],PLAN),'consecutive_probe_failures')
    def test_guard_stops_pressure_and_oom(self):
        self.assertEqual(v.abort_reason([frame(available=1000)],PLAN),'guest_memory_headroom')
        self.assertEqual(v.abort_reason([frame(oom=1)],PLAN),'container_oom')
        self.assertIsNone(v.abort_reason([frame(pressure=4)],PLAN))
        self.assertEqual(v.abort_reason([frame(pressure=4),frame(1,pressure=4)],PLAN),'host_critical_pressure')
    def test_swap_gate_uses_flow(self):
        frames=[frame(i,swap=i*20000) for i in range(4)]
        self.assertEqual(v.abort_reason(frames,PLAN),'host_swap_pressure')
        self.assertIsNone(v.abort_reason([frame(i,swap=9000000) for i in range(4)],PLAN))
    def test_stable_fake_assessment_passes(self):
        self.assertTrue(v.assess([frame(i) for i in range(20)],stages(),PLAN)['passed'])
    def test_idle_containers_are_not_enough(self):
        self.assertFalse(v.assess([frame(i) for i in range(20)],[],PLAN)['passed'])
    def test_cpu_contention_is_failure(self):
        out=v.assess([frame(i) for i in range(20)],stages(1.4),PLAN)
        self.assertFalse(out['passed']);self.assertIn('cpu_contention_slot_0',out['reasons'])
    def test_missing_peak_data_is_not_success(self):
        frames=[frame(i) for i in range(20)]
        for f in frames:f['guest']['containers']=[]
        self.assertIn('eight_containers_not_measured',v.assess(frames,stages(),PLAN)['reasons'])
    def test_nonresident_allocations_fail(self):
        s=stages();s[-1]['workers']['0']['rss_bytes']=1024
        self.assertIn('memory_target_not_resident',v.assess([frame(i) for i in range(20)],s,PLAN)['reasons'])

class FakeProbe(v.Probe):
    """Exercise actual creation/staging/cleanup sequencing without any container API."""
    def __init__(self,out,foreign=False):
        super().__init__(PLAN,out,run=lambda *a,**kw:(_ for _ in ()).throw(AssertionError('Unexpected real command')))
        self.rows={};self.calls=[];self.foreign=foreign
    def call(self,args,timeout=30,check=True):
        self.calls.append(args);a=args[3:];action=a[0] if len(a) else ''
        if action=='create':
            name=a[a.index('--name')+1];self.rows[name]=spec(name)
        elif action=='start':
            slot=int(a[1].split('-')[-1]);save(self.out/'workers'/str(slot)/'READY.json',{'fake':True})
        elif action=='rm':self.rows.pop(a[-1])
        return {'returncode':0,'stdout':'','stderr':'','seconds':0}
    def inventory(self):
        return [{'Names':n} for n in self.rows]
    def inspect(self,name):return self.rows[name]
    def tick(self):
        self.frames.append(frame(len(self.frames)))
        for slot in range(8):
            path=self.out/'control'/(str(slot)+'.json')
            if not path.exists():continue
            c=v.load(path)
            save(self.out/'workers'/str(slot)/(c['id']+'.json'),{'units_per_s':100,'rss_bytes':c['target_mib']*1048576})

class Lifecycle(unittest.TestCase):
    def test_complete_fake_run_creates_only_eight_then_removes_all(self):
        with tempfile.TemporaryDirectory() as td:
            p=FakeProbe(Path(td));images={r['task']:{'id':'sha256:fake'} for r in PLAN['containers']}
            p.create_all(images)
            for n,g in enumerate(PLAN['cpu_sequence']):p.stage('cpu'+str(n),g,'cpu',45)
            for n,(m,s) in enumerate(zip(PLAN['memory_targets_mib'],PLAN['memory_stage_seconds'])):p.stage('mem'+str(n),'all','memory',s,m)
            self.assertTrue(v.assess(p.frames,p.stages,PLAN)['passed'])
            result=p.cleanup();self.assertTrue(result['own_containers_absent']);self.assertEqual(len(p.owned),8)
            self.assertEqual(sum('create' in c for c in p.calls),8)
    def test_cleanup_never_removes_foreign_or_stops_shared_vm(self):
        with tempfile.TemporaryDirectory() as td:
            p=FakeProbe(Path(td));name='capacity-v1-test-0';p.owned[name]=0
            p.rows[name]=spec(name,run='someone-else');p.rows['shared-opus-live']=spec('shared-opus-live',run='opus')
            result=p.cleanup();self.assertTrue(result['errors']);self.assertEqual(len(p.rows),2)
            self.assertFalse(any('rm' in c or v.COLIMA in c for c in p.calls))
    def test_owned_bad_limits_still_cleaned(self):
        with tempfile.TemporaryDirectory() as td:
            p=FakeProbe(Path(td));name='capacity-v1-test-0';p.owned[name]=0;p.rows[name]=spec(name)
            p.rows[name]['HostConfig']['Memory']=123
            self.assertTrue(p.cleanup()['own_containers_absent'])

if __name__=='__main__':unittest.main()

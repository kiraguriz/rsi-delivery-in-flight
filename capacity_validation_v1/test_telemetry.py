import json
import unittest
from . import telemetry as t

def reply(stdout='',returncode=0):return dict(stdout=stdout,stderr='',returncode=returncode,seconds=.01)
def frame(at=0,available=100,swap=0,rows=()):
    return dict(monotonic=at,host=dict(valid=True,page_size=16384,pages={'Swapins':swap,'Swapouts':0},pressure_level=1),
                guest=dict(valid=True,meminfo_kB={'MemAvailable':available},containers=list(rows)))

class TelemetryTests(unittest.TestCase):
    def test_actual_swap_deltas_not_occupancy(self):
        self.assertEqual(t.host_delta(frame(),frame(2,swap=128))['swap_IO_MiB_per_s'],1)
        self.assertEqual(t.host_delta(frame(),frame(2))['swap_IO_MiB_per_s'],0)
    def test_bad_delta_not_reported_zero(self):
        self.assertIsNone(t.host_delta(frame(3),frame(2)))
        self.assertIsNone(t.host_delta(frame(swap=20),frame(2,swap=1)))
        self.assertIsNone(t.host_delta({'host':{'valid':False}},frame(2)))
    def test_zero_guest_available_is_preserved(self):
        self.assertEqual(t.aggregate([frame(available=0),frame(2,available=100)])['guest_min_available_bytes'],0)
    def test_peak_retained_when_container_disappears(self):
        row={'id':'abc','name':'task','memory.current':200,'memory.peak':300,'memory.events':{'oom':1,'oom_kill':0}}
        missing={'id':'abc','name':'task','missing':True}
        out=t.aggregate([frame(rows=[row]),frame(2,rows=[missing])])
        self.assertEqual(out['containers']['abc']['max_kernel_peak_bytes'],300)
        self.assertEqual(out['containers']['abc']['oom'],1)
    def test_read_failure_is_recorded_not_action(self):
        seen=[]
        def run(args,**kw):seen.append(args);return reply(returncode=1)
        out=t.sample(run)
        self.assertFalse(out['host']['valid']);self.assertFalse(out['guest']['valid'])
        self.assertTrue(all('stop' not in a and 'kill' not in a and 'exec' not in a for a in seen))
    def test_guest_probe_uses_vm_not_task_exec(self):
        seen=[]
        def run(args,**kw):
            seen.append(args)
            if 'ps' in args:return reply(json.dumps({'Names':'shared-opus-test','ID':'a'*12}))
            if 'inspect' in args:return reply('a'*64+' 123 /shared-opus-test')
            return reply(json.dumps({'valid':True,'containers':[]}))
        self.assertTrue(t.guest_snapshot(run)['valid'])
        self.assertEqual(len(seen),3);self.assertIn('ssh',seen[-1]);self.assertNotIn('exec',seen[-1])
    def test_host_parse(self):
        out=t.parse_vm_stat('Mach Virtual Memory Statistics: (page size of 16384 bytes)\nSwapins: 32.\nPages free: 500.\n')
        self.assertEqual(out,{'page_size':16384,'pages':{'Swapins':32,'Pages free':500}})

if __name__=='__main__':unittest.main()

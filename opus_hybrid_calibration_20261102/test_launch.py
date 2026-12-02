import tempfile
import time
import unittest
from .launch import Runtime
from . import protocol as p


class CleanupOrderTest(unittest.TestCase):
    def test_dependent_image_factories_close_child_before_parent(self):
        closed=[]
        class Factory:
            def __init__(self,name,dependency=None):self.name=name;self.dependency=dependency
            def close(self):
                if self.dependency and self.dependency not in closed:raise RuntimeError('Dependent image remains')
                closed.append(self.name)
        with tempfile.TemporaryDirectory() as d:
            runtime=Runtime(d,'synthetic',limits=p.LIMITS,deadline=time.time()+3600,
                pressure_guard=lambda:None,clients=(None,None))
            runtime.factories=[Factory('base','candidate'),Factory('candidate','verifier'),Factory('verifier')]
            result=runtime.close()
            self.assertEqual(closed,['verifier','candidate','base'])
            self.assertEqual(result['leases'],[]);self.assertEqual(result['runs'],[])


if __name__=='__main__':unittest.main()

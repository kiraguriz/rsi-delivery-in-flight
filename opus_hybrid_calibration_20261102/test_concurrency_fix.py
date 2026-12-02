from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from .concurrency_fix import failed_requests
from .runner import own_unsettled


class ConcurrentFinishTest(unittest.TestCase):
    def test_completed_position_does_not_abort_normal_sibling_but_unknown_stops(self):
        with tempfile.TemporaryDirectory() as d:
            paths={a:Path(d)/(a+'.sqlite') for a in ('luna','haiku')}
            for path in paths.values():
                with sqlite3.connect(path) as db:
                    db.execute('CREATE TABLE calls(id TEXT,run_id TEXT,state TEXT)')
            # Same real run ID used by the finite controller; one source ends
            # while its sibling L still has a normal outstanding request.
            with sqlite3.connect(paths['luna']) as db:db.execute('INSERT INTO calls VALUES(?,?,?)',('sibling','opus-hybrid-cal1','pending'))
            runtime=SimpleNamespace(run_id='opus-hybrid-cal1',combined=SimpleNamespace(paths=paths))
            self.assertEqual(len(own_unsettled(runtime)),1) # Reproduces original bug trigger.
            self.assertEqual(failed_requests(runtime),[])
            with sqlite3.connect(paths['luna']) as db:db.execute("UPDATE calls SET state='unknown' WHERE id='sibling'")
            self.assertEqual(failed_requests(runtime)[0]['state'],'unknown')
            with sqlite3.connect(paths['luna']) as db:db.execute("UPDATE calls SET state='known' WHERE id='sibling'")
            self.assertEqual(failed_requests(runtime),[]);self.assertEqual(own_unsettled(runtime),[])


if __name__=='__main__':unittest.main()

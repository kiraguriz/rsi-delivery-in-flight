import json
from pathlib import Path
import unittest
from . import protocol as p
from .launch_v2 import judge


class PreparationRepairTest(unittest.TestCase):
    def test_actual_nginx_raw_response_and_display_exit_trailer(self):
        raw=(p.ROOT/'positions/qualification-n-valid/WORKLOAD_PROBES/01/RESPONSE.raw').read_text()
        candidate=next(c for c in p.CANDIDATES if c['id']=='n-valid')
        self.assertTrue(judge(candidate,raw+'\n[exit 0]')['qualified'])
        with self.assertRaises(ValueError):judge(candidate,raw+'\n[exit 1]')
        with self.assertRaises(ValueError):judge(candidate,raw+'\n[exit 0]\ntrailing garbage')


if __name__=='__main__':unittest.main()

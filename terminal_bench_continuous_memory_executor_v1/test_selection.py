"""CPU selection invariants; no task execution/network or side effects."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("cm_selection_under_test",HERE/"selection.py")
sel=importlib.util.module_from_spec(spec)
spec.loader.exec_module(sel)


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=sel.build_manifest()

    def test_exact_denominator_and_claims(self):
        p=self.m["positions"]
        self.assertEqual(len(p),306)
        self.assertEqual(len({x['position_id'] for x in p}),306)
        self.assertEqual(len({x['score_claim_id'] for x in p}),306)
        self.assertEqual({q:sum(x['phase']==q for x in p) for q in ['practice','evaluation','zero']},
                         dict(practice=144,evaluation=144,zero=18))

    def test_split_exposure_and_final_pool(self):
        practice=set(self.m['practice_task_ids']);dev=set(self.m['development_task_ids'])
        final=set(self.m['reserved_final_pool']);exposed=set(sel.EXPOSED)
        self.assertEqual((len(practice),len(dev),len(final)),(12,6,67))
        for a,b in [(practice,dev),(practice,final),(dev,final),(practice|dev|final,exposed)]:
            self.assertFalse(a&b)
        self.assertEqual(len(practice|dev|final|exposed),89)

    def test_native_resources_and_nonstandard_harness(self):
        for task in self.m['tasks'].values():
            self.assertLessEqual(task['environment']['cpus'],1)
            self.assertEqual(task['environment']['memory'],'2G')
            self.assertLessEqual(task['native_agent_timeout_s'],900)
            self.assertEqual(task['actor_override_timeout_s'],1800)
            self.assertEqual(task['source']['git_commit_id'],sel.TB_COMMIT)
        self.assertEqual(self.m['harness']['actor_calls_max'],32)
        self.assertEqual(self.m['harness']['summaries_max'],0)

    def test_fixed_source_batches_ignore_completion_order(self):
        b=sel.source_batches()
        self.assertEqual([x['source_ordinals'] for x in b],[[1,2,3],[4,5,6],[7,8,9],[10,11,12]])
        self.assertEqual([t for x in b for t in x['task_ids']],list(sel.PRACTICE))
        for r in self.m['runs']:
            self.assertEqual(r['source_batches'],b)

    def test_paired_seeds_across_arms_and_snapshots(self):
        pairs={}
        for p in self.m['positions']:
            pairs.setdefault(p['pair_key'],set()).add(p['seed'])
        self.assertTrue(all(len(v)==1 for v in pairs.values()))
        self.assertNotEqual(sel.seed_for(1,'practice',sel.PRACTICE[0]),
                            sel.seed_for(2,'practice',sel.PRACTICE[0]))
        for rep in (1,2,3):
            for task in sel.DEVELOPMENT:
                matches=[p for p in self.m['positions'] if p['replicate']==rep and p['task_id']==task]
                self.assertEqual(len(matches),9) # four arms x two nodes plus common zero

    def test_arm_order_interleaves_replicate_blocks(self):
        orders=[b['arm_order'] for b in self.m['blocks']]
        for order in orders:self.assertEqual(set(order),set(sel.ARMS))
        self.assertEqual(len({tuple(o) for o in orders}),3)
        self.assertTrue(all(len({o[i] for o in orders})==3 for i in range(4)))
        self.assertEqual(len({r['independent_memory_namespace'] for r in self.m['runs']}),12)

    def test_manifest_roundtrip_and_mutation_rejected(self):
        sel.validate_manifest(json.loads(json.dumps(self.m)))
        changed=copy.deepcopy(self.m);changed['positions'][0]['task_id']='regex-log'
        with self.assertRaises(ValueError):sel.validate_manifest(changed)
        changed=copy.deepcopy(self.m);changed['positions'][1]['score_claim_id']=changed['positions'][0]['score_claim_id']
        with self.assertRaises(ValueError):sel.validate_manifest(changed)

    def test_committed_json_matches_generator(self):
        self.assertEqual(json.loads((HERE/'TASK_MANIFEST.json').read_text()),self.m)


if __name__=='__main__':unittest.main()

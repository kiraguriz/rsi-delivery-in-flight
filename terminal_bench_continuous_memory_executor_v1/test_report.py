"""Synthetic post-run fixtures only; no experiment outputs or graders accessed."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

spec = importlib.util.spec_from_file_location('report_target', Path(__file__).with_name('report.py'))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


def usage(prompt=10, completion=20):
    return {'prompt_tokens':prompt, 'completion_tokens':completion, 'total_tokens':prompt+completion,
            'completion_tokens_details':{'reasoning_tokens':15},
            'prompt_tokens_details':{'cached_tokens':3}}


def record(role='actor', phase='known_stop', settled=True):
    return {'role':role, 'phase':phase, 'input_upper':100, 'output_cap':200,
            'request_id':None if phase=='not_sent' else 'synthetic-id',
            'actual_usage':usage() if settled else None}


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.out=Path(self.temp.name)/'campaign'
        self.out.mkdir()
        self.positions=[]
        for key, run, arm, phase, node in [
            ('r1_N_p01','r1_N','N','practice',None),
            ('r1_S_p01','r1_S','S','practice',None),
            ('r1_N_mid_d01','r1_N','N','evaluation','mid'),
            ('r1_S_final_d01','r1_S','S','evaluation','final'),
            ('r1_ZERO_d01','r1_ZERO','ZERO','zero','initial'),
            ('r1_N_p02','r1_N','N','practice',None)]:
            self.positions.append(dict(position_id=key,run_id=run,replicate=1,arm=arm,phase=phase,snapshot=node,task_id='synthetic-task'))
        self.tm={'positions':self.positions,'runs':[{'run_id':'r1_N','arm':'N'},{'run_id':'r1_S','arm':'S'}]}
        self.manifest={'task_manifest':self.tm}
        self.state={'stage':'reporting','updated_utc':'2026-01-01T00:02:00+00:00','positions':{},'streams':{
            'r1_N':{'started_epoch':1767225600,'started_utc':'2026-01-01T00:00:00+00:00','ended_utc':'2026-01-01T00:01:00+00:00'},
            'r1_S':{'started_utc':'2026-01-01T00:00:00+00:00','resumed':True}}}
        self.records={'r1_N_p01:actor:0':record(), 'r1_S_p01:actor:0':record(phase='unknown',settled=False),
            'r1_S_p01:reflection':record('reflection'), 'r1_N_mid_d01:actor:0':record('evaluation'),
            'r1_ZERO_d01:actor:0':record('evaluation'), 'technical:1':record('technical'),
            'r1_N_p02:actor:0':record(phase='not_sent',settled=False)}
        self.ledger={'requests':self.records,'settled_input':99999999,'settled_output':99999999}
        for p,value in zip(self.positions, [1,0,1,None,0,None]):
            key=p['position_id']; trial='cmv1-'+key.lower().replace('_','-')
            self.state['positions'][key]={'status':'finished' if value is not None else 'interrupted_unknown','trial_name':trial}
            if value is not None:
                self.native(key,value)
        snapshots=self.out/'snapshots'; snapshots.mkdir()
        for rid in ['r1_N','r1_S']:
            (snapshots/(rid+'_mid.json')).write_text(json.dumps({'run_id':rid,'node':'mid','ledger':self.ledger,
                'learning_wall_seconds':40,'runtime_memory':{},'supported_memory':{},'status_counts':{}}))
        (self.out/'events.jsonl').write_text(json.dumps({'kind':'source_known'})+'\n')
    def tearDown(self):
        self.temp.cleanup()
    def native(self,key,value):
        trial='cmv1-'+key.lower().replace('_','-')
        path=self.out/'trials'/trial;path.mkdir(parents=True,exist_ok=True)
        data={'task_name':'synthetic-task','trial_name':trial,'verifier_result':{'rewards':{'reward':value}}}
        (path/'result.json').write_text(json.dumps(data))
        claim=self.out/'claims'/'score'/key;claim.parent.mkdir(parents=True,exist_ok=True);claim.touch()
    def finalize(self):
        return r.finalize(self.out,self.manifest,self.state,self.ledger)
    def test_full_denominator_lock_before_unblind_and_three_ledgers(self):
        original=r._load_native_result
        def checked(*args):
            self.assertTrue((self.out/'PUBLIC_LABEL_LOCK.json').exists())
            self.assertTrue((self.out/'PUBLIC_LABELS_AUTO.json').exists())
            return original(*args)
        with patch.object(r,'_load_native_result',side_effect=checked):
            report=self.finalize()
        totals=report['native_results']['all_positions']
        self.assertEqual((totals['denominator'],totals['success'],totals['failure'],totals['unknown']),(6,2,2,2))
        self.assertEqual(totals['success_count_interval'],[2,4])
        costs=report['cost_accounts']
        self.assertEqual(costs['execution']['cost_lower'],30)
        self.assertEqual(costs['execution']['cost_upper'],330)
        self.assertEqual(costs['execution']['reasoning_reported_subset'],15)
        self.assertEqual(costs['maintenance']['settled_total'],30)
        self.assertEqual(costs['evaluation']['settled_total'],60)
        self.assertEqual(costs['technical']['settled_total'],30)
        self.assertFalse(any(report['claims'].values()))
        self.assertEqual(report['stream_walls']['r1_N']['elapsed_seconds'],60)
        self.assertEqual(report['stream_walls']['r1_S']['elapsed_seconds'],120)
        self.assertTrue(report['stream_walls']['r1_S']['right_censored'])
        self.assertTrue((self.out/'REPORT.zh-CN.md').exists())
        self.assertEqual(len(report['trial_archive_audit']['missing']),6)
    def test_snapshots_filter_full_campaign_by_exact_run(self):
        self.records['r1_N2_p01:actor:0']=record()
        report=self.finalize()
        n=report['snapshots']['r1_N']['mid']['learning_cost']
        s=report['snapshots']['r1_S']['mid']['learning_cost']
        self.assertEqual(n['cost_lower'],30)
        self.assertEqual(n['cost_upper'],30)
        self.assertEqual(s['cost_lower'],30)
        self.assertEqual(s['cost_upper'],330)
        self.assertEqual(report['cost_accounts']['unmapped']['settled_total'],30)
    def test_pre_run_unblinding_rejected(self):
        self.state['stage']='learning'
        with patch.object(r,'_load_native_result') as reader:
            with self.assertRaises(r.ReportIntegrityError):self.finalize()
            reader.assert_not_called()
    def test_public_tamper_refuses_relabel_after_grade(self):
        self.finalize()
        (self.out/'events.jsonl').write_text('{"kind":"changed"}\n')
        with self.assertRaises(r.ReportIntegrityError):self.finalize()
    def test_idempotent_report_and_full_archive_crc_member_hash(self):
        first=self.finalize(); second=self.finalize()
        self.assertEqual(first,second)
        side=self.out.parent/'campaign_FINAL.manifest.json'
        archive=json.loads(side.read_text())
        self.assertTrue(archive['crc_verified'])
        self.assertTrue(archive['member_sha256_verified'])
        with zipfile.ZipFile(archive['path']) as z:
            self.assertIsNone(z.testzip())
            self.assertIn('campaign/PUBLIC_LABEL_LOCK.json',z.namelist())
            for key,value in archive['files'].items():
                self.assertEqual(r.hashlib.sha256(z.read(key)).hexdigest(),value)
        archive['files']['campaign/REPORT.json']='0'*64
        side.write_text(json.dumps(archive))
        with self.assertRaises(r.ReportIntegrityError):self.finalize()
    def test_trial_archive_fallback_and_manifest_verification(self):
        p=self.positions[-1];key=p['position_id']
        claim=self.out/'claims'/'score'/key;claim.parent.mkdir(parents=True,exist_ok=True);claim.touch()
        folder=self.out.parent/'archives';folder.mkdir()
        archive=folder/(key+'.zip')
        payload=json.dumps({'task_name':p['task_id'],'trial_name':'cmv1-'+key.lower().replace('_','-'),
            'verifier_result':{'rewards':{'reward':1}}}).encode()
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('result.json',payload)
            z.writestr('verifier/private-answer.txt',b'opaque-not-parsed')
        hashes={'result.json':r.hashlib.sha256(payload).hexdigest(),'verifier/private-answer.txt':r.hashlib.sha256(b'opaque-not-parsed').hexdigest()}
        archive.with_suffix('.manifest.json').write_text(json.dumps({'files':hashes,'sha256':r.file_hash(archive)}))
        report=self.finalize()
        self.assertEqual(report['native_results']['all_positions']['success'],3)
        self.assertEqual(len(report['trial_archive_audit']['verified']),1)
        self.assertTrue(report['trial_archive_audit']['verified'][0]['member_sha_verified'])
    def test_bad_native_identity_or_score_not_silently_failure(self):
        p=self.positions[0]
        path=self.out/'trials'/self.state['positions'][p['position_id']]['trial_name']/'result.json'
        data=json.loads(path.read_text());data['task_name']='wrong';path.write_text(json.dumps(data))
        self.native(self.positions[1]['position_id'],0.5)
        report=self.finalize()
        self.assertEqual(report['native_results']['all_positions']['unknown'],4)
    def test_memory_hash_chain_labels_not_sent_not_exposed(self):
        folder=self.out/'memory';folder.mkdir()
        events=[{'kind':'init','config':{'run_id':'r1_N'}}, {'kind':'response_recorded','map_updates':{
            'exposures':{'x':{'delivery':'not_sent','recipient':'r1_N_p01'},'y':{'delivery':'known','recipient':'r1_N_p01'}},
            'feedback':{'f':{'adopted':True,'result':'support'}}}}]
        rows=[];prev='0'*64
        for seq,event in enumerate(events,1):
            row={'seq':seq,'previous':prev,'event':event};prev=r.digest(row);row['sha256']=prev;rows.append(row)
        (folder/'r1_N.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in rows))
        report=self.finalize();labels=report['automatic_public_labels']['runs']['r1_N']
        self.assertEqual(labels['known_response_exposures'],1)
        self.assertEqual(labels['unknown_response_exposures'],0)
        self.assertEqual(labels['proved_not_sent_selections'],1)
        self.assertEqual(labels['automatic_adopted_feedback'],1)
        self.assertFalse(labels['independent_human_review'])
    def test_corrupt_public_chain_rejected_before_native_read(self):
        row={'seq':0,'prev':'0'*64,'kind':'x'};row['hash']='f'*64
        (self.out/'events.jsonl').write_text(json.dumps(row)+'\n')
        with patch.object(r,'_load_native_result') as reader:
            with self.assertRaises(r.ReportIntegrityError):self.finalize()
            reader.assert_not_called()
    def test_truncated_public_tail_rejected(self):
        (self.out/'events.jsonl').write_text('{}')
        with self.assertRaises(r.ReportIntegrityError):self.finalize()
    def test_interrupted_labels_write_recoverable_without_relabel(self):
        r.atomic_json(self.out/'PUBLIC_LABELS_AUTO.json',r.automatic_labels(self.out,self.tm))
        self.finalize()
    def test_interrupted_markdown_write_recoverable(self):
        with patch.object(r,'_write_markdown',side_effect=RuntimeError('synthetic disk interruption')):
            with self.assertRaises(RuntimeError):self.finalize()
        self.assertTrue((self.out/'REPORT.json').exists())
        self.finalize()
        self.assertTrue((self.out/'REPORT.zh-CN.md').exists())
    def test_unknown_with_provisional_error_usage_retains_commitment(self):
        unknown=record(phase='unknown',settled=False)
        unknown['reported_error_usage']=usage()
        accounts=r.attribute_costs({'r1_N_p01:actor:0':unknown},{p['position_id']:p for p in self.positions})
        self.assertEqual(accounts['execution']['cost_lower'],0)
        self.assertEqual(accounts['execution']['cost_upper'],300)


if __name__=='__main__':unittest.main(verbosity=2)

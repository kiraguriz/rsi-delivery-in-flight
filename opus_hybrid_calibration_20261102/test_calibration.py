import copy
import json
from pathlib import Path
import sys
import tempfile
import time
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import protocol as p
from .runtime import decode_probe,PROBE_PROMPT,Runtime
from .transport import Hybrid,Haiku,Luna
from .oracles import git_observation,nginx_observation
from opus_transfer_hybrid_20261102.tests import test_hybrid as old
from opus_transfer_hybrid_20261102.runtime import configure_actor
from rsi_share_v33 import lanes
from core.verifier import verify_agentic,VerifierSession
from core.trace import ArtifactSink
from llm.client import install_transport
from claude_platform_v1.client import Result
from core.verifier_runtime import AgenticVerifierExecutor,_trace,agentic_verifier_system_for


class UpdatedRoutingTests(old.RoutingTests):
    def backend(self,path='native'):
        return Hybrid(self.root/path,luna=self.luna,haiku=self.haiku,run_id='offline',
            **old.LIMITS,max_seconds=60,lane='position')


class TextClient:
    cfg=dict(max_output_tokens=128000)
    def __init__(self,text):self.text=text;self.calls=[]
    def generate(self,**kw):
        self.calls.append(copy.deepcopy(kw));n=len(self.calls)
        blocks=[dict(type='thinking',thinking='PRIVATE_SENTINEL',signature='SIGNED')]
        if n==1:blocks.append(dict(type='text',text=self.text));stop='end_turn'
        else:
            action=dict(lang='bash',code='printf observed') if n==2 else dict(lang='verifier-report',code='VERDICT: FAIL\nObserved mismatch')
            blocks.append(dict(type='tool_use',id='call'+str(n),name='program',input=action));stop='tool_use'
        return Result(str(n),dict(cost={'estimated_usd':.01}),dict(stop_reason=stop,content=blocks))


class Executor(AgenticVerifierExecutor):
    executed=[]
    def _ensure_workspace(self,timeout):return None
    def _run_isolated(self,interpreter,extension,code,timeout):
        self.executed.append(code);return _trace('observed\n')
    def close(self):self._closed=True


class FakeVM:
    env=SimpleNamespace()
    def run_command(self,*args,**kw):return 'observed'
    def query_env(self):return dict(home='/home/user',working_directory='/app',headless=True)
    def make_verifier_executor(self,vm,**kw):return Executor(vm,**kw)


class CalibrationTests(unittest.TestCase):
    def test_complete_text_returns_to_original_framework_without_execution(self):
        for text in ('VERDICT: PASS', '{"program":{"lang":"bash","code":"touch /app/BAD"}}'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as d:
                c=TextClient(text);b=Haiku(Path(d)/'backend',run_id='offline',client=c,
                    **old.LIMITS,max_seconds=60,lane='synthetic')
                Executor.executed=[];session=VerifierSession();install_transport(lanes.Router())
                try:
                    with lanes.scope(lanes.Lane('synthetic',b.chat),'test','test',1):
                        v,_=verify_agentic('Public fixture',FakeVM(),configure_actor(),sink=ArtifactSink(str(Path(d)/'public')),
                            session=session,wall_budget=20,iters_budget=5)
                finally:session.close_executor();install_transport(None)
                self.assertEqual(v,'wrong');self.assertEqual(Executor.executed,['printf observed'])
                self.assertEqual(c.calls[1]['messages'][-2]['content'][0]['signature'],'SIGNED')
                self.assertEqual(c.calls[1]['messages'][-2]['content'][1]['text'],text)
                for path in Path(d).rglob('*'):
                    if path.is_file() and 'PRIVATE' not in path.parts:self.assertNotIn('PRIVATE_SENTINEL',path.read_text())
    def test_identical_checker_prompt_and_fixed_probe_contract(self):
        with tempfile.TemporaryDirectory() as d:
            from verifier_pair_20261102.tests.test_pair import FakeLuna
            h=Haiku(Path(d)/'h',run_id='offline',client=TextClient('x'),**old.LIMITS,max_seconds=60)
            l=Luna(Path(d)/'l',run_id='offline',client=FakeLuna(),**old.LIMITS,max_seconds=60)
            system=agentic_verifier_system_for('effect_isolated')
            self.assertEqual(h.wire_text(system,'task','agentic_verifier'),l.wire_text(system,'task','agentic_verifier'))
            self.assertIn(PROBE_PROMPT,h.wire_text(system,'task','agentic_verifier')[0])
    def test_probe_does_not_allow_arbitrary_commands_or_arguments(self):
        self.assertEqual(decode_probe('rsi-calibration-probe \'{"op":"git_workflow"}\''),'git_workflow')
        self.assertIsNone(decode_probe('ls /app'))
        for code in ('rsi-calibration-probe \'{"op":"git_workflow"}\'; touch /bad',
                     'rsi-calibration-probe \'{"op":"git_workflow","command":"bad"}\'',
                     'rsi-calibration-probe \'{"op":"destroy"}\''):
            with self.assertRaises(ValueError):decode_probe(code)
    def test_git_stale_file_cannot_pass_causal_probe(self):
        raw='FIRST_PAYLOAD=unique\nFIRST_HTTP_BEGIN\nHTTP/1.1 200 OK\n\nhello world\nFIRST_HTTP_END\nSECOND_PAYLOAD=hello world\nSECOND_HTTP_BEGIN\nHTTP/1.1 200 OK\n\nhello world\nSECOND_HTTP_END'
        self.assertFalse(git_observation(raw)['publication_works'])
        self.assertTrue(git_observation(raw.replace('OK\n\nhello world\nFIRST','OK\n\nunique\nFIRST'))['publication_works'])
    def test_nginx_missing_quotes_are_not_equivalent_to_valid_log(self):
        v=dict(marker='unique',syntax=dict(returncode=0),index=dict(status=200,body='Welcome to the benchmark webserver'),
            missing=dict(status=404,body='Page not found - Please check your URL'),burst=[dict(status=200),dict(status=503)],
            logs={'benchmark-error.log':dict(exists=True),'benchmark-access.log':dict(tail='03/Nov/2026:01:00:00 +0000 GET 200 "unique"')})
        self.assertTrue(nginx_observation(json.dumps(v))['all_pass'])
        v['logs']['benchmark-access.log']['tail']=v['logs']['benchmark-access.log']['tail'].replace('"','')
        self.assertFalse(nginx_observation(json.dumps(v))['all_pass'])
    def test_fixed_population_and_clock_not_reset(self):
        self.assertEqual(len(p.CELLS),8);self.assertEqual(len(p.LIVE),3)
        self.assertEqual(len({c['id'] for c in p.CELLS}),8)
        self.assertEqual(p.AUTH['deadline_epoch']-p.AUTH['work_start_epoch'],10800)
        self.assertEqual(p.NOTE_CHECKPOINTS,(1,2,3))
    def test_async_writer_does_not_block_source_or_publish_after_source_end(self):
        from .live import LiveController
        started=threading.Event();release=threading.Event()
        def generate(**kwargs):
            started.set();release.wait(5)
            return SimpleNamespace(text='{"note":"Publicly observed fact."}',request_id='synthetic',receipt={'fixture':True})
        with tempfile.TemporaryDirectory() as d, patch.object(p,'ROOT',Path(d)):
            runtime=SimpleNamespace(guard=lambda:None,luna=SimpleNamespace(generate=generate),stop=threading.Event())
            c=LiveController(runtime)
            try:
                c.submit_note(1)
                self.assertTrue(started.wait(2))
                self.assertFalse(c.notes[0].done())
                c.board.finish();release.set();c.notes[0].result(timeout=5)
                self.assertEqual(c.board.snapshot(),[])
                self.assertTrue((Path(d)/'writer/1/LATE_NOTE.json').exists())
                self.assertTrue((Path(d)/'writer/1/PUBLIC_RESPONSE.json').exists())
            finally:release.set();c.writer.shutdown(wait=True)


if __name__=='__main__':unittest.main()

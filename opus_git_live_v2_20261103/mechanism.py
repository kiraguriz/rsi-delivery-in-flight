"""Live notes from a concurrently running source: fault-then-fix trigger, asynchronous writer.

The 11/02 run wrote notes only after source observations 1 and 3 and at source end, inside
the source loop. Its fix lesson existed after about 150 s but reached receivers at 908 s.
Here a successful public observation that follows failed ones starts the writer in the
background (the source never waits); the source end adds one final call. Notes, delivery
and public evidence boundaries are the unchanged 11/02 mechanism.
"""
import dataclasses
import hashlib
import json
from pathlib import Path
import re
import threading
import time

from opus_transfer_live_20261102.mechanism import CURRENT, Board, Delivery, WRITER_SYSTEM, public_source, validate_note
from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_static_value_20261102.position import Sink
from rsiagent_return_v3.records import claim, event, sha, tree, utc
from rsi_share_v33 import lanes
from core.actor import build_system
from core.loop import run_with_resume
from . import protocol as p

FAILURE = re.compile(r'Permission denied|Forbidden|Connection refused|command not found|No such file or directory|'
                     r'Traceback \(most recent call last\)|\bfatal:|\b[Ee]rror:|\bERROR\b|\bFAIL(?:ED)?\b|\bfailed\b|'
                     r'HTTP/\d(?:\.\d)? [45]\d\d|returned error')


def failed(trace_text, meta):
    """Generic public failure signal; never task-specific and never reads grading material."""
    code = meta.get('exit_code')
    return bool(meta.get('timed_out') or meta.get('infra_fail') or (code not in (0, None)) or FAILURE.search(trace_text or ''))


class Trigger:
    """Fires on the first successful observation after one or more failures."""
    def __init__(self):
        self.failures = 0
        self.seen = 0

    def observe(self, trace_text, meta):
        self.seen += 1
        if failed(trace_text, meta):
            self.failures += 1
            return None
        if self.failures:
            fired = dict(kind='fault_fix', observation=self.seen, failures_before=self.failures)
            self.failures = 0
            return fired
        return None


class Writer:
    """At most one writer request in flight; triggers arriving meanwhile coalesce into one."""
    def __init__(self, runtime, board, source_root, *, max_calls=p.WRITER_MAX_CALLS, generate=None):
        self.runtime, self.board, self.source_root = runtime, board, Path(source_root)
        self.root = runtime.root/'writer'
        self.max_calls, self.calls = max_calls, 0
        self.generate = generate or self._generate
        self.lock = threading.Lock()
        self.running = None
        self.pending = None

    def request(self, trigger):
        with self.lock:
            if self.calls >= self.max_calls:
                event(self.root/'TRIGGERS.jsonl', 'trigger_over_cap', trigger=dict(trigger))
                return
            if self.running is not None:
                self.pending = dict(trigger, coalesced=True)
                event(self.root/'TRIGGERS.jsonl', 'trigger_coalesced', trigger=dict(trigger))
                return
            self.calls += 1
            event(self.root/'TRIGGERS.jsonl', 'trigger_started', trigger=dict(trigger, call=self.calls))
            self.running = threading.Thread(target=self._loop, args=(dict(trigger, call=self.calls),),
                                            name='live-writer', daemon=True)
            self.running.start()

    def _loop(self, trigger):
        while trigger is not None:
            try:
                self.write(trigger)
            except BaseException as exc:
                claim(self.root/str(trigger['call'])/'ERROR.json', dict(utc=utc(), type=type(exc).__name__,
                      detail=str(exc)[:800], retry=False))
            with self.lock:
                trigger = None
                if self.pending is not None and self.calls < self.max_calls and not self.board.source_ended:
                    self.calls += 1
                    trigger = dict(self.pending, call=self.calls)
                    event(self.root/'TRIGGERS.jsonl', 'trigger_started', trigger=dict(trigger))
                self.pending = None
                if trigger is None:
                    self.running = None

    def write(self, trigger):
        self.runtime.guard()
        public, manifest = public_source(self.source_root)
        prior = '\n\n'.join(n['text'] for n in self.board.snapshot())
        evidence = dict(trigger=trigger, public_files=manifest, text=public, prior_notes=prior,
                        source_instruction=p.task(p.SOURCE_TASK)['instruction'])
        folder = self.root/str(trigger['call'])
        claim(folder/'PUBLIC_INPUT.json', evidence)
        started = time.time()
        text, receipt, request_id = self.generate(evidence)
        claim(folder/'RESULT.json', dict(utc=utc(), seconds=time.time()-started, request_id=request_id,
                                         raw_public_text=text, receipt_sha256=hashlib.sha256(
                                             json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        try:
            note = json.loads(text)['note']
            validate_note(note, 600)
        except (ValueError, KeyError, TypeError) as exc:
            claim(folder/'NOTE_REJECTED.json', dict(error=type(exc).__name__, detail=str(exc)[:500], retry=False))
            return
        try:
            self.board.append(note, dict(checkpoint=trigger.get('kind'), call=trigger['call'],
                                         observation=trigger.get('observation'), input_sha256=sha(folder/'PUBLIC_INPUT.json'),
                                         request_id=request_id))
        except ValueError as exc:
            claim(folder/'NOTE_REJECTED.json', dict(error='board', detail=str(exc)[:500], retry=False))

    def _generate(self, evidence):
        from model_providers_v2 import responses
        from rsi_share_v33.client import ROUTE
        token = ROUTE.set(dict(lane='writer', phase='source_distillation', position='writer', framework_role='writer'))
        try:
            result = self.runtime.luna.generate(system=WRITER_SYSTEM,
                items=[responses.message('user', json.dumps(evidence, ensure_ascii=False))], operation='source_distillation')
        finally:
            ROUTE.reset(token)
        return result.text, result.receipt, result.request_id

    def finish(self, timeout=300):
        """Source ended: wait for an in-flight writer, add one final call, then freeze the board."""
        deadline = time.time()+timeout
        while True:
            with self.lock:
                thread = self.running
            if thread is None or time.time() > deadline:
                break
            thread.join(timeout=1)
        with self.lock:
            final = None
            if self.running is None and self.calls < self.max_calls:
                self.calls += 1
                final = dict(kind='source_end', call=self.calls)
                event(self.root/'TRIGGERS.jsonl', 'trigger_started', trigger=dict(final))
            elif self.running is not None:
                event(self.root/'TRIGGERS.jsonl', 'final_skipped_writer_still_running')
        if final:
            try:
                self.write(final)
            except BaseException as exc:
                claim(self.root/str(final['call'])/'ERROR.json', dict(utc=utc(), type=type(exc).__name__,
                      detail=str(exc)[:800], retry=False))
        self.board.finish()


class SourceSink(Sink):
    def __init__(self, path, delivery, trigger, writer):
        super().__init__(path, delivery)
        self.trigger, self.writer = trigger, writer

    def save_trace(self, n, trace):
        super().save_trace(n, trace)
        meta = dict(exit_code=trace.exit_code, timed_out=getattr(trace, 'timed_out', False),
                    infra_fail=bool(getattr(trace, 'infra_fail', False)))
        fired = self.trigger.observe(trace.stdout, meta)
        event(self.writer.root/'OBSERVATIONS.jsonl', 'source_observation', n=n, failed=failed(trace.stdout, meta),
              exit_code=trace.exit_code, fired=bool(fired), epoch=time.time())
        if fired:
            self.writer.request(dict(fired, iteration=n))


class LivePositions:
    def __init__(self, runtime, *, archive=preserve_rootfs, generate=None, images=None, tasks=None):
        self.runtime, self.archive = runtime, archive
        self.board = Board(runtime.root)
        self.writer = Writer(runtime, self.board, runtime.root/'positions/source-1', generate=generate)
        self.images = images or {}
        self.tasks = tasks or {}
        self.vms = {}

    def task(self, name):
        if name not in self.tasks:
            self.tasks[name] = p.task(name)
        return self.tasks[name]

    def __call__(self, row):
        root = self.runtime.root/'positions'/row['id']; started = time.time()
        source = row['arm'] == 'source'
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row, notes_published=len(self.board.snapshot())))
        delivery = Delivery(row, root, self.board)
        token = CURRENT.set(delivery)
        sessions = {}; vm = None; outcome = None
        try:
            spec = self.task(row['task'])
            factory = self.runtime.factory(row['id'], task=row['task'])
            vm = factory.create(self.images.get(row['task'], spec['image']), role='source' if source else 'target')
            self.vms[row['id']] = vm
            config = configure_actor(spec['actor_seconds'])
            sink = SourceSink(root/'actor', delivery, Trigger(), self.writer) if source else Sink(root/'actor', delivery)
            lane = self.runtime.backend(row['id'])
            with lanes.scope(lane, 'source' if source else 'assessment', row['id'], row['seed_label']):
                result, history = run_with_resume(spec['instruction'], vm, config, sink, opening_extra='',
                    verifier_sessions=sessions, ask_user=lambda q: 'Use the public task requirements.')
            sink.save_transcript(build_system(config), history); sink.save_result(dataclasses.asdict(result))
            outcome = dict(state='actor_ended', actor_status=result.status)
            return outcome
        except BaseException as exc:
            outcome = dict(state='interrupted', error=type(exc).__name__, detail=str(exc)); raise
        finally:
            try:
                for session in sessions.values(): session.close_executor()
                if vm is not None: self.archive(vm, root/'candidate', 'BEFORE_GRADING')
                if source: self.writer.finish()
                delivery.lock()
                public = {k: v for k, v in tree(root/'actor').items()
                          if Path(k).name in ('program.sh', 'program.py', 'program.md', 'trace.txt', 'trace_meta.json')}
                claim(root/'PUBLIC_LOCK.json', dict(utc=utc(), outcome=outcome, public_artifacts=public,
                    active_seconds=time.time()-started, ended_epoch=time.time(), scores_read=False,
                    source_ended_before=self.board.source_ended and not source))
            finally:
                CURRENT.reset(token)

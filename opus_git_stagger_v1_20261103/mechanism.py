"""Per-block live notes: L gets them as they appear, O only after its block's source ends, N never.

Each block has its own source, board and writer; trigger, writer, sink and note limits are
opus-git-live2's. L receives every note published before an Actor request with that request.
O receives nothing while its source runs and every note with its first request after the source
ends. The note text and its place on the wire are opus-git-live2's.
"""
import dataclasses
import hashlib
import json
from pathlib import Path
import time

from opus_transfer_live_20261102.mechanism import CURRENT, Board, Delivery, WRITER_SYSTEM
from opus_git_live_v2_20261103.mechanism import Trigger, Writer, SourceSink
from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_static_value_20261102.position import Sink
from rsiagent_return_v3.records import claim, event, tree, utc
from rsi_share_v33 import lanes
from core.actor import build_system
from core.loop import run_with_resume
from . import protocol as p

HEADER = ('\n\nSOURCE EXPERIENCE (public observations from a different task; may not apply; '
          'verify applicability against this task):\n')


class StaggerDelivery(Delivery):
    def inject(self, user):
        self.requests += 1
        arm = self.row['arm']
        with self.board.lock:
            ended = self.board.source_ended
            notes = [dict(n) for n in self.board.notes if n['id'] not in self.sent] \
                if arm == 'L' or (arm == 'O' and ended) else []
        if notes:
            user += HEADER+'\n\n'.join(n['text'] for n in notes)
            self.sent.update(n['id'] for n in notes)
        event(self.root/'DELIVERY.jsonl', 'actor_request', arm=arm, ordinal=self.requests,
              note_ids=[n['id'] for n in notes], note_hashes=[n['sha256'] for n in notes],
              source_ended=ended, sent_at=time.time(),
              public_user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user


class BlockWriter(Writer):
    def __init__(self, runtime, board, source_root, *, root, label, generate=None):
        super().__init__(runtime, board, source_root, max_calls=p.WRITER_MAX_CALLS, generate=generate)
        self.root, self.label = Path(root), label

    def _generate(self, evidence):
        from model_providers_v2 import responses
        from rsi_share_v33.client import ROUTE
        token = ROUTE.set(dict(lane='writer', phase='source_distillation', position=self.label, framework_role='writer'))
        try:
            result = self.runtime.luna.generate(system=WRITER_SYSTEM,
                items=[responses.message('user', json.dumps(evidence, ensure_ascii=False))], operation='source_distillation')
        finally:
            ROUTE.reset(token)
        return result.text, result.receipt, result.request_id


class BlockPositions:
    delivery_class = StaggerDelivery

    def __init__(self, runtime, block, *, archive=preserve_rootfs, generate=None, images=None, tasks=None):
        self.runtime, self.block, self.archive = runtime, block, archive
        self.root = runtime.root/'blocks'/block['id']
        self.board = Board(self.root)
        self.source = next(r for r in block['rows'] if r['arm'] == 'source')
        self.writer = BlockWriter(runtime, self.board, runtime.root/'positions'/self.source['id'],
                                  root=self.root/'writer', label='writer-'+block['id'], generate=generate)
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
        published = self.board.snapshot()
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row, notes_published=len(published),
                                      note_ids_published=[n['id'] for n in published],
                                      source_ended=self.board.source_ended))
        delivery = self.delivery_class(row, root, self.board)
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

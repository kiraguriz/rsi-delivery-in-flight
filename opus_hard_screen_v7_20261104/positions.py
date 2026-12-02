"""opus_static_value's position loop, unchanged except that each container is made for the position's own task.

No notes: every position is arm N, so its delivery log records each Actor request with nothing added. An Actor that
calls stop (cpa_refusal.ActorStop) ends its attempt normally: its result records status "stopped" and the position is
archived, locked and graded as is.
"""
import dataclasses
import time
from pathlib import Path

from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_transfer_live_20261102.mechanism import CURRENT
from opus_static_value_20261102.position import FixedDelivery, Sink
from rsiagent_return_v3.records import claim, tree, utc
from rsi_share_v33 import lanes
from .cpa_refusal import stopped
from core.actor import build_system
from core.loop import run_with_resume


class ScreenPositions:
    def __init__(self, runtime, tasks, images, *, archive=preserve_rootfs):
        self.runtime, self.tasks, self.images, self.archive = runtime, tasks, images, archive
        self.vms = {}

    def __call__(self, row):
        if row['arm'] != 'N':
            raise ValueError('The screen has no notes')
        root = self.runtime.root/'positions'/row['id']; started = time.time()
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row))
        delivery = FixedDelivery(row, root, None); token = CURRENT.set(delivery)
        sessions = {}; vm = None; outcome = None; sink = None
        try:
            spec = self.tasks[row['task']]
            factory = self.runtime.factory(row['id'], task=row['task'])
            vm = factory.create(self.images[row['task']], role='target')
            self.vms[row['id']] = vm
            config = configure_actor(spec['actor_seconds']); sink = Sink(root/'actor', delivery)
            lane = self.runtime.backend(row['id'])
            with lanes.scope(lane, 'assessment', row['id'], row['seed_label']):
                result, history = run_with_resume(spec['instruction'], vm, config, sink,
                    opening_extra='', verifier_sessions=sessions, ask_user=lambda q: 'Use the public task requirements.')
            sink.save_transcript(build_system(config), history); sink.save_result(dataclasses.asdict(result))
            outcome = dict(state='actor_ended', actor_status=result.status)
            return outcome
        except BaseException as exc:
            stop = stopped(exc)
            if stop is None or sink is None:
                outcome = dict(state='interrupted', error=type(exc).__name__, detail=str(exc)); raise
            sink.save_result(dict(status='stopped', wall_secs=time.time()-started, stop_request=stop.request_id,
                                  reason=stop.reason[:2000]))
            outcome = dict(state='actor_ended', actor_status='stopped', stop_request=stop.request_id)
            return outcome
        finally:
            try:
                for session in sessions.values(): session.close_executor()
                if vm is not None: self.archive(vm, root/'candidate', 'BEFORE_GRADING')
                public = {k: v for k, v in tree(root/'actor').items()
                          if Path(k).name in ('program.sh', 'program.py', 'program.md', 'trace.txt', 'trace_meta.json')}
                claim(root/'PUBLIC_LOCK.json', dict(utc=utc(), outcome=outcome, public_artifacts=public,
                    active_seconds=time.time()-started, ended_epoch=time.time(), scores_read=False))
            finally:
                CURRENT.reset(token)

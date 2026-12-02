"""opus-hard-screen7's position loop (its rules, a stop graded as is), with the locked note on M's first Actor request.

N gets nothing. M's first Actor request carries the note after protocol.DELIVERY_HEADER; the note then stays in that
Actor's conversation as sent. The injection hook serves Actor turns only, so Verifiers and the framework's memory
summaries never get it. A client summary of the Actor's own conversation (at the input threshold) reads the whole
public conversation, note included, and afterwards keeps the original task without the note (rsi_share_v33/backend.py).
Every request input is logged (DELIVERY.jsonl) with the note hashes visible to it, as in opus-git-static7.
"""
import dataclasses
import hashlib
import time
from pathlib import Path

from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_transfer_live_20261102.mechanism import CURRENT
from opus_static_value_20261102.position import FixedDelivery, Sink
from opus_hard_screen_v7_20261104.cpa_refusal import stopped
from rsiagent_return_v3.records import claim, event, tree, utc
from rsi_share_v33 import lanes
from core.actor import build_system
from core.loop import run_with_resume
from . import protocol as p


class SameTaskDelivery(FixedDelivery):
    """FixedDelivery with this run's header: the note comes from an earlier attempt at the same task."""
    def inject(self, user):
        self.requests += 1
        if self.row['arm'] == 'M' and self.material and not self.sent:
            if self.material['frozen_at'] > time.time():
                raise RuntimeError('Memory cannot come from the future')
            if hashlib.sha256(self.material['text'].encode()).hexdigest() != self.material['sha256']:
                raise RuntimeError('Frozen experience changed')
            user += '\n\n'+p.DELIVERY_HEADER+'\n'+self.material['text']
            self.visible = [self.material['sha256']]; self.sent = True
        event(self.root/'DELIVERY.jsonl', 'request_input', ordinal=self.requests, arm=self.row['arm'],
              epoch=time.time(), visible_note_hashes=self.visible, first_injection=self.sent and self.requests == 1,
              user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user


class NotePositions:
    def __init__(self, runtime, tasks, images, material, *, archive=preserve_rootfs):
        if not material or not str(material.get('text', '')).strip():
            raise ValueError('The M arm needs the locked note')
        self.runtime, self.tasks, self.images, self.material, self.archive = runtime, tasks, images, material, archive
        self.vms = {}

    def __call__(self, row):
        if row['arm'] not in ('N', 'M'):
            raise ValueError('Arms are N and M only')
        root = self.runtime.root/'positions'/row['id']; started = time.time()
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row))
        delivery = SameTaskDelivery(row, root, self.material if row['arm'] == 'M' else None)
        token = CURRENT.set(delivery)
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

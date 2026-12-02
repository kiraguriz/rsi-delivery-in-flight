"""opus-hard-screen7's position loop (the re-screen's), with the arm's material on the first Actor request.

N gets nothing. M gets protocol.DELIVERY_HEADER and its task's locked note; E (scheduler only) gets the same header and the
fixed encouragement text. The material then stays in that Actor's conversation as sent. The injection hook serves Actor
turns only, so Verifiers never get it. Every request input is logged (DELIVERY.jsonl) with the material hash visible to it.
"""
import dataclasses
import hashlib
import time
from pathlib import Path

from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_transfer_live_20261102.mechanism import CURRENT
from opus_static_value_20261102.position import FixedDelivery, Sink
from opus_hard_screen_v7_20261104.cpa_refusal import stopped
from rsiagent_return_v3.records import claim, event, tree, utc
from rsi_share_v33 import lanes
from core.actor import build_system
from core.loop import run_with_resume
from .archive import preserve
from . import protocol as p


class ArmDelivery(FixedDelivery):
    def __init__(self, row, root, material):
        self.row, self.root, self.material = row, Path(root), dict(material) if material else None
        if row['arm'] in ('M', 'E') and (not self.material or not str(self.material.get('text', '')).strip()):
            raise ValueError('Arm '+row['arm']+' needs its locked material')
        if row['arm'] == 'N' and self.material:
            raise ValueError('Arm N gets nothing')
        self.requests = 0; self.sent = False; self.visible = []

    def inject(self, user):
        self.requests += 1
        if self.material and not self.sent:
            if self.material['frozen_at'] > time.time():
                raise RuntimeError('Memory cannot come from the future')
            if hashlib.sha256(self.material['text'].encode()).hexdigest() != self.material['sha256']:
                raise RuntimeError('Frozen material changed')
            user += '\n\n'+p.DELIVERY_HEADER+'\n'+self.material['text']
            self.visible = [self.material['sha256']]; self.sent = True
        event(self.root/'DELIVERY.jsonl', 'request_input', ordinal=self.requests, arm=self.row['arm'],
              epoch=time.time(), visible_note_hashes=self.visible, first_injection=self.sent and self.requests == 1,
              user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user


class NotePositions:
    """materials: {(task, arm): material} for every (task, arm) with something to deliver."""
    def __init__(self, runtime, tasks, images, materials, *, archive=preserve):
        self.runtime, self.tasks, self.images, self.materials, self.archive = runtime, tasks, images, materials, archive
        self.vms = {}

    def __call__(self, row):
        if row['arm'] not in ('N', 'M', 'E') or (row['arm'] == 'E' and row['task'] != p.SCHED):
            raise ValueError('Arms are N, M and (scheduler only) E')
        root = self.runtime.root/'positions'/row['id']; started = time.time()
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row))
        delivery = ArmDelivery(row, root, self.materials.get((row['task'], row['arm'])))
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

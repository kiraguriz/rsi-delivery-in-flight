"""opus-sched-timing1's position loop, with the note taken from the group's board instead of a fixed delay.

Every attempt has the same hook in both arms: at each Actor request it looks at its group's board, and the first request
sent once the board holds a note carries protocol.DELIVERY_HEADER and the note; the note then stays in that Actor's
conversation. Only the scheduling differs between arms (campaign.py): in L the board fills while attempts are running; in R
it fills between the two rounds. Every request input is logged (DELIVERY.jsonl) with its epoch, elapsed seconds and the note
hash visible to it; the delivery is recorded in DELIVERED.json. Verifiers never get the note (the hook serves Actor turns
only). When the Actor ends, the position's public lock is written and the group is told at once (on_actor_end), before any
grading, so the group's slot is free again.
"""
import dataclasses
import hashlib
import threading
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


class Board:
    """One group's note: empty until the writer's note is locked; set once, never changed. Reading the board and the clock
    happen under one lock, so a request stamped before ready_epoch saw no note and one stamped at or after it saw the note."""
    def __init__(self, group, root=None, clock=time.time):
        self.group, self.root, self.clock = group, Path(root) if root else None, clock
        self.mutex = threading.Lock()
        self.note = None

    def read(self):
        """(note or None, now), taken together."""
        with self.mutex:
            return self.note, self.clock()

    def get(self):
        return self.read()[0]

    def set(self, material):
        if hashlib.sha256(material['text'].encode()).hexdigest() != material['sha256']:
            raise RuntimeError('Note text and hash differ')
        with self.mutex:
            if self.note is not None:
                raise RuntimeError('A group gets one note')
            ready = self.clock()
            if material['frozen_at'] > ready:
                raise RuntimeError('Memory cannot come from the future')
            self.note = dict(material, ready_epoch=ready)
        if self.root is not None:
            event(self.root/'BOARD.jsonl', 'note_ready', group=self.group, sha256=material['sha256'],
                  frozen_at=material['frozen_at'], ready_epoch=ready, epoch=ready)
        return ready


class LiveDelivery(FixedDelivery):
    def __init__(self, row, root, board, started):
        self.row, self.root, self.board, self.started = row, Path(root), board, started
        self.requests = 0; self.sent = False; self.visible = []

    def inject(self, user):
        self.requests += 1
        note, now = self.board.read()
        note = None if self.sent else note
        elapsed = now-self.started
        injected = False
        if note is not None:
            if note['frozen_at'] > now:
                raise RuntimeError('Memory cannot come from the future')
            if hashlib.sha256(note['text'].encode()).hexdigest() != note['sha256']:
                raise RuntimeError('Frozen material changed')
            user += '\n\n'+p.DELIVERY_HEADER+'\n'+note['text']
            self.visible = [note['sha256']]; self.sent = injected = True
            claim(self.root/'DELIVERED.json', dict(utc=utc(), epoch=now, elapsed_seconds=round(elapsed, 3),
                note_sha256=note['sha256'], note_frozen_at=note['frozen_at'], note_ready_epoch=note['ready_epoch'],
                request_ordinal=self.requests, group=self.row['group'], arm=self.row['arm']))
        event(self.root/'DELIVERY.jsonl', 'request_input', ordinal=self.requests, arm=self.row['arm'], epoch=now,
              elapsed_seconds=round(elapsed, 3), visible_note_hashes=self.visible, first_injection=injected,
              user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user


class NotePositions:
    """boards: {group: Board}, filled by the campaign before a group's first position starts."""
    def __init__(self, runtime, tasks, images, *, archive=preserve, on_actor_end=None):
        self.runtime, self.tasks, self.images, self.archive = runtime, tasks, images, archive
        self.boards, self.vms, self.on_actor_end = {}, {}, on_actor_end

    def __call__(self, row):
        if row['arm'] not in p.ARMS:
            raise ValueError('Arms are L and R')
        root = self.runtime.root/'positions'/row['id']; started = time.time()
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row))
        delivery = LiveDelivery(row, root, self.boards[row['group']], started)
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
            ended = time.time()
            try:
                try:
                    for session in sessions.values(): session.close_executor()
                finally:
                    if self.on_actor_end is not None:
                        self.on_actor_end(row, outcome, ended)
                if vm is not None: self.archive(vm, root/'candidate', 'BEFORE_GRADING')
                public = {k: v for k, v in tree(root/'actor').items()
                          if Path(k).name in ('program.sh', 'program.py', 'program.md', 'trace.txt', 'trace_meta.json')}
                claim(root/'PUBLIC_LOCK.json', dict(utc=utc(), outcome=outcome, public_artifacts=public,
                    active_seconds=ended-started, ended_epoch=ended, scores_read=False, note_delivered=delivery.sent))
            finally:
                CURRENT.reset(token)

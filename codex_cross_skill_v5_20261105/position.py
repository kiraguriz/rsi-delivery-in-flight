"""The unchanged RSIAgent loop of opus_static_value with N/S delivery, one container per position for the task.

N gets nothing (so do the source positions, arm N of stage 1). S gets the peer skill files installed in its container
before the Actor's first request and one neutral line in that request. The factory is made for the position's task, so
the verifier refuses the fixed Git workflow probe (opus-git-live2), as in opus-luna-screen2.

First submission: core.loop.verify_independent is wrapped in this process. Its first call for a position is the
position's first submission and only its moment is recorded: the candidate is a running VM, which no file archive
can restore, so it gets no score of its own (v4's archive and second native score are gone). Later calls pass straight through.
"""
import dataclasses
import hashlib
import time
from pathlib import Path

import core.loop as loop
from opus_static_value_20261102.position import Sink
from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_hybrid_calibration_20261102.runtime import preserve_rootfs
from opus_transfer_live_20261102.mechanism import CURRENT
from rsiagent_return_v3.records import claim, event, sha, tree, utc
from rsi_share_v33 import lanes
from core.actor import build_system
from core.loop import run_with_resume
from . import skill


class Delivery:
    def __init__(self, row, root, peer):
        self.row, self.root = row, Path(root)
        if row['arm'] not in ('N', 'S'):
            raise ValueError('Arms are N and S')
        self.peer = dict(peer) if row['arm'] == 'S' else None
        if row['arm'] == 'S' and (not self.peer or skill.digest(self.peer['files']) != self.peer['skill_sha256']):
            raise ValueError('Skill receiver requires the passed, unchanged peer skill')
        self.requests = 0
        self.sent = False
        self.visible = []
        self.first_submission = None

    def inject(self, user):
        self.requests += 1
        if self.peer and not self.sent:
            if self.peer['frozen_at'] > time.time():
                raise RuntimeError('Skill cannot come from the future')
            user += skill.PEER_SKILL_TEXT
            self.visible = [self.peer['skill_sha256']]
            self.sent = True
        event(self.root/'DELIVERY.jsonl', 'request_input', ordinal=self.requests, arm=self.row['arm'],
              epoch=time.time(), visible_note_hashes=self.visible, first_injection=self.sent and self.requests == 1,
              user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user

    def program(self, number, code, lang):
        event(self.root/'DECISIONS.jsonl', 'program', epoch=time.time(), number=number,
              available_from_prior_request=list(self.visible), code_sha256=hashlib.sha256(code.encode()).hexdigest())

    def submitted(self, turn):
        """The position's first verifier call: record its moment, before the verifier starts."""
        if self.first_submission is not None:
            return
        epoch = time.time()
        self.first_submission = dict(epoch=epoch, turn=turn, actor_requests=self.requests)
        event(self.root/'DELIVERY.jsonl', 'first_submission', epoch=epoch, turn=turn, actor_requests=self.requests)
        claim(self.root/'FIRST_SUBMISSION.json', dict(utc=utc(), epoch=epoch, turn=turn, actor_requests=self.requests,
            before_verifier=True, scores_read=False))


def install_first_submission_hook():
    """Wrap core.loop.verify_independent once in this process; positions without a Delivery pass straight through."""
    current = loop.verify_independent
    if getattr(current, 'first_submission_hook', False):
        return current

    def wrapped(*args, **kwargs):
        delivery = CURRENT.get()
        if isinstance(delivery, Delivery):
            delivery.submitted(args[4] if len(args) > 4 else kwargs.get('turn_no', 0))
        return current(*args, **kwargs)
    wrapped.first_submission_hook = True
    wrapped.original = current
    loop.verify_independent = wrapped
    return wrapped


class Positions:
    def __init__(self, runtime, tasks, images, *, peer=None, archive=preserve_rootfs):
        self.runtime, self.tasks, self.images = runtime, tasks, images
        self.peer, self.archive = peer, archive
        self.vms = {}
        install_first_submission_hook()

    def __call__(self, row):
        root = self.runtime.root/'positions'/row['id']
        started = time.time()
        claim(root/'START.json', dict(utc=utc(), epoch=started, row=row))
        delivery = Delivery(row, root, self.peer)
        token = CURRENT.set(delivery)
        sessions = {}
        vm = None
        outcome = None
        try:
            factory = self.runtime.factory(row['id'], task=row['task'])
            vm = factory.create(self.images[row['task']], role='target')
            self.vms[row['id']] = vm
            if row['arm'] == 'S':
                claim(root/'SKILL_INSTALL.json', dict(utc=utc(), before_first_request=True,
                                                      **skill.install(vm, self.peer['files'])))
            config = configure_actor(self.tasks[row['task']]['actor_seconds'])
            sink = Sink(root/'actor', delivery)
            lane = self.runtime.backend(row['id'])
            with lanes.scope(lane, 'assessment', row['id'], row['seed_label']):
                result, history = run_with_resume(self.tasks[row['task']]['instruction'], vm, config, sink,
                    opening_extra='', verifier_sessions=sessions, ask_user=lambda q: 'Use the public task requirements.')
            sink.save_transcript(build_system(config), history)
            sink.save_result(dataclasses.asdict(result))
            outcome = dict(state='actor_ended', actor_status=result.status)
            return outcome
        except BaseException as exc:
            outcome = dict(state='interrupted', error=type(exc).__name__, detail=str(exc))
            raise
        finally:
            try:
                for session in sessions.values():
                    session.close_executor()
                if vm is not None:
                    self.archive(vm, root/'candidate', 'BEFORE_GRADING')
                public = {k: v for k, v in tree(root/'actor').items()
                          if Path(k).name in ('program.sh', 'program.py', 'program.md', 'trace.txt', 'trace_meta.json')}
                first = root/'FIRST_SUBMISSION.json'
                claim(root/'PUBLIC_LOCK.json', dict(utc=utc(), outcome=outcome, public_artifacts=public,
                    active_seconds=time.time()-started, scores_read=False,
                    first_submission=delivery.first_submission,
                    first_submission_sha256=sha(first) if first.exists() else None))
            finally:
                CURRENT.reset(token)

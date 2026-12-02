"""One attempt of a group: opus-live-round1's position loop (positions.NotePositions), for any task and mode.

The Actor and its Verifier run with the settings every run since opus-transfer-hybrid has used (configure_actor) and
the task's own time limit; the request scope is 'assessment'. What differs from opus-live-round1: the delivery hook is
delivery.Delivery (the mode decides whether early items are handed over), and an Actor that gives up has its stated
reason posted to the group's board. When the Actor ends, the group is told at once (its slot is free), then the
candidate is archived and the attempt's public lock is written; grading comes later and is the caller's.
"""
import dataclasses
import time
from pathlib import Path

from opus_hard_screen_v7_20261104.cpa_refusal import stopped
from opus_live_round_v1_20261109.archive import preserve
from opus_static_value_20261102.position import Sink
from opus_transfer_hybrid_20261102.runtime import configure_actor
from opus_transfer_live_20261102.mechanism import CURRENT
from rsiagent_return_v3.records import claim, tree, utc
from rsi_share_v33 import lanes
from .delivery import Delivery

PUBLIC_FILES = ('program.sh', 'program.py', 'program.md', 'trace.txt', 'trace_meta.json')
NO_USER = 'Use the public task requirements.'


class Attempts:
    """spec: the task's public side (rsi_original_v1_20261109.protocol.task). boards, modes and groups are filled by
    groups.run_group before a group's first attempt starts."""
    def __init__(self, runtime, spec, image, *, archive=preserve):
        self.runtime, self.spec, self.image, self.archive = runtime, spec, image, archive
        self.boards, self.modes, self.groups, self.vms = {}, {}, {}, {}

    def on_actor_end(self, row, outcome, epoch):
        group = self.groups.get(row['group'])
        if group is not None:
            group.on_end(row, outcome, epoch)

    def __call__(self, row):
        from core.actor import build_system
        from core.loop import run_with_resume
        board, mode = self.boards[row['group']], self.modes[row['group']]
        root = self.runtime.root / 'positions' / row['id']
        started = time.time()
        claim(root / 'START.json', dict(utc=utc(), epoch=started, row=row, mode=dataclasses.asdict(mode)))
        delivery = Delivery(row, root, board, started, early=mode.early)
        token = CURRENT.set(delivery)
        sessions, vm, outcome, sink = {}, None, None, None
        try:
            factory = self.runtime.factory(row['id'], task=row['task'])
            vm = factory.create(self.image, role='target')
            self.vms[row['id']] = vm
            config = configure_actor(self.spec['agent_seconds'])
            sink = Sink(root / 'actor', delivery)
            lane = self.runtime.backend(row['id'])
            with lanes.scope(lane, 'assessment', row['id'], row['seed_label']):
                result, history = run_with_resume(self.spec['instruction'], vm, config, sink, opening_extra='',
                                                  verifier_sessions=sessions, ask_user=lambda question: NO_USER)
            sink.save_transcript(build_system(config), history)
            sink.save_result(dataclasses.asdict(result))
            outcome = dict(state='actor_ended', actor_status=result.status)
            return outcome
        except BaseException as exc:
            stop = stopped(exc)
            if stop is None or sink is None:
                outcome = dict(state='interrupted', error=type(exc).__name__, detail=str(exc))
                raise
            sink.save_result(dict(status='stopped', wall_secs=time.time() - started, stop_request=stop.request_id,
                                  reason=stop.reason[:2000]))
            board.post('peer_stop', row['id'], stop.reason)
            outcome = dict(state='actor_ended', actor_status='stopped', stop_request=stop.request_id)
            return outcome
        finally:
            ended = time.time()
            try:
                try:
                    for session in sessions.values():
                        session.close_executor()
                finally:
                    self.on_actor_end(row, outcome, ended)
                if vm is not None:
                    self.archive(vm, root / 'candidate', 'BEFORE_GRADING')
                public = {k: v for k, v in tree(root / 'actor').items() if Path(k).name in PUBLIC_FILES}
                claim(root / 'PUBLIC_LOCK.json', dict(
                    utc=utc(), outcome=outcome, public_artifacts=public, active_seconds=ended - started,
                    ended_epoch=ended, scores_read=False, note_delivered=delivery.sent,
                    early_items=list(delivery.received)))
            finally:
                CURRENT.reset(token)

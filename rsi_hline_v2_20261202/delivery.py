"""Publish the randomized roster and release waiting starts under the group's condition."""
import threading
import time
from types import SimpleNamespace

from rsiagent_return_v3.records import claim, event, utc
from rsi_ours_v1_20261109 import delivery as original, groups, protocol as ours

from . import plan, writer


class Delivery(original.Delivery):
    """Prepare an actor turn now and record its first dispatch at the HTTP opener."""
    def inject(self, user):
        findings = ours.rejection_findings(user)
        if findings is not None:
            self.board.post('verifier_rejection', self.row['id'], findings)
        self.requests += 1
        note, _, prepared = self.board.view(self.row['id'])
        if note is not None and not self.sent:
            if note['frozen_at'] > prepared or ours.digest(note['text']) != note['sha256']:
                raise RuntimeError('Invalid frozen note')
            user += '\n\n' + ours.DELIVERY_HEADER + '\n' + note['text']
        self.pending = (note, prepared, ours.digest(user))
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root/'DELIVERY.jsonl').touch(exist_ok=True)
        return user

    def dispatched(self, request_id, epoch):
        if self.pending is None:  # Transport resend of the same prepared turn.
            return
        note, prepared, user_hash = self.pending
        first = note is not None and not self.sent
        if first:
            self.visible = [note['sha256']]
            claim(self.root/'DELIVERED.json', dict(utc=utc(), epoch=epoch, elapsed_seconds=round(epoch-self.started, 3),
                  note_sha256=note['sha256'], note_frozen_at=note['frozen_at'], note_ready_epoch=note['ready_epoch'],
                  request_id=request_id, request_ordinal=self.requests, group=self.row['group'], arm=self.row['arm']))
            self.sent = True
        event(self.root/'DELIVERY.jsonl', 'request_input', ordinal=self.requests, arm=self.row['arm'],
              epoch=prepared, dispatched_epoch=epoch, request_id=request_id, elapsed_seconds=round(epoch-self.started, 3),
              visible_note_hashes=self.visible, first_injection=first, early_items=[], user_sha256=user_hash)
        self.pending = None


class Board(groups.Board):
    owner = None
    withheld = frozenset()

    def set(self, material):
        from .protocol import CELL_ID
        if ours.digest(material['text']) != material['sha256']:
            raise RuntimeError('Note text and hash differ')
        group = self.owner
        with group.cond, self.mutex:
            if self.note is not None or group.source is None or material['source'] != group.source['position']:
                raise RuntimeError('A group gets one note from its registered source')
            ready, mono = self.clock(), group.monotonic()
            group.check_timeout(mono, ready)
            if group.state != 'waiting':
                if group.state != 'timeout':
                    raise RuntimeError('Writer tried to publish after release')
                claim(self.root / 'LATE_NOTE.json', dict(sha256=material['sha256'], frozen_at=material['frozen_at'],
                      late_epoch=ready, deadline=group.deadline, source=material['source'], utc=utc()))
                return None
            if material['frozen_at'] > ready:
                raise RuntimeError('Memory cannot come from the future')
            peers = sorted(group.starts.keys() - group.ended.keys(), key=plan.number)
            hold = group.mode.name == plan.HOLD
            draw = dict(withhold=peers) if hold else dict(
                seed_label=plan.seed_label(CELL_ID, self.group), **plan.draw(CELL_ID, self.group, peers))
            record = dict(schema='rsi-hline/2-hold' if hold else 'rsi-hline/2-split', cell=CELL_ID, group=self.group,
                          utc=utc(), ready_epoch=ready,
                          source_epoch=group.source['epoch'], registered_epoch=group.registered_epoch,
                          in_flight=peers, starts={p: group.starts[p] for p in peers}, **draw)
            claim(self.root / ('HOLD.json' if hold else 'SPLIT.json'), record)
            event(self.root / 'BOARD.jsonl', 'note_ready', group=self.group, sha256=material['sha256'],
                  frozen_at=material['frozen_at'], ready_epoch=ready, epoch=ready)
            event(self.root / 'BOARD.jsonl', 'hold' if hold else 'split', group=self.group, ready_epoch=ready, **draw)
            self.withheld = frozenset(draw['withhold'])
            self.note = dict(material, ready_epoch=ready)
            group.release('note', ready, mono)
            return ready

    def view(self, position):
        with self.mutex:
            return None if self.owner.mode.name == plan.HOLD or position in self.withheld else self.note, [], self.clock()


class Group(groups.Group):
    def __init__(self, runtime, mode, name, rows, board, *, monotonic=time.monotonic, **kwargs):
        super().__init__(runtime, mode, name, rows, board, **kwargs)
        board.owner = self
        self.monotonic = monotonic
        self.state = 'no_source'
        self.barrier = self.registered_epoch = self.registered_mono = self.deadline = None
        self.held = set()
        self.schedule = runtime.root / 'SCHEDULE.jsonl'

    def on_end(self, row, outcome, epoch):
        with self.cond:
            if row['id'] in self.ended:
                return
            now, mono = self.board.clock(), self.monotonic()
            if self.writer_error is None:
                self.check_timeout(mono, now)
            status = (outcome or {}).get('actor_status')
            self.ended[row['id']] = dict(epoch=epoch, status=status, state=(outcome or {}).get('state'))
            if self.state == 'no_source' and status == ours.TRIGGER_STATUS:
                self.source = dict(position=row['id'], epoch=epoch)
                self.registered_epoch, self.registered_mono = now, mono
                self.deadline = now + plan.WAIT_SECONDS  # Wall-clock projection for the public record.
                self.state = 'waiting'
                self.started_before_source = sorted(self.starts, key=plan.number)
                event(self.schedule, 'barrier_start', group=self.name, source=row['id'], source_epoch=epoch,
                      registered_epoch=now, deadline=self.deadline, epoch=now)
                self.writer_thread = threading.Thread(target=self.run_writer, args=(row['id'],), daemon=True)
                self.writer_thread.start()
            self.cond.notify_all()

    def check_timeout(self, mono, now):
        """Caller holds cond. Use the same clock sample for eligibility and release."""
        if self.writer_error is not None:
            raise self.writer_error
        if self.state == 'waiting' and mono - self.registered_mono >= plan.WAIT_SECONDS:
            self.release('timeout', now, mono)

    def expired(self):
        with self.cond:
            self.check_timeout(self.monotonic(), self.board.clock())
            return self.state == 'timeout'

    def try_register(self, position, now):
        """Caller holds cond through recording position_start."""
        self.check_timeout(self.monotonic(), now)
        if self.state == 'waiting':
            self.held.add(position)
            return False
        self.starts[position] = now
        return True

    def release(self, reason, now, mono):
        """The single transition out of waiting. Caller holds cond."""
        from .protocol import CELL_ID
        if self.state != 'waiting':
            return
        running = sorted(self.starts.keys() - self.ended.keys(), key=plan.number)
        waited = mono - self.registered_mono
        record = dict(schema='rsi-hline/2-barrier', group=self.name, cell=CELL_ID,
                      source=self.source['position'], source_epoch=self.source['epoch'],
                      registered_epoch=self.registered_epoch, deadline=self.deadline, released_epoch=now,
                      reason=reason, waited_seconds=waited, running_at_release=running,
                      source_to_registered_seconds=self.registered_epoch - self.source['epoch'],
                      started_before_source=self.started_before_source, held_starts=len(self.held),
                      free_slots=ours.GROUP_SLOTS-len(running), unstarted=len(self.rows)-len(self.starts))
        claim(self.board.root / 'BARRIER.json', record)
        event(self.schedule, 'barrier_end', group=self.name, reason=reason, epoch=now, waited_seconds=waited)
        self.state, self.barrier = reason, record
        self.cond.notify_all()

    def run_writer(self, source_id):
        started = self.monotonic()
        material = error = None
        scope = writer.retry_deadline.set(self.expired)
        try:
            material = self.write(self.runtime, self.name, source_id)
        except BaseException as exc:
            error = exc
        finally:
            writer.retry_deadline.reset(scope)

        with self.cond:
            try:
                if error is not None:
                    result = self.writer_failure(error)
                elif material is None:
                    result = dict(state='no_note')
                else:
                    ready = self.board.set(material)
                    result = dict(state='no_note_late' if ready is None else 'note',
                                  sha256=material['sha256'], replies=material['writer_replies'])
                    if ready is not None:
                        result['ready_epoch'] = ready
                mono, now = self.monotonic(), self.board.clock()
                self.check_timeout(mono, now)
                self.release('no_note', now, mono)
            except BaseException as exc:
                self.writer_error = exc
                result = dict(state='error', error=type(exc).__name__, detail=str(exc)[:300])
            self.writer_outcome = dict(result, seconds=round(self.monotonic() - started, 3))
            self.cond.notify_all()

    def writer_failure(self, error):
        """Classify the shared writer's known endings under cond. All other failures stop this group."""
        from .muse_actor import ending
        muse = ending(error)
        if muse is None or muse.outcome not in ('unknown', 'input_limit_before_generation', 'incomplete_reply', 'refusal'):
            raise error
        unknown = muse.outcome == 'unknown'
        state = 'unknown' if unknown else 'no_note_incomplete'
        event(self.schedule, 'writer_unknown' if unknown else 'writer_incomplete', group=self.name,
              provider='muse', reason=muse.outcome, request_id=muse.request_id, epoch=self.board.clock())
        return dict(state=state, provider='muse', reason=muse.outcome, request_id=muse.request_id)

    def wait_until(self, condition, mine, everything):
        while True:
            self.runtime.guard()
            with self.cond:
                if self.writer_error is not None:
                    raise self.writer_error
                for future in list(everything.values()):
                    if future.done() and future.exception() is not None:
                        raise future.exception()
                for position, future in list(mine.items()):
                    if future.done() and position not in self.ended:
                        self.ended[position] = dict(epoch=self.board.clock(), status=None, state='future_only')
                mono = self.monotonic()
                self.check_timeout(mono, self.board.clock())
                if condition():
                    return
                wait = self.tick
                if self.state == 'waiting':
                    wait = min(wait, plan.WAIT_SECONDS - (mono - self.registered_mono))
                self.cond.wait(wait)


def audit(root, row, board, mode):
    note, _, _ = board.view(row['id'])
    return audit_note(root, row, note, board.items, mode)


def audit_note(root, row, note, items, mode):
    log = root/'DELIVERY.jsonl'
    if log.is_file() and log.stat().st_size == 0 and not (root/'DELIVERED.json').exists():
        # A prompt was prepared but the count or reservation ended the turn before dispatch.
        return dict(note_delivered=False, early_items=[])
    return original.audit(root, row, SimpleNamespace(get=lambda: note, items=items), mode)

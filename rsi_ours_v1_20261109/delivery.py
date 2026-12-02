"""What one attempt is handed with its Actor requests: opus-live-round1's note delivery, plus live's early items.

At each Actor request the hook
  1. posts to the group's board the Verifier's findings, if this request's input is the original loop's message that
     the attempt's work was rejected (every mode records them);
  2. hands over the group's note with the first request sent once the board holds it, once, exactly as before
     (protocol.DELIVERY_HEADER; the note then stays in that Actor's conversation);
  3. in live only, while the board holds no note: hands over its peers' items not yet received, oldest first, at most
     protocol.EARLY_ITEMS_MAX in the attempt's life, each under its header. An attempt never receives its own item,
     and receives none once it has the note.
Verifiers never get any of this (the hook serves Actor turns only). Every request input is logged (DELIVERY.jsonl);
the note's delivery is DELIVERED.json and each early item's is a line of EARLY_DELIVERED.jsonl.

audit() is the check made when an attempt is locked: what the logs show agrees with the board and with the mode.
"""
import hashlib
import json
from pathlib import Path

from opus_live_round_v1_20261109.positions import LiveDelivery
from rsiagent_return_v3.records import claim, event, utc
from . import protocol as p


class Delivery(LiveDelivery):
    def __init__(self, row, root, board, started, *, early):
        super().__init__(row, root, board, started)
        self.early, self.received = bool(early), []

    def inject(self, user):
        findings = p.rejection_findings(user)
        if findings is not None:
            self.board.post('verifier_rejection', self.row['id'], findings)
        self.requests += 1
        note, items, now = self.board.view(self.row['id'])
        note = None if self.sent else note
        elapsed = now - self.started
        injected, fresh = False, []
        if note is not None:
            if note['frozen_at'] > now:
                raise RuntimeError('Memory cannot come from the future')
            if hashlib.sha256(note['text'].encode()).hexdigest() != note['sha256']:
                raise RuntimeError('Frozen material changed')
            user += '\n\n' + p.DELIVERY_HEADER + '\n' + note['text']
            self.visible = [note['sha256']]
            self.sent = injected = True
            claim(self.root / 'DELIVERED.json', dict(
                utc=utc(), epoch=now, elapsed_seconds=round(elapsed, 3), note_sha256=note['sha256'],
                note_frozen_at=note['frozen_at'], note_ready_epoch=note['ready_epoch'],
                request_ordinal=self.requests, group=self.row['group'], arm=self.row['arm']))
        elif self.early and not self.sent:
            room = p.EARLY_ITEMS_MAX - len(self.received)
            fresh = [i for i in items if i['id'] not in self.received][:max(room, 0)]
            for item in fresh:
                if hashlib.sha256(item['text'].encode()).hexdigest() != item['sha256'] or item['epoch'] > now:
                    raise RuntimeError('An early item changed or comes from the future')
                user += '\n\n' + p.EARLY_HEADERS[item['kind']] + '\n' + item['text']
                self.received.append(item['id'])
                event(self.root / 'EARLY_DELIVERED.jsonl', 'early_item', item=item['id'], item_kind=item['kind'],
                      source=item['source'], sha256=item['sha256'], posted_epoch=item['epoch'], epoch=now,
                      elapsed_seconds=round(elapsed, 3), request_ordinal=self.requests, group=self.row['group'])
        event(self.root / 'DELIVERY.jsonl', 'request_input', ordinal=self.requests, arm=self.row['arm'], epoch=now,
              elapsed_seconds=round(elapsed, 3), visible_note_hashes=self.visible, first_injection=injected,
              early_items=[i['id'] for i in fresh], user_sha256=hashlib.sha256(user.encode()).hexdigest())
        return user


def lines(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def audit(root, row, board, mode):
    """An ended attempt's delivery record against its group's board. Raises when they disagree; returns the public
    facts (note_delivered, early_items) otherwise."""
    root = Path(root)
    entries = lines(root / 'DELIVERY.jsonl')
    if not entries:
        raise RuntimeError('No Actor request was logged')
    note = board.get()
    sent = [i for i, x in enumerate(entries) if x.get('first_injection')]
    if note is None:
        ok = not sent and all(x['visible_note_hashes'] == [] for x in entries)
    else:
        ready, seen = note['ready_epoch'], [note['sha256']]
        if sent:
            k = sent[0]
            ok = (len(sent) == 1 and entries[k]['epoch'] >= ready
                  and all(x['visible_note_hashes'] == [] and x['epoch'] < ready for x in entries[:k])
                  and all(x['visible_note_hashes'] == seen for x in entries[k:]))
        else:
            ok = all(x['visible_note_hashes'] == [] and x['epoch'] < ready for x in entries)
    if not ok or bool(sent) != (root / 'DELIVERED.json').exists():
        raise RuntimeError('Group note not delivered consistently')
    posted = {i['id']: i for i in board.items}
    got = lines(root / 'EARLY_DELIVERED.jsonl')
    logged = [item for x in entries for item in x.get('early_items', [])]
    if logged != [x['item'] for x in got] or len(set(logged)) != len(logged):
        raise RuntimeError('Early items not logged consistently')
    if got and not mode.early:
        raise RuntimeError('An early item was delivered outside live')
    if len(got) > p.EARLY_ITEMS_MAX:
        raise RuntimeError('More early items than the limit')
    note_at = entries[sent[0]]['epoch'] if sent else None
    for x in got:
        item = posted.get(x['item'])
        if (item is None or item['withheld'] or item['source'] == row['id'] or item['sha256'] != x['sha256']
                or item['epoch'] > x['epoch'] or (note_at is not None and x['epoch'] >= note_at)
                or (note is not None and x['epoch'] >= note['ready_epoch'])):
            raise RuntimeError('An early item was delivered against the rules: ' + x['item'])
    if mode.early:
        # completeness: what had been posted before the attempt's last request without the note was handed over
        before_note = [x for x in entries if not x['visible_note_hashes']]
        if before_note:
            horizon = before_note[-1]['epoch']
            due = [i['id'] for i in board.items if not i['withheld'] and not i['after_note']
                   and i['source'] != row['id'] and i['epoch'] < horizon][:p.EARLY_ITEMS_MAX]
            if logged[:len(due)] != due:
                raise RuntimeError('An early item that was due was not delivered')
    return dict(note_delivered=bool(sent), early_items=logged)

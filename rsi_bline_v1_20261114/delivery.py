"""The B line's third group, new_only: the note reaches only attempts that start after it is ready.

It is on_finish in every other way (a free slot refilled at once, the writer started at the first source, nothing
passed on before the note). What it measures: what the note reaching attempts that are already running is worth
(the thesis record of 2026-10-19 names this ablation; mechanism_model_v1_20261113 estimates it is large).

rsi_ours_v1_20261109.attempts builds Delivery(row, root, board, started, early=...) for every attempt. In a B-line
process that name is ModeDelivery: for a row of mode new_only the board is seen through LateView, which hides a note
that became ready after the attempt started; every other mode is rsi_ours_v1's Delivery, unchanged.

audit() is rsi_ours_v1's audit for the other modes; new_only has its own: an attempt that started before the note was
ready never saw it, and one that started after saw it from its first request.
"""
from rsi_ours_v1_20261109 import delivery as ours
from rsi_ours_v1_20261109.delivery import Delivery, lines

NEW_ONLY = 'new_only'


class LateView:
    """The group's board as an attempt that started at `started` may see it under new_only."""
    def __init__(self, board, started):
        self.board, self.started = board, started

    def view(self, position):
        note, items, now = self.board.view(position)
        if note is not None and note['ready_epoch'] > self.started:
            note = None
        return note, items, now

    def __getattr__(self, name):
        return getattr(self.board, name)


class ModeDelivery(Delivery):
    def __init__(self, row, root, board, started, *, early):
        if row.get('mode') == NEW_ONLY:
            if early:
                raise ValueError('new_only passes nothing on before the note')
            board = LateView(board, started)
        super().__init__(row, root, board, started, early=early)


def audit(root, row, board, mode):
    """rsi_ours_v1's audit for every other mode. For new_only (rsi_ours_v1's audit would reject an attempt that kept
    running past the note without it): the note was seen from the first request on exactly when the attempt started
    after it was ready, and never otherwise; nothing was passed on before it."""
    import json
    from pathlib import Path
    root = Path(root)
    if row.get('mode') != NEW_ONLY:
        return ours.audit(root, row, board, mode)
    entries = lines(root / 'DELIVERY.jsonl')
    if not entries:
        raise RuntimeError('No Actor request was logged')
    note, started = board.get(), json.loads((root / 'START.json').read_text())['epoch']
    sent = [i for i, x in enumerate(entries) if x.get('first_injection')]
    if note is not None and note['ready_epoch'] <= started:
        ok = sent == [0] and all(x['visible_note_hashes'] == [note['sha256']] for x in entries)
    else:
        ok = not sent and all(x['visible_note_hashes'] == [] for x in entries)
    if not ok or bool(sent) != (root / 'DELIVERED.json').exists():
        raise RuntimeError('new_only: the note reached an attempt against the rule')
    if lines(root / 'EARLY_DELIVERED.jsonl') or any(x.get('early_items') for x in entries):
        raise RuntimeError('new_only: an early item was delivered')
    return dict(note_delivered=bool(sent), early_items=[])

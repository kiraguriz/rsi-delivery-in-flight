"""Publish the note and the randomized roster in a single board transition."""
from types import SimpleNamespace

from rsiagent_return_v3.records import claim, event, utc
from rsi_ours_v1_20261109 import delivery as original, groups, protocol as ours

from . import plan


class Board(groups.Board):
    owner = None
    withheld = frozenset()

    def set(self, material):
        from .protocol import CELL_ID
        if ours.digest(material['text']) != material['sha256']:
            raise RuntimeError('Note text and hash differ')
        group = self.owner
        with group.cond, self.mutex:
            if self.note is not None:
                raise RuntimeError('A group gets one note')
            ready = self.clock()
            if material['frozen_at'] > ready:
                raise RuntimeError('Memory cannot come from the future')
            peers = sorted(group.starts.keys() - group.ended.keys(), key=plan.number)
            draw = plan.draw(CELL_ID, self.group, peers)
            record = dict(schema='rsi-eline/1-split', cell=CELL_ID, group=self.group,
                          seed_label=plan.seed_label(CELL_ID, self.group), utc=utc(), ready_epoch=ready,
                          in_flight=peers, starts={p: group.starts[p] for p in peers}, **draw)
            if self.root is not None:
                claim(self.root / 'SPLIT.json', record)
                event(self.root / 'BOARD.jsonl', 'note_ready', group=self.group, sha256=material['sha256'],
                      frozen_at=material['frozen_at'], ready_epoch=ready, epoch=ready)
                event(self.root / 'BOARD.jsonl', 'split', group=self.group, ready_epoch=ready, **draw)
            self.withheld = frozenset(draw['withhold'])
            self.note = dict(material, ready_epoch=ready)
            return ready

    def view(self, position):
        with self.mutex:
            # split passes no early items. They are still posted and logged as in on_finish.
            return None if position in self.withheld else self.note, [], self.clock()


class Group(groups.Group):
    def __init__(self, runtime, mode, name, rows, board, **kwargs):
        super().__init__(runtime, mode, name, rows, board, **kwargs)
        board.owner = self


def audit(root, row, board, mode):
    # Read assignment and note under one lock, then check immutable evidence outside it.
    note, _, _ = board.view(row['id'])
    return original.audit(root, row, SimpleNamespace(get=lambda: note, items=board.items), mode)

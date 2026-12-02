"""One group's board: its note (opus-live-round1's board, unchanged) and what its attempts were told before there was one.

An item is a verbatim excerpt (protocol.EXCERPT) of a Verifier's rejection of an attempt or of an attempt's own reason
for giving up. Items are recorded in every mode; only live passes them on (delivery.py). An excerpt that is empty or
names a path the harness seals is recorded and never passed on. Reading the note, the items and the clock happens under
one lock, as for the note alone.
"""
from pathlib import Path

from opus_live_round_v1_20261109.positions import Board as NoteBoard
from rsi_share_v33.fence import SEALED
from rsiagent_return_v3.records import claim, event
from . import protocol as p


class Board(NoteBoard):
    def __init__(self, group, root=None, clock=None):
        super().__init__(group, root, **({} if clock is None else dict(clock=clock)))
        self.items = []

    def post(self, kind, source, text):
        """Records one item and returns it; item['withheld'] says why it will not be passed on, if so."""
        if kind not in p.EARLY_KINDS:
            raise ValueError('Not a kind of early item: ' + str(kind))
        cut = p.EXCERPT[kind](text or '')
        withheld = 'empty' if not cut.strip() else 'sealed_path' if SEALED.search(cut) else None
        with self.mutex:
            now = self.clock()
            item = dict(id=f'e{len(self.items) + 1}', kind=kind, source=source, text=cut, sha256=p.digest(cut),
                        epoch=now, original_chars=len(text or ''), withheld=withheld,
                        after_note=self.note is not None)
            self.items.append(item)
        if self.root is not None:
            claim(Path(self.root) / 'early' / (item['id'] + '.json'), dict(item, group=self.group))
            event(Path(self.root) / 'BOARD.jsonl', 'early_item', group=self.group,
                  **{('item_kind' if k == 'kind' else k): v for k, v in item.items() if k != 'text'})
        return item

    def view(self, position):
        """(note or None, the other attempts' items that may be passed on, now), taken together."""
        with self.mutex:
            return (self.note, [dict(i) for i in self.items if i['source'] != position and not i['withheld']],
                    self.clock())

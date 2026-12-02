"""The note: opus-sched-concrete1's locked note, copied byte for byte before any position; no writer request.

Its file hash and text hash are fixed in protocol.py (and so in LOCK.json); a copy that does not match stops the run before
any position. Every later attempt copies it the same way.
"""
import hashlib

from rsiagent_return_v3.records import claim, utc
from . import protocol as p


def copy_note(runtime):
    source = p.NOTE_RUN/'notes'/'sched'
    if p.sha(source/'NOTE.json') != p.NOTE_FILE_SHA256:
        raise RuntimeError('The locked note file changed')
    note = p.read(source/'NOTE.json')
    if note['sha256'] != p.NOTE_TEXT_SHA256 or hashlib.sha256(note['text'].encode()).hexdigest() != p.NOTE_TEXT_SHA256:
        raise RuntimeError('The locked note text changed')
    target = runtime.root/'notes'/'sched'
    target.mkdir(parents=True, exist_ok=True)
    (target/'NOTE.json').write_bytes((source/'NOTE.json').read_bytes())
    claim(runtime.root/'NOTES_LOCKED.json', dict(utc=utc(), positions_started=0, scores_read=False, copied_from=str(source),
                                                 note_file_sha256=p.NOTE_FILE_SHA256, note_text_sha256=p.NOTE_TEXT_SHA256,
                                                 writer_requests=0))
    return note

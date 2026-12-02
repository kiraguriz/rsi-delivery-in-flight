"""The group's one note, and the note as an exam's memory.

write_note is opus-live-round1's writer (writer.write_note) for any task: the same prompt, the same public source
record (the source attempt's programs and traces in step order, the last WRITER_SOURCE_CHARS characters, and the public
task text; never a transcript, a model response, a Verifier file or a score), the same rule that a reply repeating
fewer than CONCRETE_NUMBERS_MIN of the source's own numbers is asked again, at most WRITER_ATTEMPTS replies. An empty
note or no valid reply leaves the group without a note (None).

note_memory puts a note where an exam looks for memory: a frozen tree with the one file protocol.NOTE_FILE, which the
exam mounts read-only and lists in its opening message exactly as it does the original's memory.
"""
import hashlib
import json
import time

from opus_live_round_v1_20261109 import writer as live
from opus_transfer_live_20261102.mechanism import validate_note
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p

RULE = 'Fixed when the note is ready; counted later only in public Actor programs written after delivery, before any score'


def write_note(runtime, group, source_id, spec, *, ask=live.generate, clock=time.time):
    """The group's note from its source attempt, locked; None when the writer gives no valid non-empty note."""
    root = runtime.root / 'notes' / group
    source = runtime.root / 'positions' / source_id
    public, manifest, chars = live.source_record(source)
    instruction = spec['instruction']
    own = live.source_numbers(source, instruction)
    claim(root / 'SOURCE.json', dict(utc=utc(), epoch=clock(), group=group, source=source_id, public_files=manifest,
                                     record_chars=chars, writer_chars=len(public)))
    rejected = None
    for attempt in range(1, p.WRITER_ATTEMPTS + 1):
        runtime.guard()
        evidence = dict(public_files=manifest, text=public, prior_notes='', source_instruction=instruction)
        if rejected:
            evidence['previous_reply_rejected'] = rejected
        folder = root / 'writer' / str(attempt)
        claim(folder / 'PUBLIC_INPUT.json', evidence)
        started = clock()
        text, receipt, request_id = ask(runtime, group, evidence)
        claim(folder / 'RESULT.json', dict(
            utc=utc(), seconds=round(clock() - started, 3), request_id=request_id, raw_public_text=text,
            receipt_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        reason = live.problem(text, own)
        if reason is not None:
            rejected = (f'Your previous reply was rejected: {reason}. Return ONLY JSON {{"note":"..."}} with at most '
                        f'{p.NOTE_CAP} characters.')
            claim(folder / 'NOTE_REJECTED.json', dict(utc=utc(), reason=reason, request_id=request_id,
                                                      retry=attempt < p.WRITER_ATTEMPTS))
            continue
        note = json.loads(text)['note']
        validate_note(note, p.NOTE_CAP)
        if not note.strip():
            claim(root / 'NO_NOTE.json', dict(utc=utc(), reason='empty', request_id=request_id, replies=attempt))
            return None
        material = dict(text=note, sha256=p.digest(note), frozen_at=clock(), task=spec['task'], group=group,
                        source=source_id, writer_replies=attempt, request_id=request_id, same_task=True, concrete=True,
                        header=p.DELIVERY_HEADER, writer_system_sha256=p.digest(p.WRITER_SYSTEM))
        claim(root / 'NOTE.json', material)
        claim(root / 'NOTE_LOCK.json', dict(
            utc=utc(), scores_read=False, group=group, note_sha256=material['sha256'],
            note_file_sha256=sha(root / 'NOTE.json'), source_numbers_in_note=live.concrete(note, own),
            markers=live.markers(note, instruction), rule=RULE))
        return material
    claim(root / 'NO_NOTE.json', dict(utc=utc(), reason='no valid reply', replies=p.WRITER_ATTEMPTS))
    return None


def note_memory(material, target):
    """A frozen memory tree holding the note (under the header it is delivered with); returns its path."""
    from rsi_original_v1_20261109.phases import frozen
    if p.digest(material['text']) != material['sha256']:
        raise RuntimeError('Note text and hash differ')
    return frozen({p.NOTE_FILE: (p.DELIVERY_HEADER + '\n' + material['text'] + '\n').encode()}, target)

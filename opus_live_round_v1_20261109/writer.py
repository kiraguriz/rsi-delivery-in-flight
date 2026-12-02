"""One concrete note per group: opus-sched-concrete1's writer, unchanged, pointed at the group's own source attempt.

The writer sees the source attempt's public programs and traces in step order (the last protocol.WRITER_SOURCE_CHARS
characters) and the public task text; never a transcript, a model response, a verifier file or a score. A reply that repeats
fewer than protocol.CONCRETE_NUMBERS_MIN of the source's own numbers is asked again with that reason, at most
protocol.WRITER_ATTEMPTS replies. An empty note or no valid reply leaves the group without a note (returns None).
"""
import hashlib
import json
import re
import time

from opus_sparql_note_v1_20261105.writer import CODE, PATH, INTEGER_RUN, public_files, integers, squash
from opus_transfer_live_20261102.mechanism import validate_note
from rsi_share_v33.fence import SEALED
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p

NUMBER = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.])')


def source_record(root):
    files = public_files(root, p.SOURCE_FILES)
    text = '\n\n'.join(f'FILE {f.relative_to(root)}\n{f.read_text(errors="replace")}' for f in files)
    return text[-p.WRITER_SOURCE_CHARS:], {str(f.relative_to(root)): sha(f) for f in files}, len(text)


def source_numbers(root, instruction):
    text = ' '.join(f.read_text(errors='replace') for f in public_files(root, p.SOURCE_FILES))
    return set(NUMBER.findall(text))-set(NUMBER.findall(instruction))


def concrete(note, own):
    return sorted({x for x in NUMBER.findall(note) if len(x) >= 2 and x in own})


def markers(note, instruction):
    """The note's integer runs and code spans (opus-sparql-note1's extraction), locked with the note; no baseline screen."""
    out, plain, task_integers = [], squash(instruction), integers(instruction)
    for run in INTEGER_RUN.findall(note):
        values = sorted(integers(run))
        if len(values) >= p.INTEGER_RUN_MIN and not set(values) <= task_integers and all(c['value'] != values for c in out):
            out.append(dict(kind='integers', value=values, shown=run))
    for m in CODE.findall(note)+PATH.findall(note):
        key = squash(m.strip())
        if len(key) >= 4 and key not in plain and all(c['value'] != key for c in out):
            out.append(dict(kind='text', value=key, shown=m.strip()))
    return out[:p.MARKERS_MAX]


def problem(text, own):
    """Why a reply cannot be the note, in words the writer can act on; None if it can."""
    try:
        value = json.loads(text)
    except ValueError as exc:
        return f'it was not JSON ({str(exc)[:120]})'
    if not isinstance(value, dict) or 'note' not in value:
        return 'it was not a JSON object with a "note" field'
    note = value['note']
    if not isinstance(note, str):
        return 'its "note" was not a string'
    if len(note) > p.NOTE_CAP:
        return f'its note had {len(note)} characters, over the {p.NOTE_CAP}-character limit'
    match = SEALED.search(note)
    if match:
        return f'its note named a path the harness does not allow ("{match.group(0)}")'
    if note.strip() and len(concrete(note, own)) < p.CONCRETE_NUMBERS_MIN:
        return ('it was not concrete: it repeated fewer than {} of the exact numbers (settings, parameter values, results) '
                'that the source record shows'.format(p.CONCRETE_NUMBERS_MIN))
    return None


def generate(runtime, group, evidence):
    from model_providers_v2 import responses
    from rsi_share_v33.client import ROUTE
    name = 'writer-'+group
    token = ROUTE.set(dict(lane=name, phase='source_distillation', position=name, framework_role='writer'))
    try:
        result = runtime.luna.generate(system=p.WRITER_SYSTEM, operation='source_distillation',
                                       items=[responses.message('user', json.dumps(evidence, ensure_ascii=False))])
    finally:
        ROUTE.reset(token)
    return result.text, result.receipt, result.request_id


def write_note(runtime, group, source_id, *, ask=generate, clock=time.time):
    """The group's note from its source attempt, locked; None when the writer gives no valid non-empty note."""
    root = runtime.root/'notes'/group
    source = runtime.root/'positions'/source_id
    public, manifest, chars = source_record(source)
    instruction = p.task(p.TASK)['instruction']
    own = source_numbers(source, instruction)
    claim(root/'SOURCE.json', dict(utc=utc(), epoch=clock(), group=group, source=source_id, public_files=manifest,
                                   record_chars=chars, writer_chars=len(public)))
    rejected = None
    for attempt in range(1, p.WRITER_ATTEMPTS+1):
        runtime.guard()
        evidence = dict(public_files=manifest, text=public, prior_notes='', source_instruction=instruction)
        if rejected:
            evidence['previous_reply_rejected'] = rejected
        folder = root/'writer'/str(attempt)
        claim(folder/'PUBLIC_INPUT.json', evidence)
        started = clock()
        text, receipt, request_id = ask(runtime, group, evidence)
        claim(folder/'RESULT.json', dict(utc=utc(), seconds=round(clock()-started, 3), request_id=request_id,
            raw_public_text=text, receipt_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        reason = problem(text, own)
        if reason is not None:
            rejected = (f'Your previous reply was rejected: {reason}. Return ONLY JSON {{"note":"..."}} with at most '
                        f'{p.NOTE_CAP} characters.')
            claim(folder/'NOTE_REJECTED.json', dict(utc=utc(), reason=reason, request_id=request_id, retry=attempt < p.WRITER_ATTEMPTS))
            continue
        note = json.loads(text)['note']
        validate_note(note, p.NOTE_CAP)
        if not note.strip():
            claim(root/'NO_NOTE.json', dict(utc=utc(), reason='empty', request_id=request_id, replies=attempt))
            return None
        material = dict(text=note, sha256=hashlib.sha256(note.encode()).hexdigest(), frozen_at=clock(), task=p.TASK,
            group=group, source=source_id, writer_replies=attempt, request_id=request_id, same_task=True, concrete=True,
            header=p.DELIVERY_HEADER, writer_system_sha256=hashlib.sha256(p.WRITER_SYSTEM.encode()).hexdigest())
        claim(root/'NOTE.json', material)
        claim(root/'NOTE_LOCK.json', dict(utc=utc(), scores_read=False, group=group, note_sha256=material['sha256'],
            note_file_sha256=sha(root/'NOTE.json'), source_numbers_in_note=concrete(note, own),
            markers=markers(note, instruction),
            rule='Fixed when the note is ready; counted later only in public Actor programs written after delivery, before any score'))
        return material
    claim(root/'NO_NOTE.json', dict(utc=utc(), reason='no valid reply', replies=p.WRITER_ATTEMPTS))
    return None

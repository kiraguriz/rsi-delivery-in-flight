"""The concrete note: one Luna writer reply (at most protocol.WRITER_ATTEMPTS) over the source's public record, before any position.

opus-medium-note1's writer with two changes the user chose: the system prompt asks for the source's exact settings and dead
ends (protocol.WRITER_SYSTEM, cap protocol.NOTE_CAP), and a reply that repeats fewer than protocol.CONCRETE_NUMBERS_MIN of the
source's own numbers is asked again with that reason. What the writer sees is unchanged: the source's public programs and
traces in step order and the public task text; never a transcript, a model response, a verifier file or a score.
"""
import hashlib
import json
import re
import time

from opus_sparql_note_v1_20261105.writer import CODE, PATH, INTEGER_RUN, NoNote, public_files, integers, squash, present
from opus_transfer_live_20261102.mechanism import validate_note
from rsi_share_v33.fence import SEALED
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p

NUMBER = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.])')


def source_root():
    run, position = p.SOURCES[p.SCHED]
    return p.SCREEN_ROOT/run/'positions'/position


def source_record():
    root = source_root()
    files = public_files(root, p.SOURCE_FILES)
    text = '\n\n'.join(f'FILE {f.relative_to(root)}\n{f.read_text(errors="replace")}' for f in files)
    return text[-p.WRITER_SOURCE_CHARS:], {str(f.relative_to(root)): sha(f) for f in files}, len(text)


def baseline_roots():
    """Every earlier no-note attempt at the task: the re-screen's other seven and opus-medium-note1's sixteen N."""
    out = []
    for run in p.SCREEN_ATTEMPTS:
        for folder in sorted((p.SCREEN_ROOT/run/'positions').glob(p.SCHED+'-*')):
            if folder.name.rsplit('-', 2)[-2] in ('low', 'medium') and (folder/'START.json').exists() and folder != source_root():
                out.append(folder)
    out += [f for f in sorted((p.PREVIOUS/'positions').glob('sched-p*-N')) if (f/'START.json').exists()]
    return out


def baseline_programs():
    texts, manifest = {}, {}
    for root in baseline_roots():
        files = public_files(root, p.PROGRAM_FILES)
        texts[f'{root.parent.parent.name}/{root.name}'] = [f.read_text(errors='replace') for f in files]
        manifest.update({str(f): sha(f) for f in files})
    return texts, manifest


def source_numbers(instruction):
    text = ' '.join(f.read_text(errors='replace') for f in public_files(source_root(), p.SOURCE_FILES))
    return set(NUMBER.findall(text))-set(NUMBER.findall(instruction))


def concrete(note, instruction):
    own = source_numbers(instruction)
    return sorted({x for x in NUMBER.findall(note) if len(x) >= 2 and x in own})


def candidates(note, instruction):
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


def screen(markers, baseline):
    out = []
    for m in markers:
        hits = sorted(a for a, programs in baseline.items() if any(present(m, t) for t in programs))
        out.append(dict(m, baseline_attempts=len(hits), baseline_hits=hits, effective=len(hits) <= p.BASELINE_PRESENT_MAX))
    return out


def problem(text, instruction):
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
    if note.strip() and len(concrete(note, instruction)) < p.CONCRETE_NUMBERS_MIN:
        return ('it was not concrete: it repeated fewer than {} of the exact numbers (settings, parameter values, results) '
                'that the source record shows'.format(p.CONCRETE_NUMBERS_MIN))
    return None


def generate(runtime, evidence):
    from model_providers_v2 import responses
    from rsi_share_v33.client import ROUTE
    token = ROUTE.set(dict(lane='writer-sched', phase='source_distillation', position='writer-sched', framework_role='writer'))
    try:
        result = runtime.luna.generate(system=p.WRITER_SYSTEM, operation='source_distillation',
                                       items=[responses.message('user', json.dumps(evidence, ensure_ascii=False))])
    finally:
        ROUTE.reset(token)
    return result.text, result.receipt, result.request_id


def write_note(runtime, *, ask=generate):
    root = runtime.root/'notes'/'sched'
    public, manifest, chars = source_record()
    baseline, baseline_manifest = baseline_programs()
    pinned = p.read(p.HERE/'SOURCES.json')
    if manifest != pinned['public_files'] or baseline_manifest != pinned['baseline_programs']:
        raise RuntimeError('The source or baseline public record changed after the lock')
    instruction = p.task(p.SCHED)['instruction']
    rejected = None
    for attempt in range(1, p.WRITER_ATTEMPTS+1):
        runtime.guard()
        evidence = dict(public_files=manifest, text=public, prior_notes='', source_instruction=instruction)
        if rejected:
            evidence['previous_reply_rejected'] = rejected
        folder = root/'writer'/str(attempt)
        claim(folder/'PUBLIC_INPUT.json', evidence)
        started = time.time()
        text, receipt, request_id = ask(runtime, evidence)
        claim(folder/'RESULT.json', dict(utc=utc(), seconds=round(time.time()-started, 3), request_id=request_id,
            raw_public_text=text, receipt_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        reason = problem(text, instruction)
        if reason is not None:
            rejected = (f'Your previous reply was rejected: {reason}. Return ONLY JSON {{"note":"..."}} with at most '
                        f'{p.NOTE_CAP} characters.')
            claim(folder/'NOTE_REJECTED.json', dict(utc=utc(), reason=reason, request_id=request_id, retry=attempt < p.WRITER_ATTEMPTS))
            continue
        note = json.loads(text)['note']
        validate_note(note, p.NOTE_CAP)
        if not note.strip():
            claim(folder/'NOTE_EMPTY.json', dict(utc=utc(), request_id=request_id))
            raise NoNote('The writer found no approach that met the requirements; no position starts')
        run, position = p.SOURCES[p.SCHED]
        material = dict(text=note, sha256=hashlib.sha256(note.encode()).hexdigest(), frozen_at=time.time(), task=p.SCHED,
            notes=[dict(text=note, request_id=request_id, attempt=attempt, input_sha256=sha(folder/'PUBLIC_INPUT.json'))],
            source=dict(run=run, position=position, public_files=manifest, record_chars=chars, writer_chars=len(public)),
            same_task=True, concrete=True, header=p.DELIVERY_HEADER,
            writer_system_sha256=hashlib.sha256(p.WRITER_SYSTEM.encode()).hexdigest())
        claim(root/'NOTE.json', material)
        markers = screen(candidates(note, instruction), baseline)
        claim(root/'NOTE_LOCK.json', dict(utc=utc(), scores_read=False, positions_started=0, task=p.SCHED,
            note_sha256=material['sha256'], note_file_sha256=sha(root/'NOTE.json'), writer_replies=attempt,
            source_numbers_in_note=concrete(note, instruction), markers=markers,
            effective_markers=sum(m['effective'] for m in markers), baseline=sorted(baseline),
            table=dict(adopted_m_share=p.ADOPTED_M_SHARE, adopted_n_share=p.ADOPTED_N_SHARE,
                       not_adopted_markers_min=p.NOT_ADOPTED_MARKERS_MIN, baseline_present_max=p.BASELINE_PRESENT_MAX),
            rule='Fixed before any position; counted later only in public Actor programs, M vs N, before any score'))
        return material
    raise NoNote(f'No valid note in {p.WRITER_ATTEMPTS} writer replies; no position starts')


def reuse_earlier(runtime):
    """A later attempt delivers the first attempt's locked note unchanged (byte for byte); no writer request."""
    for root in p.attempts_before():
        if (root/'NOTES_LOCKED.json').exists():
            for rel in ('notes/sched/NOTE.json', 'notes/sched/NOTE_LOCK.json'):
                target = runtime.root/rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root/rel).read_bytes())
            claim(runtime.root/'notes'/'REUSED.json', dict(utc=utc(), from_attempt=root.name))
            return True
    return False


def pin_sources():
    _, manifest, chars = source_record()
    _, baseline = baseline_programs()
    result = p.read(source_root()/'actor/result.json')
    return dict(run=p.SOURCES[p.SCHED][0], position=p.SOURCES[p.SCHED][1], actor_status=result.get('status'),
                public_files=manifest, record_chars=chars, baseline_attempts=[str(r) for r in baseline_roots()],
                baseline_programs=baseline)


if __name__ == '__main__':
    (p.HERE/'SOURCES.json').write_text(json.dumps(pin_sources(), ensure_ascii=False, indent=1, sort_keys=True))
    v = p.read(p.HERE/'SOURCES.json')
    print('pinned', len(v['public_files']), 'source files,', len(v['baseline_attempts']), 'baseline attempts')

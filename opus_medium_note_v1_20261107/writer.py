"""The notes: one Luna writer reply per task over that task's source attempt, before any position starts.

opus-sparql-note1's writer, unchanged in what the writer sees and how a reply is checked (its system prompt with the note
cap raised to protocol.NOTE_CAP; the source's public programs and traces in step order; the public task text; never a
transcript, a model response, a verifier file or a score), once per task. The writer runs at high, as every earlier
writer did; the Actors run at medium.

When a note is accepted, three things are fixed with it before the first position starts (notes/<task>/NOTE.json and
NOTE_LOCK.json): its adoption markers, how many of the re-screen's other seven attempts at the task contain each marker
(a marker in at most protocol.BASELINE_PRESENT_MAX of them is effective), and which numbers of the source's own programs
the note repeats (answer reuse, descriptive only).
"""
import hashlib
import json
import re
import time
from pathlib import Path

from opus_sparql_note_v1_20261105.writer import (WRITER_SYSTEM, CODE, PATH, STANDALONE, INTEGER_RUN, NoNote, iteration,
                                                  public_files, integers, squash, present, problem as sparql_problem)
from opus_transfer_live_20261102.mechanism import validate_note
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p

NUMBER = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.])')


def source_root(name):
    run, position = p.SOURCES[name]
    return p.SCREEN_ROOT/run/'positions'/position


def source_record(name):
    """The source's public programs and traces in step order: (writer text, file manifest, full length)."""
    root = source_root(name)
    files = public_files(root, p.SOURCE_FILES)
    text = '\n\n'.join(f'FILE {f.relative_to(root)}\n{f.read_text(errors="replace")}' for f in files)
    return text[-p.WRITER_SOURCE_CHARS:], {str(f.relative_to(root)): sha(f) for f in files}, len(text)


def baseline_roots(name):
    """The re-screen's other started attempts at the task (low and medium)."""
    out = []
    for run in p.SCREEN_ATTEMPTS:
        for folder in sorted((p.SCREEN_ROOT/run/'positions').glob(name+'-*')):
            if folder.name.startswith(name+'-') and folder.name.rsplit('-', 2)[-2] in ('low', 'medium') \
                    and (folder/'START.json').exists() and folder != source_root(name):
                out.append(folder)
    return out


def baseline_programs(name):
    texts, manifest = {}, {}
    for root in baseline_roots(name):
        files = public_files(root, p.PROGRAM_FILES)
        texts[f'{root.parent.parent.name}/{root.name}'] = [f.read_text(errors='replace') for f in files]
        manifest.update({str(f): sha(f) for f in files})
    return texts, manifest


def candidates(note, instruction):
    """opus-sparql-note1's markers: integer runs first, then code spans and absolute paths, none already in the task text."""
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


def answer_reuse(note, name, instruction):
    """Descriptive: numbers in the note (two characters or more) that the source's own programs contain and the task
    text does not."""
    programs = ' '.join(f.read_text(errors='replace') for f in public_files(source_root(name), p.PROGRAM_FILES))
    own = set(NUMBER.findall(programs))-set(NUMBER.findall(instruction))
    repeated = sorted({x for x in NUMBER.findall(note) if len(x) >= 2 and x in own})
    return dict(numbers_from_source_programs=repeated, count=len(repeated),
                reading='A note that repeats the source\'s final settings is answer reuse; read beside the reviewer\'s comment')


def problem(text):
    return sparql_problem(text)


def generate(runtime, evidence, name):
    from model_providers_v2 import responses
    from rsi_share_v33.client import ROUTE
    position = 'writer-'+p.SHORT[name]
    token = ROUTE.set(dict(lane=position, phase='source_distillation', position=position, framework_role='writer'))
    try:
        result = runtime.luna.generate(system=WRITER_SYSTEM, operation='source_distillation',
                                       items=[responses.message('user', json.dumps(evidence, ensure_ascii=False))])
    finally:
        ROUTE.reset(token)
    return result.text, result.receipt, result.request_id


def write_note(runtime, name, *, ask=generate):
    """Return the task's locked note (material for its M arm), or raise; nothing here starts a position."""
    root = runtime.root/'notes'/p.SHORT[name]
    public, manifest, chars = source_record(name)
    baseline, baseline_manifest = baseline_programs(name)
    pinned = p.read(p.HERE/'SOURCES.json')[name]
    if manifest != pinned['public_files'] or baseline_manifest != pinned['baseline_programs']:
        raise RuntimeError('The source or baseline public record changed after the lock: '+name)
    instruction = p.task(name)['instruction']
    rejected = None
    for attempt in range(1, p.WRITER_ATTEMPTS+1):
        runtime.guard()
        evidence = dict(public_files=manifest, text=public, prior_notes='', source_instruction=instruction)
        if rejected:
            evidence['previous_reply_rejected'] = rejected
        folder = root/'writer'/str(attempt)
        claim(folder/'PUBLIC_INPUT.json', evidence)
        started = time.time()
        text, receipt, request_id = ask(runtime, evidence, name)
        claim(folder/'RESULT.json', dict(utc=utc(), seconds=round(time.time()-started, 3), request_id=request_id,
            raw_public_text=text, receipt_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        reason = problem(text)
        if reason is not None:
            rejected = (f'Your previous reply was rejected: {reason}. Return ONLY JSON {{"note":"..."}} with at most '
                        f'{p.NOTE_CAP} characters.')
            claim(folder/'NOTE_REJECTED.json', dict(utc=utc(), reason=reason, request_id=request_id, retry=attempt < p.WRITER_ATTEMPTS))
            continue
        note = json.loads(text)['note']
        validate_note(note, p.NOTE_CAP)
        if not note.strip():
            claim(folder/'NOTE_EMPTY.json', dict(utc=utc(), request_id=request_id))
            raise NoNote('The writer found nothing transferable for '+name+'; no position starts')
        run, position = p.SOURCES[name]
        material = dict(text=note, sha256=hashlib.sha256(note.encode()).hexdigest(), frozen_at=time.time(), task=name,
            notes=[dict(text=note, request_id=request_id, attempt=attempt, input_sha256=sha(folder/'PUBLIC_INPUT.json'))],
            source=dict(run=run, position=position, public_files=manifest, record_chars=chars, writer_chars=len(public)),
            same_task=True, header=p.DELIVERY_HEADER, writer_system_sha256=hashlib.sha256(WRITER_SYSTEM.encode()).hexdigest())
        claim(root/'NOTE.json', material)
        markers = screen(candidates(note, instruction), baseline)
        claim(root/'NOTE_LOCK.json', dict(utc=utc(), scores_read=False, positions_started=0, task=name,
            note_sha256=material['sha256'], note_file_sha256=sha(root/'NOTE.json'), writer_replies=attempt,
            answer_reuse=answer_reuse(note, name, instruction), markers=markers,
            effective_markers=sum(m['effective'] for m in markers),
            baseline=sorted(baseline), table=dict(adopted_m_share=p.ADOPTED_M_SHARE, adopted_n_share=p.ADOPTED_N_SHARE,
                not_adopted_markers_min=p.NOT_ADOPTED_MARKERS_MIN, baseline_present_max=p.BASELINE_PRESENT_MAX),
            rule='Fixed before any position; counted later only in public Actor programs, M vs N (and E), before any score'))
        return material
    raise NoNote(f'No valid note for {name} in {p.WRITER_ATTEMPTS} writer replies; no position starts')


def encouragement():
    """The E arm's fixed text as delivery material, frozen now (before any position)."""
    text = p.ENCOURAGEMENT
    return dict(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), frozen_at=time.time(), task=p.SCHED,
                header=p.DELIVERY_HEADER, encouragement_only=True)


def reuse_earlier(runtime):
    """A later attempt delivers the first attempt's locked notes and E text unchanged (copied byte for byte); no writer
    request. Returns False when no earlier attempt locked them."""
    for root in p.attempts_before():
        if (root/'NOTES_LOCKED.json').exists():
            for rel in [f'notes/{p.SHORT[n]}/NOTE.json' for n in p.TASKS]+[f'notes/{p.SHORT[n]}/NOTE_LOCK.json' for n in p.TASKS]+['notes/E.json']:
                target = runtime.root/rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root/rel).read_bytes())
            claim(runtime.root/'notes'/'REUSED.json', dict(utc=utc(), from_attempt=root.name))
            return True
    return False


def pin_sources():
    """SOURCES.json: each source's public file manifest and baseline program manifest, committed with the lock."""
    out = {}
    for name in p.TASKS:
        _, manifest, chars = source_record(name)
        _, baseline = baseline_programs(name)
        result = p.read(source_root(name)/'actor/result.json')
        out[name] = dict(run=p.SOURCES[name][0], position=p.SOURCES[name][1], actor_status=result.get('status'),
                         public_files=manifest, record_chars=chars, baseline_attempts=[str(r) for r in baseline_roots(name)],
                         baseline_programs=baseline)
    return out


if __name__ == '__main__':
    (p.HERE/'SOURCES.json').write_text(json.dumps(pin_sources(), ensure_ascii=False, indent=1, sort_keys=True))
    print('pinned', {k: len(v['public_files']) for k, v in p.read(p.HERE/'SOURCES.json').items()})

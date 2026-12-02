"""The note: one Luna writer reply over one earlier attempt's public record, before any position starts.

opus-sched-note2's writer, unchanged except for what is locked with the note. The writer gets what opus_transfer_live's
writer got (its system prompt, with the note cap raised to protocol.NOTE_CAP): the source's public programs and traces
in step order, and the public task text. Never a transcript, a model response, a verifier file or a score. A reply
that is not JSON {"note": ...}, is over the cap, or names a path the harness forbids is recorded and asked again with
the specific reason, at most protocol.WRITER_ATTEMPTS replies in all. An empty note, or no valid note, ends the run
before any position; so does any other writer failure (an unknown request among them, never resent).

When a note is accepted, three things are fixed with it before the first position starts (NOTE.json, NOTE_LOCK.json):
how much of the source's saved query it repeats (descriptive only), its adoption markers, and for each marker how many
of the eight baseline attempts' public programs contain it (a marker in at most protocol.BASELINE_PRESENT_MAX of them
is effective). The same present() decides markers in the run's programs later.
"""
import hashlib
import json
import re
import time
from pathlib import Path

from opus_transfer_live_20261102.mechanism import WRITER_SYSTEM as LIVE_WRITER_SYSTEM, validate_note
from rsi_share_v33.fence import SEALED
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p

WRITER_SYSTEM = LIVE_WRITER_SYSTEM.replace('at most 600 characters', f'at most {p.NOTE_CAP} characters')
if WRITER_SYSTEM == LIVE_WRITER_SYSTEM:
    raise RuntimeError('The live writer prompt changed; the note cap was not applied')
CODE = re.compile(r'`([^`\n]{4,160})`')
PATH = re.compile(r'(?<![\w./-])(/(?:[\w.-]+/)+[\w.-]+)')
STANDALONE = re.compile(r'(?<![\w.])\d+(?![\w.])')
INTEGER_RUN = re.compile(r'(?<![\w.])\d+(?:\s*[,/]\s*\d+){%d,}(?![\w.])' % (p.INTEGER_RUN_MIN-1))


class NoNote(RuntimeError):
    """No usable note: the run ends before any position, since there is nothing to compare."""


def iteration(folder):
    return int(folder.name.split('_', 1)[1])


def public_files(root, names):
    root = Path(root)
    return [f for folder in sorted((root/'actor').glob('iter_*'), key=iteration)
            for f in (folder/n for n in names) if f.is_file() and not f.is_symlink()]


def source_record(root=None):
    """The source's public programs and traces in step order: (writer text, file manifest, full length)."""
    root = Path(root or p.SOURCE_ROOT)
    files = public_files(root, p.SOURCE_FILES)
    text = '\n\n'.join(f'FILE {f.relative_to(root)}\n{f.read_text(errors="replace")}' for f in files)
    return text[-p.WRITER_SOURCE_CHARS:], {str(f.relative_to(root)): sha(f) for f in files}, len(text)


def baseline_programs():
    """The eight other earlier attempts' public programs: ({attempt: [program texts]}, {path: sha256})."""
    texts, manifest = {}, {}
    for root in p.baseline_roots():
        files = public_files(root, p.PROGRAM_FILES)
        texts[f'{root.parent.parent.name}/{root.name}'] = [f.read_text(errors='replace') for f in files]
        manifest.update({str(f): sha(f) for f in files})
    return texts, manifest


def integers(text):
    return {int(x) for x in STANDALONE.findall(text)}


def squash(text):
    return re.sub(r'\s+', '', text).replace('"', "'")


def source_query(root=None):
    """The source's saved query: the heredoc lines its program wrote to QUERY_TARGET, without blanks and comments."""
    text = (Path(root or p.SOURCE_ROOT)/p.SOURCE_QUERY_PROGRAM).read_text()
    found = re.search(r"cat\s*>\s*%s\s*<<\s*'?(\w+)'?\n(.*?)\n\1\n" % re.escape(p.QUERY_TARGET), text, re.S)
    if not found:
        raise RuntimeError('The source program no longer writes the saved query')
    return [line for line in found.group(2).splitlines() if line.strip() and not line.strip().startswith('#')]


def query_overlap(note, lines=None, instruction=None):
    """Descriptive only: how many of the source query's own lines (whitespace removed; prefixes, the task's SELECT line
    and lines shorter than QUERY_LINE_MIN left out) the note repeats, and which SPARQL keywords it contains."""
    lines = source_query() if lines is None else lines
    task_text = squash(p.task()['instruction'] if instruction is None else instruction)
    own = [squash(x) for x in lines if not x.strip().upper().startswith('PREFIX')]
    own = [x for x in own if len(x) >= p.QUERY_LINE_MIN and x not in task_text]
    plain = squash(note)
    words = [w for w in p.QUERY_KEYWORDS
             if re.search(r'(?<![A-Za-z_])%s(?![A-Za-z_])' % r'\s+'.join(map(re.escape, w.split())), note)]
    return dict(source_query_lines=len(own), lines_in_note=sum(x in plain for x in own), keywords_in_note=words)


def candidates(note, instruction):
    """Integer-set markers (runs of at least INTEGER_RUN_MIN integers) first, then text markers (code spans and absolute
    paths, whitespace-free), of the note that the public task text does not already contain; at most MARKERS_MAX."""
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


def present(marker, text):
    """A text marker appears whitespace-free; an integer marker's values all appear as standalone integers."""
    if marker['kind'] == 'text':
        return marker['value'] in squash(text)
    return set(marker['value']) <= integers(text)


def screen(markers, baseline):
    """Each marker with the number of baseline attempts (any of whose programs) contain it, and whether it is effective."""
    out = []
    for m in markers:
        hits = sorted(a for a, programs in baseline.items() if any(present(m, t) for t in programs))
        out.append(dict(m, baseline_attempts=len(hits), baseline_hits=hits,
                        effective=len(hits) <= p.BASELINE_PRESENT_MAX))
    return out


def problem(text):
    """Why a writer reply cannot be accepted as the note, in words the writer can act on; None if it can."""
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
    return None


def generate(runtime, evidence):
    from model_providers_v2 import responses
    from rsi_share_v33.client import ROUTE
    token = ROUTE.set(dict(lane='writer', phase='source_distillation', position='writer', framework_role='writer'))
    try:
        result = runtime.luna.generate(system=WRITER_SYSTEM, operation='source_distillation',
                                       items=[responses.message('user', json.dumps(evidence, ensure_ascii=False))])
    finally:
        ROUTE.reset(token)
    return result.text, result.receipt, result.request_id


def write_note(runtime, *, ask=generate, pinned=None, pinned_baseline=None):
    """Return the locked note (material for the M arm), or raise; nothing here starts a position."""
    root = runtime.root/'writer'
    plan = p.read(p.HERE/'PLAN.json') if pinned is None or pinned_baseline is None else None
    public, manifest, chars = source_record()
    if manifest != (plan['source']['public_files'] if pinned is None else pinned):
        raise RuntimeError('The source public record changed after the plan')
    baseline, baseline_manifest = baseline_programs()
    if baseline_manifest != (plan['baseline']['program_files'] if pinned_baseline is None else pinned_baseline):
        raise RuntimeError('The baseline programs changed after the plan')
    instruction = p.task()['instruction']
    rejected = None
    for attempt in range(1, p.WRITER_ATTEMPTS+1):
        runtime.guard()
        evidence = dict(public_files=manifest, text=public, prior_notes='', source_instruction=instruction)
        if rejected:
            evidence['previous_reply_rejected'] = rejected
        folder = root/str(attempt)
        claim(folder/'PUBLIC_INPUT.json', evidence)
        started = time.time()
        text, receipt, request_id = ask(runtime, evidence)
        claim(folder/'RESULT.json', dict(utc=utc(), seconds=round(time.time()-started, 3), request_id=request_id,
            raw_public_text=text, receipt_sha256=hashlib.sha256(
                json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        reason = problem(text)
        if reason is not None:
            rejected = (f'Your previous reply was rejected: {reason}. Return ONLY JSON {{"note":"..."}} with at most '
                        f'{p.NOTE_CAP} characters.')
            claim(folder/'NOTE_REJECTED.json', dict(utc=utc(), reason=reason, request_id=request_id,
                                                    retry=attempt < p.WRITER_ATTEMPTS))
            continue
        note = json.loads(text)['note']
        validate_note(note, p.NOTE_CAP)
        if not note.strip():
            claim(folder/'NOTE_EMPTY.json', dict(utc=utc(), request_id=request_id))
            raise NoNote('The writer found nothing transferable; no position starts')
        material = dict(text=note, sha256=hashlib.sha256(note.encode()).hexdigest(), frozen_at=time.time(),
            notes=[dict(text=note, request_id=request_id, attempt=attempt,
                        input_sha256=sha(folder/'PUBLIC_INPUT.json'))],
            source=dict(run=p.SOURCE_RUN, position=p.SOURCE_POSITION, tokens=p.SOURCE_TOKENS, public_files=manifest,
                        record_chars=chars, writer_chars=len(public)),
            same_task=True, header=p.DELIVERY_HEADER,
            writer_system_sha256=hashlib.sha256(WRITER_SYSTEM.encode()).hexdigest())
        claim(runtime.root/'NOTE.json', material)
        markers = screen(candidates(note, instruction), baseline)
        claim(runtime.root/'NOTE_LOCK.json', dict(utc=utc(), scores_read=False, positions_started=0,
            note_sha256=material['sha256'], note_file_sha256=sha(runtime.root/'NOTE.json'), writer_replies=attempt,
            query_overlap=query_overlap(note, instruction=instruction), markers=markers,
            effective_markers=sum(m['effective'] for m in markers),
            baseline_manifest_sha256=hashlib.sha256(json.dumps(baseline_manifest, sort_keys=True).encode()).hexdigest(),
            table=dict(adopted_m_share=p.ADOPTED_M_SHARE, adopted_n_share=p.ADOPTED_N_SHARE,
                       not_adopted_markers_min=p.NOT_ADOPTED_MARKERS_MIN, baseline_present_max=p.BASELINE_PRESENT_MAX),
            rule='Fixed before any position; counted later only in public Actor programs, M vs N, before any score'))
        return material
    raise NoNote(f'No valid note in {p.WRITER_ATTEMPTS} writer replies; no position starts')

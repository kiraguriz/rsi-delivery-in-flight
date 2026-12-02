"""Finite-wave text memory visibility, incremental delivery and public routing evidence.

All arms retain the same bank-building and verification pipeline. sync publishes
across its finite wave boundary, on_finish after each author is distilled, and
live additionally exposes process notes. Writers cannot read unfinished sibling
notes. Short exact duplicates are rejected; proactive payloads are incremental.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import re
import shlex
import threading
import time
from pathlib import Path

from share_as_you_go_v8 import notes
from . import protocol, transport

ACTOR_HANDOFF = '/home/user/actor_handoff.md'
CANDIDATE_KEY = 'phase1-candidate-'
SHARE_LINE = re.compile(r'^share\s+(fact|tried|idea)\b\s*(.*)$')
_current = threading.local()


def current():
    """The branch context of this thread while its Actor is in its work phase, else None."""
    return getattr(_current, 'context', None)


def _diff(before, after):
    return {'created': sorted(set(after) - set(before)), 'deleted': sorted(set(before) - set(after)),
            'modified': sorted(n for n in set(before) & set(after) if before[n] != after[n])}


def note_name(note, wave):
    return f"{protocol.NOTE_DIR}/{wave}-{note['author']}-n{note['id']:02d}.md"


def note_file(note, wave):
    """The shared-memory file of one note: the same text in every arm."""
    return (f"UNVERIFIED NOTE: no Verifier has checked it.\n"
            f"Written by sibling agent {note['author']} at step {note['step']} of {wave}, while working on its "
            f"own project.\nkind: {note['kind']}\nnote: {note['text']}\n")


def split_shares(code):
    """Leading share lines of a bash program -> (notes, problems, the rest of the program).

    Blank lines and shell options (`set ...`) before or between the share lines stay in the rest, so the
    program after the notes runs exactly as written.
    """
    lines, kept, found, problems, i = code.split('\n'), [], [], [], 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line.startswith('set ') or line.startswith('#'):
            kept.append(lines[i])
            i += 1
            continue
        if not line.startswith('share '):
            break
        match = SHARE_LINE.match(line)
        if not match or not match.group(2).strip():
            problems.append('expected: share fact|tried|idea "<text>"')
        else:
            kind, rest = match.group(1), match.group(2).strip()
            try:
                parts = shlex.split(rest)
                text = parts[0] if len(parts) == 1 else rest
            except ValueError:
                text = rest
            text = text.strip().strip('"\'').strip()
            if text:
                found.append((kind, text))
            else:
                problems.append('empty note')
        i += 1
    if not found and not problems:
        return [], [], code
    tail = lines[i:]
    rest = '\n'.join(kept + tail)
    return found, problems, rest if any(l.strip() and not l.strip().startswith(('set ', '#')) for l in tail) else ''


@dataclasses.dataclass
class Branch:
    name: str
    state: 'WaveState'
    hooks: object = None
    vm: object = None
    step: int = 0
    synced: int = 0
    start_bank: dict = dataclasses.field(default_factory=dict)
    shown: set = dataclasses.field(default_factory=set)
    shown_hashes: dict = dataclasses.field(default_factory=dict)


class MemoryBoard(notes.Board):
    """v8's board with v5 note text (protocol.NOTE_TEXT_CAP, no automatic evidence). Every note is released
    when written, in both arms, and a release is the note's write into the bank; only live shows released
    notes to siblings (Injector)."""

    def __init__(self, group, emit, *, clock, on_release):
        super().__init__(group, emit, clock=clock)
        self.on_release = on_release

    def write(self, author, step, kind, text, proof=''):
        if author not in self.group['position_ids'] or author in self.ended:
            raise ValueError('inactive/foreign author')
        text = text[:protocol.NOTE_TEXT_CAP]
        # Suppress exact normalized repeats within the same wave. No semantic
        # model/checker is added and all rejected attempts remain auditable.
        normalized = ' '.join(text.split()).casefold()
        if any(' '.join(n['text'].split()).casefold() == normalized for n in self.notes):
            self.event('note_duplicate_rejected', author=author, step=step)
            raise ValueError('duplicate incremental note')
        note = {'id': len(self.notes) + 1, 'author': author, 'step': step, 'kind': kind, 'text': text,
                'evidence': '', 'written_at': self.clock(), 'released_at': None,
                'tokens': notes.tokens_in_note(text)}
        self.notes.append(note)
        self.event('note_written', note=copy.deepcopy(note))
        if notes.STOP.search(text):
            self.event('note_stop_judgment', note_id=note['id'], author=author)
        self.release(note)
        return note

    def visible(self, recipient):
        # One proactive exposure per recipient; the durable note file remains
        # available for autonomous rereading after a summary or later turn.
        seen=self.seen.get(recipient,set())
        return [n for n in super().visible(recipient) if n['id'] not in seen]

    def render(self, chosen, recipient):
        if not chosen:
            return ''
        lines = [notes.HEADER]
        for note in chosen:
            new = 'NEW ' if note['id'] not in self.seen.get(recipient, set()) else '    '
            lines.append(f"{new}#{note['id']}  agent {note['author']}, step {note['step']}, {note['kind']}: "
                         f"{note['text']}")
        return '\n'.join(lines)

    def release(self, note):
        first = note['released_at'] is None
        super().release(note)
        if first:
            self.on_release(note)


class WaveState:
    def __init__(self, arm, branches, *, root, events, memory_dir, start_dir, install, audit, clock=time.monotonic):
        if arm not in protocol.ARMS:
            raise ValueError('unknown arm')
        self.arm, self.root, self.events, self.clock = arm, Path(root), Path(events), clock
        self.memory_dir, self.start_dir, self.install, self.audit = Path(memory_dir), Path(start_dir), install, audit
        self.visible = protocol.VISIBLE[arm]
        self.notes_visible = protocol.NOTES_VISIBLE[arm]        # v15: [TEAM NOTES] (live only)
        self.delivers = protocol.DELIVERS[arm]                  # v15: None, 'commit' or 'every'
        self.committed = set()                                  # v15: authors whose commit has run
        self.lock = threading.RLock()
        self.version, self.bank, self.bank_dir = 0, {}, None
        self.start_bank = {}
        self.working = set()
        self.committing, self.held = False, {}
        self.branches = {name: Branch(name, self) for name in branches}
        self.board = MemoryBoard({'group_id': self.root.name, 'arm': 'live' if self.notes_visible else 'none',
                                  'position_ids': list(branches)}, self.event, clock=clock, on_release=self.persist)

    def event(self, kind, **fields):
        record = dict(utc=time.time(), monotonic=self.clock(), kind=kind, wave_arm=self.arm, wave_index=int(self.root.name.split('_')[-1]), **fields)
        with self.lock, self.events.open('a') as stream:
            stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + '\n')

    def read(self):
        from explore.practice_loop import _read_memory_tree
        return _read_memory_tree(str(self.memory_dir))

    def begin(self, bank):
        """The pre-wave bank (start_dir holds the same files) every branch of sync starts from."""
        with self.lock:
            self.start_bank = dict(bank)
            self.bank = dict(bank)

    def start_snapshot(self, name):
        """The memory a branch starts its project from: live, the latest bank; sync, the pre-wave bank."""
        with self.lock:
            branch = self.branches[name]
            if self.visible and self.version:
                directory, version, bank = self.bank_dir, self.version, dict(self.bank)
            else:
                directory, version, bank = self.start_dir, 0, dict(self.start_bank)
            branch.synced, branch.start_bank = version, bank
            self.event('branch_started', branch=name, memory_version=version, memory_files=sorted(bank))
            return directory

    def publish(self, bank, author, source):
        """A write to the bank: an immutable copy. live gives it to running siblings; v15: on_finish only at a commit,
        without the raw notes of authors not yet committed; sync never."""
        with self.lock:
            if self.delivers == 'commit':
                if source != 'commit':
                    self.event('memory_changed', author=author, source=source, working=sorted(self.working),
                               files={n: hashlib.sha256(d).hexdigest() for n, d in sorted(bank.items())})
                    return
                self.committed.add(author)
                withheld = sorted(n for n in bank if self.unfinished_note(n))
                bank = {n: d for n, d in bank.items() if n not in withheld}
                if withheld:
                    self.event('notes_withheld', author=author, files=withheld)
            self.version += 1
            target = self.root / 'published' / f'v{self.version:03d}'
            for name, data in bank.items():
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            target.mkdir(parents=True, exist_ok=True)
            self.bank, self.bank_dir = dict(bank), target
            self.event('memory_published', version=self.version, author=author, source=source,
                       working=sorted(self.working), deliverable=self.visible,
                       files={n: hashlib.sha256(d).hexdigest() for n, d in sorted(bank.items())})

    def unfinished_note(self, name):
        """v15: a raw note file (note_name) whose author's commit has not run."""
        match = re.fullmatch(re.escape(protocol.NOTE_DIR) + r'/' + re.escape(self.root.name) + r'-(.+)-n\d+\.md', name)
        return bool(match) and match.group(1) not in self.committed

    def persist(self, note):
        """Write one released note into the bank, or hold it while a commit runs."""
        name, data = note_name(note, self.root.name), note_file(note, self.root.name).encode()
        with self.lock:
            if self.committing:
                self.held[name] = (data, note['id'], note['author'])
                self.event('note_persist_held', note_id=note['id'], author=note['author'], file=name)
                return
            bank = self.read()
            bank[name] = data
            self.install(str(self.memory_dir), bank)
            self.event('note_persisted', note_id=note['id'], author=note['author'], file=name, held=False)
            self.publish(bank, author=note['author'], source='note')

    def _write_held(self, files):
        """Under the lock: add the held notes to a bank about to be installed."""
        for name, (data, note_id, author) in sorted(self.held.items()):
            files[name] = data
            self.event('note_restored' if note_id is None else 'note_persisted',
                       note_id=note_id, author=author, file=name, held=True)
        self.held.clear()
        return files

    def begin_commit(self, author=None):
        with self.lock:
            self.committing = True
            # The writer of every arm sees committed experience plus its own
            # raw notes, never another author's uncommitted process notes.
            bank = self.read()
            keep = {}
            for name, data in bank.items():
                if self.unfinished_note(name) and not name.startswith(
                        f"{protocol.NOTE_DIR}/{self.root.name}-{author}-n"):
                    self.held[name] = (data, None, 'pending')
                else:
                    keep[name] = data
            self.install(str(self.memory_dir), keep)

    def merging_install(self, base):
        """hooks.install_memory for one commit: notes held during it join the bank it installs.

        The distiller never saw them, so adding them back loses nothing it decided.
        """
        canonical = self.memory_dir.resolve()

        def install(path, files):
            if Path(path).resolve() != canonical:
                return base(path, files)
            with self.lock:
                return base(path, self._write_held(dict(files)))
        return install

    def end_commit(self, author, success=True):
        """After a commit, or its failure: write what is still held, then publish the bank."""
        with self.lock:
            self.committing = False
            bank = self.read()
            if self.held:
                self.install(str(self.memory_dir), self._write_held(bank))
            if success:
                self.committed.add(author)
                self.publish(bank, author=author, source='commit')
            else:
                self.event('commit_failed_unpublished',author=author)

    def finish(self, name, reason='work_phase_ended'):
        with self.lock:
            self.working.discard(name)
            self.board.finish(name, reason)


def branch_hooks(base, state, name, upstream_run_attempt):
    """The branch's PracticeHooks: its Actor work phase runs with share interception and request blocks."""
    branch = state.branches[name]
    branch.hooks = base

    def run_attempt(prompt, vm, cfg, sink, **kwargs):
        if getattr(cfg, 'practice_done_requires', '') != ACTOR_HANDOFF:
            return upstream_run_attempt(prompt, vm, cfg, sink, **kwargs)
        branch.vm = vm
        with state.lock:
            state.working.add(name)
        kwargs['program_executor'] = executor(branch, vm, kwargs.get('program_executor'))
        _current.context = branch
        try:
            return upstream_run_attempt(prompt, vm, cfg, sink, **kwargs)
        finally:
            _current.context = None

    def capture_project(vm, key, host_dir, **kwargs):
        result = base.capture_project(vm, key, host_dir, **kwargs)
        if key.startswith(CANDIDATE_KEY) and result.get('ok'):
            state.finish(name)     # the submitted candidate is captured; this Actor's work phase is over
        return result

    return dataclasses.replace(base, run_attempt=run_attempt, capture_project=capture_project)


def executor(branch, vm, delegate=None):
    """Model programs of a working Actor: leading `share` lines are notes; the rest of the program runs."""
    from env.vm import Trace
    run = delegate or getattr(vm, 'model_program', None) or vm.run_script
    state, board = branch.state, branch.state.board

    def record(kind, text):
        draft = {'id': len(board.notes) + 1, 'author': branch.name, 'step': branch.step, 'kind': kind,
                 'text': text[:protocol.NOTE_TEXT_CAP]}
        wave = state.root.name
        # the memory file this note would become passes the memory audit, or it is not recorded
        if state.audit(note_name(draft, wave) + '\n' + note_file(draft, wave)):
            board.event('share_fenced', author=branch.name, step=branch.step)
            return 'Note not recorded (it names a sealed or unrelated surface).'
        try:
            note = board.write(branch.name, branch.step, kind, text)
        except ValueError as exc:
            board.event('share_rejected', author=branch.name, step=branch.step, reason=str(exc))
            return 'Note not recorded ('+str(exc)+').' 
        cut = f', cut to {protocol.NOTE_TEXT_CAP} characters' if len(text) > protocol.NOTE_TEXT_CAP else ''
        return f"Note recorded (#{note['id']}{cut})."

    def execute(lang, code, timeout=600, cap=0, **kwargs):
        text = code if isinstance(code, str) else ''
        receipts = []
        if (lang or '').strip().lower() in {'bash', 'sh'}:
            found, problems, rest = split_shares(text)
            if found or problems:
                with state.lock:
                    receipts = [record(kind, note_text) for kind, note_text in found]
                    for problem in problems:
                        board.event('share_invalid', author=branch.name, step=branch.step, reason=problem)
                        receipts.append(f'Note not recorded (invalid share line: {problem}).')
                if not rest:
                    ok = all(r.startswith('Note recorded') for r in receipts)
                    return Trace(stdout='\n'.join(receipts), exit_code=0 if ok else 2, secs=0, timed_out=False)
                text = code = rest
            elif notes.NONLEADING.search(text):
                board.event('share_not_leading', author=branch.name, step=branch.step)
        trace = run(lang, code, timeout=timeout, cap=cap, **kwargs)
        with state.lock:
            board.record_commands(branch.name, branch.step, [text])
        if receipts:
            head = '\n'.join(receipts) + '\n'
            trace = dataclasses.replace(trace, stdout=head + (trace.stdout or ''), context_stdout=(
                None if trace.context_stdout is None else head + trace.context_stdout))
        return trace

    return execute


def memory_block(state, branch, estimator):
    """live: push a changed bank into the branch and list what is new since its project started."""
    with state.lock:
        version, bank, directory = state.version, dict(state.bank), state.bank_dir
    if not state.visible or version == 0:
        return '', None
    if version > branch.synced:
        for attempt in range(1, protocol.PUSH_ATTEMPTS + 1):    # a push replaces ~/.memory whole: repeatable
            try:
                if branch.hooks.push_memory(branch.vm, str(directory)):
                    break
                error = 'push returned False'
            except Exception as exc:                            # noqa: BLE001 - recorded, then retried
                error = f'{type(exc).__name__}: {exc}'
            state.event('memory_push_failed', recipient=branch.name, version=version, attempt=attempt, error=error)
        else:
            raise RuntimeError('memory push to a running branch failed')
        state.event('memory_delivered', recipient=branch.name, version=version, step=branch.step, working=True)
        branch.synced = version
    changes = _diff(branch.start_bank, bank)
    changed = [name for name in changes['created']+changes['modified']
               if branch.shown_hashes.get(name)!=hashlib.sha256(bank[name]).hexdigest()]
    if not changed and not changes['deleted']:
        return '', version
    # new files first, so a cut at the allowance drops files already listed to this branch
    ordered = sorted(changed, key=lambda name: (name in branch.shown, name))
    lines = [('NEW ' if name not in branch.shown else '    ') + f'{name} ({len(bank[name])} bytes)'
             for name in ordered]
    head = ('[MEMORY UPDATE] (siblings wrote to the shared memory while you worked: verified experience after a '
            f'Verifier checked it, and unverified notes under {protocol.NOTE_DIR}/. /home/user/.memory now holds them; '
            'read the files you need with cat. NEW = not listed to you before.)\n'
            f"Created or changed since your project started:\n")
    tail = f"\nDeleted since your project started: {changes['deleted']}" if changes['deleted'] else ''
    while lines and len(estimator.tokenizer.encode(head + '\n'.join(lines) + tail,
                                                   add_special_tokens=False).ids) > protocol.MEMORY_BLOCK_CAP:
        lines = lines[:-1]
    branch.shown.update(ordered[:len(lines)])
    for name in ordered[:len(lines)]:branch.shown_hashes[name]=hashlib.sha256(bank[name]).hexdigest()
    return head + '\n'.join(lines) + tail, version


class Injector:
    """The installed llm transport: working Actors' requests get the arm's blocks and the share reminder;
    every other request (other roles, the Actor's context summaries) reaches the backend unchanged.
    v7: the framework's own user text is passed on to the transport (transport.framework_text), so that when a
    conversation is compacted never depends on the blocks; the user text sent is unchanged."""

    def __init__(self, backend, estimator, *, input_upper):
        self.backend, self.estimator, self.input_upper = backend, estimator, input_upper

    def __call__(self, *, model, system, user, history=None, **kwargs):
        from core.actor import SUMMARIZER_SYSTEM
        branch = current()
        if branch is None or system == SUMMARIZER_SYSTEM:
            return self.backend(model=model, system=system, user=user, history=history, **kwargs)
        with transport.framework_text(user):
            return self._inject(branch, model=model, system=system, user=user, history=history, **kwargs)

    def _inject(self, branch, *, model, system, user, history=None, **kwargs):
        from llm.client import _request_messages
        state = branch.state
        branch.step += 1
        block, version = memory_block(state, branch, self.estimator)
        base = user + ('\n\n' + block if block else '') + '\n\n' + protocol.SHARE_REMINDER
        messages = _request_messages(system, base, history=history)
        with state.lock:
            if state.notes_visible:
                try:
                    selection, sent = state.board.choose(branch.name, messages, self.estimator,
                                                         input_upper=self.input_upper, cap=protocol.NOTES_CAP)
                    final = sent[-1]['content'] if selection.text else base
                except ValueError:     # the request alone exceeds the input reservation; the backend refuses it
                    selection, final = notes.Selection([], '', [], 0), base
            else:
                selection, final = notes.Selection([], '', [], 0), base
            sent_at = state.clock()
            digest = hashlib.sha256(json.dumps([system, final, history or []], ensure_ascii=False,
                                               default=str).encode()).hexdigest()
            state.event('actor_request', recipient=branch.name, step=branch.step, memory_version=version,
                        notes=[n['id'] for n in selection.notes], payload_sha256=digest)
            state.board.dispatched(branch.name, branch.step, selection, f'{branch.name}:{branch.step}', digest,
                                   sent_at)
        return self.backend(model=model, system=system, user=final, history=history, **kwargs)


def install(backend, estimator, *, input_upper):
    from llm.client import install_transport
    injector = Injector(backend, estimator, input_upper=input_upper)
    install_transport(injector)
    return injector

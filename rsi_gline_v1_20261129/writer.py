"""The shared writer with empty replies consuming one of the three attempts."""
from contextvars import ContextVar
import hashlib
import json
import time

from opus_live_round_v1_20261109 import writer as live
from opus_transfer_live_20261102.mechanism import validate_note
from rsiagent_return_v3.records import claim, sha, utc
from rsi_ours_v1_20261109 import protocol as p
from rsi_ours_v1_20261109.notes import RULE

EMPTY_REASON = ('the note was empty although the source attempt ended done after passing its independent '
                'verification, so its record does show an approach to write down')


# The shared runner supplies a three-argument writer closure. Bind the retry check
# to its writer thread without changing that closure or other concurrent groups.
retry_deadline = ContextVar('gline_writer_expired', default=lambda: False)


# The writer input is serialized, fitted and admitted after ask() starts.
# The raw HTTP boundary also covers reconnects. ContextVars isolate actor threads.
wire_check = ContextVar('gline_writer_wire_check', default=None)


def install_wire_check(client):
    from model_providers_v2.http import NotSent
    from opus_hard_screen_v7_20261104.cpa_refusal import CPARefused, HTTPClient, load_key

    http = client.http
    inner = http.inner

    class WriterDeadline(CPARefused):
        # Patient's non-reconnect branch for a proven unsent, final local response.
        # No proxy refusal is published: RefusalAwareHTTP.take() has no server reply.
        def __init__(self):
            NotSent.__init__(self, 'Writer retry expired before send')

    def before_send():
        check = wire_check.get()
        if check and check():
            raise WriterDeadline()

    class Opener:
        def __init__(self, opener):
            self.inner = opener

        def open(self, *args, **kwargs):
            # HTTPClient has now serialized its body and built the actual Request.
            before_send()
            return self.inner.open(*args, **kwargs)

    if isinstance(inner, HTTPClient):
        inner.opener = Opener(inner.opener)

    class Checked:
        def call(self, *args, **kwargs):
            if inner is not None:
                if not isinstance(inner, HTTPClient):
                    before_send()
                return inner.call(*args, **kwargs)
            connection = HTTPClient(http.profile.base_url, load_key(http.profile))
            connection.opener = Opener(connection.opener)
            return connection.call(*args, **kwargs)

    http.inner = Checked()
    guard = http.patience['guard']

    def reconnect_guard():
        check = wire_check.get()
        if check and check():
            raise NotSent('Writer retry expired before reconnect')
        guard()

    http.patience['guard'] = reconnect_guard


def write_note(runtime, group, source_id, spec, *, ask=live.generate, clock=time.time, expired=None):
    """The group's note from its source attempt, locked; None when the writer gives no valid non-empty note."""
    root = runtime.root / 'notes' / group
    source = runtime.root / 'positions' / source_id
    public, manifest, chars = live.source_record(source)
    instruction = spec['instruction']
    own = live.source_numbers(source, instruction)
    claim(root / 'SOURCE.json', dict(utc=utc(), epoch=clock(), group=group, source=source_id, public_files=manifest,
                                     record_chars=chars, writer_chars=len(public)))
    expired = retry_deadline.get() if expired is None else expired
    rejected = None
    for attempt in range(1, p.WRITER_ATTEMPTS + 1):
        runtime.guard()
        evidence = dict(public_files=manifest, text=public, prior_notes='', source_instruction=instruction)
        if rejected:
            evidence['previous_reply_rejected'] = rejected
        folder = root / 'writer' / str(attempt)
        claim(folder / 'PUBLIC_INPUT.json', evidence)
        started = clock()
        if attempt > 1 and expired():
            claim(root / 'NO_NOTE.json', dict(utc=utc(), reason='late', replies=attempt-1))
            return None
        missed = False
        def at_wire():
            nonlocal missed
            missed = expired()
            return missed

        token = wire_check.set(at_wire if attempt > 1 else None)
        try:
            text, receipt, request_id = ask(runtime, group, evidence)
        except Exception as exc:
            if not missed or getattr(exc, 'outcome', None) != 'not_sent':
                raise
            claim(root / 'NO_NOTE.json', dict(utc=utc(), reason='late', replies=attempt-1))
            return None
        finally:
            wire_check.reset(token)
        claim(folder / 'RESULT.json', dict(
            utc=utc(), seconds=round(clock() - started, 3), request_id=request_id, raw_public_text=text,
            receipt_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True, default=str).encode()).hexdigest()))
        reason = live.problem(text, own)
        if reason is None:
            note = json.loads(text)['note']
            validate_note(note, p.NOTE_CAP)
            if not note.strip():
                reason = 'empty note'
        if reason is not None:
            feedback = EMPTY_REASON if reason == 'empty note' else reason
            rejected = (f'Your previous reply was rejected: {feedback}. Return ONLY JSON {{"note":"..."}} with at most '
                        f'{p.NOTE_CAP} characters.')
            claim(folder / 'NOTE_REJECTED.json', dict(utc=utc(), reason=reason, request_id=request_id,
                                                      retry=attempt < p.WRITER_ATTEMPTS))
            if reason == 'empty note' and attempt == p.WRITER_ATTEMPTS:
                claim(root / 'NO_NOTE.json', dict(utc=utc(), reason='empty', request_id=request_id, replies=attempt))
                return None
            continue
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

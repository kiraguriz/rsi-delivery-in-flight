"""A Haiku reply the provider cuts off at the output cap is a known result, resampled at most twice.

claude_platform_v1's assemble requires every opened block to be closed by message_stop. When the
provider stops a message at max_tokens in the middle of a tool call, it still sends the final usage
and message_stop but leaves that block open, and the shared client books the call unknown. Inside
this run's process only, the assembler is wrapped: exactly that case returns the message (usage,
stop reason, no content) so the client books it known from the usage. A cut-off reply executes
nothing and never enters the native history: Client.generate sends the identical request again, at
most CAP_RESAMPLES times (the opus-git-stagger1 rule). If every attempt is cut off it raises
CapTruncation, which ends only that position. Every other assembly failure is unchanged; the shared
files are not edited.

A reply ended at the cap with its last block closed (text or thinking; codex-cross-source2 saw one in the technical gate)
assembles normally but holds no tool call the framework can decode, which would stop the whole run. It counts as cut off too.
"""
import copy
from pathlib import Path

import claude_platform_v2.client as shared
from claude_platform_v1.client import ClaudeError
from rsiagent_return_v3.records import event
from rsiagent_return_v3.transport import _scope
from . import protocol as p

INCOMPLETE = 'Incomplete message lifecycle'


class CapTruncation(ClaudeError):
    def __init__(self, request_id, attempts=()):
        super().__init__('known_cap_truncation', request_id, 200)
        self.attempts = list(attempts) or [request_id]


def provider_cap_end(events):
    message, blocks, opened, final, stopped = None, {}, [], False, False
    for event in events:
        kind = event.get('type')
        if kind == 'message_start':
            message = copy.deepcopy(event['message'])
        elif kind == 'content_block_start':
            blocks[event['index']] = event['content_block'].get('type')
            opened.append(event['index'])
        elif kind == 'content_block_stop' and event['index'] in opened:
            opened.remove(event['index'])
        elif kind == 'message_delta' and message is not None:
            message.update(event['delta'])
            if 'usage' in event:
                message.setdefault('usage', {}).update(event['usage'])
                final = True
        elif kind == 'message_stop':
            stopped = True
    if not (message is not None and stopped and final and message.get('stop_reason') == 'max_tokens'
            and len(opened) == 1 and opened[0] == max(blocks)):
        raise ValueError(INCOMPLETE)
    message['content'] = []
    message['cap_truncated_block'] = blocks[opened[0]]
    return message


def cap_aware(assemble):
    def wrapped(events):
        seen = []

        def tee():
            for event in events:
                seen.append(event)
                yield event
        try:
            return assemble(tee())
        except ValueError as exc:
            if str(exc) != INCOMPLETE:
                raise
            return provider_cap_end(seen)
    wrapped.cap_aware = True
    return wrapped


def install():
    if not getattr(shared.assemble, 'cap_aware', False):
        shared.assemble = cap_aware(shared.assemble)


def cause(exc):
    """The CapTruncation behind an exception, through any wrapping, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, CapTruncation):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


class Client(shared.ClaudeClient):
    record = None  # CAP_TRUNCATIONS.jsonl, set by transport.create_clients

    def generate(self, **kwargs):
        cut = []
        for attempt in range(1+p.CAP_RESAMPLES):
            result = super().generate(**kwargs)
            block = result.message.get('cap_truncated_block')
            if block is None and result.message.get('stop_reason') == 'max_tokens':
                block = 'closed'
            if block is None:
                if cut:
                    self._note('cap_truncation_resampled', cut=cut, kept=result.request_id)
                return result
            cut.append(result.request_id)
            self._note('cap_truncation', request_id=result.request_id, attempt=attempt+1, block=block,
                       usage=result.receipt.get('usage'), cost=result.receipt.get('cost'))
        self._note('cap_truncation_exhausted', cut=cut)
        raise CapTruncation(cut[-1], cut)

    def _note(self, kind, **fields):
        if self.record is not None:
            phase, position, _ = _scope.get()
            event(Path(self.record), kind, phase=phase, position=position, **fields)

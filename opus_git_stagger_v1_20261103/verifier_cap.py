"""A Haiku reply the provider cuts off at the output cap is a known result, resampled at most twice.

The shared Claude client requires every opened content block to close before message_stop. When
the provider ends a reply at max_tokens inside a tool call, it still sends the final usage and
message_stop but leaves that block open; the shared client then books the request unknown and the
run stops. That stopped codex-git-skill2 on 2026-11-03 (input 32,782, output 128,000, no content).

In this run's process only, the assembler accepts exactly that case and returns the message with no
content, so the request is booked known from its usage. A cut-off reply executes nothing and never
enters the native history: the identical request is sent again, at most CAP_RESAMPLES times, so the
conversation the model sees stays append-only. If every attempt is cut off, CapTruncation ends that
one position, unscored; the campaign keeps the others running. Every other assembly failure stays
unknown and stops the run. The shared files are not edited.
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
    """The provider ended the reply at max_tokens with final usage; only the last block is open."""
    message, kinds, opened, final, stopped = None, {}, [], False, False
    for item in events:
        kind = item.get('type')
        if kind == 'message_start':
            message = copy.deepcopy(item['message'])
        elif kind == 'content_block_start':
            kinds[item['index']] = item['content_block'].get('type')
            opened.append(item['index'])
        elif kind == 'content_block_stop' and item['index'] in opened:
            opened.remove(item['index'])
        elif kind == 'message_delta' and message is not None:
            message.update(item['delta'])
            if 'usage' in item:
                message.setdefault('usage', {}).update(item['usage'])
                final = True
        elif kind == 'message_stop':
            stopped = True
    if not (message is not None and stopped and final and message.get('stop_reason') == 'max_tokens'
            and len(opened) == 1 and opened[0] == max(kinds)):
        raise ValueError(INCOMPLETE)
    message['content'] = []
    message['cap_truncated_block'] = kinds[opened[0]]
    return message


def cap_aware(assemble):
    def wrapped(events):
        seen = []

        def tee():
            for item in events:
                seen.append(item)
                yield item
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
    """The run's Haiku client after adoption; only generate differs."""
    record = None

    def generate(self, **kwargs):
        cut = []
        for attempt in range(1+p.CAP_RESAMPLES):
            result = super().generate(**kwargs)
            block = result.message.get('cap_truncated_block')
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
            event(self.record, kind, phase=phase, position=position, **fields)


def adopt(haiku, record):
    if type(haiku) is not shared.ClaudeClient:
        raise TypeError('Only the shared v2 Haiku client is adopted')
    install()
    haiku.__class__ = Client
    haiku.record = Path(record)
    return haiku


def create_clients(output, **kwargs):
    from opus_transfer_hybrid_20261102.transport import create_clients as base
    luna, haiku, combined = base(output, **kwargs)
    adopt(haiku, Path(output)/'CAP_TRUNCATIONS.jsonl')
    return luna, haiku, combined

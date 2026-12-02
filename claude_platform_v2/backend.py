"""Summarize only a closed prefix, preserving the last native reply word for word."""
import copy

from claude_platform_v1.backend import digest
from claude_platform_v1.client import native_tools
from model_providers_v2.native_tools import definitions
from rsiagent_return_v3.records import claim, event
from rsiagent_return_v3.transport import InfrastructureFailure, _scope
from .client import ClaudeClient


class CompactNotProduced(InfrastructureFailure):
    pass


class CompactMixin:
    def __init__(self, output, *, client=None, **kwargs):
        if client is None:
            client = ClaudeClient(line=self.line, **{k: kwargs[k] for k in
                ('run_id', 'budget_usd', 'max_requests', 'max_tokens', 'max_seconds')})
        super().__init__(output, client=client, **kwargs)

    def compact(self, model, system, *, history):
        self.guard()
        role, kind = self.role_kind(model, system)
        wire_system, _ = self.wire_text(system, '', kind)
        tools = native_tools(definitions(kind)) if kind else None
        with self._turn(role, system):
            with self.lock:
                state = self._state(role, system, copy.deepcopy(history))
            original = copy.deepcopy(state)
            messages = state['messages']
            # The kept reply starts immediately after exactly the request prefix
            # that produced it. Its role differs from the prefix's last user turn,
            # so Claude can validate its preserved thinking after the signed swap.
            cut = len(messages) - 1 if messages and messages[-1]['role'] == 'assistant' else len(messages)
            prefix, tail = copy.deepcopy(messages[:cut]), copy.deepcopy(messages[cut:])
            if not prefix or not tail:
                raise InfrastructureFailure('No safe closed prefix and retained reply available to compact')
            state['pending'] = True
            self._save(state)
            with self.lock:
                self.chains[state['key']] = copy.deepcopy(state)
            try:
                result = self.client.compact(messages=prefix, system=wire_system, tools=tools)
                root = self.output/'requests'/result.request_id
                claim(root/'OUTCOME.json', dict(result.receipt, operation_kind='on_demand_compaction',
                    prefix_sha256=digest(prefix), retained_tail_sha256=digest(tail),
                    role=role, phase=_scope.get()[0], position=_scope.get()[1]))
                blocks = result.message.get('content')
                valid = (result.message.get('stop_reason') == 'compaction' and isinstance(blocks, list)
                         and len(blocks) == 1 and blocks[0].get('type') == 'compaction'
                         and isinstance(blocks[0].get('content'), str) and bool(blocks[0]['content'].strip())
                         and isinstance(blocks[0].get('signature'), str) and bool(blocks[0]['signature']))
                if not valid:
                    # A fully returned but unsuccessful summary is still billed.
                    # Keep original history intact; never install null/partial data.
                    self._save(original)
                    with self.lock:
                        self.chains[original['key']] = original
                    raise CompactNotProduced('Known compaction response did not contain a complete signed block')
                if not result.receipt.get('cost'):
                    raise InfrastructureFailure('Compaction usage incomplete; risk held and history not replaced')
                block_message = result.assistant_message()
                state.update(pending=False, messages=[block_message]+tail,
                             compact_count=state.get('compact_count', 0)+1,
                             compact_request_id=result.request_id)
                self._save(state)
                with self.lock:
                    self.chains[state['key']] = state
                proof = dict(request_id=result.request_id, prefix_messages=len(prefix),
                    retained_tail_messages=len(tail), prefix_sha256=digest(prefix),
                    retained_tail_sha256=digest(tail), block_sha256=digest(block_message),
                    summary_chars=len(blocks[0]['content']), signature_present=True,
                    public_history_unchanged=state['history']==history,
                    retained_thinking=any(b.get('type')=='thinking' and b.get('signature')
                        for m in tail if isinstance(m['content'],list) for b in m['content']),
                    cost=result.receipt['cost'])
                event(self.output/'COMPACTIONS.jsonl', 'signed_prefix_replaced', **proof)
                return proof
            except CompactNotProduced:
                raise
            except BaseException:
                state.update(pending=False, failed=True, messages=original['messages'])
                self._save(state)
                with self.lock:
                    self.chains[state['key']] = state
                self.fatal.set()
                raise

"""Luna may end a reply without calling a tool, as the official Codex harness lets it (tool_choice "auto").

Until now every Luna request that offered tools carried tool_choice "required". At xhigh the original's memory step
was cut by the provider at 101 output items, all reasoning and no tool call: the model had finished and wanted to
end the step with a summary, and the rule left it no way to (luna_auto_tool_choice_probe_v1_20261113: 9 of 9 such
requests ended normally under "auto"; 16 of 16 ordinary turns still called a tool).

Two parts, for every group and every Luna role alike:
  Auto        the client's body carries tool_choice "auto" wherever it offers tools; nothing else changes.
  chat        the CPA backend (rsi_share_v33.backend.Backend) hands a completed reply that called no tool to the
              framework as a turn without an action, instead of failing the position. The framework's own loop
              (core.loop) counts that turn and sends its own nudge for one action; three such turns in a row are
              its own "stalled", which the original's free phases continue after. The reply's visible text is
              what the framework sees, unless that text holds an action the framework would parse (an action is a
              tool call here) or is empty: then a fixed marker stands in, and nothing is executed.
A reply that calls a tool goes through exactly as before. A refusal, an unknown item kind or a malformed message
stays a known bad reply, as before. Each reply without a tool call is one line of the log given to adopt_backend.
"""
import copy
from pathlib import Path

import rsi_share_v33.backend as cpa
from model_providers_v2.native_tools import ToolProtocolError

MARKER = '(reply without a tool call)'
ALLOWED = ('message', 'reasoning', 'compaction')
ORIGINAL_CHAT = cpa.Backend.chat
STATE = dict(log=None)


class Auto:
    auto_tool_choice = True

    def body(self, system, items, tools=None, *, cache_key=None):
        out = super().body(system, items, tools, cache_key=cache_key)
        if out.get('tools'):
            out['tool_choice'] = 'auto'
        return out


def adopt_client(client):
    """Mix Auto into this client once (every request it builds from now on)."""
    if not getattr(client, 'auto_tool_choice', False):
        client.__class__ = type('Auto' + type(client).__name__, (Auto, type(client)), {})
    return client


def words(output):
    """The visible text of a completed reply that called no tool; anything the strict decoder refuses stays refused."""
    if any(not isinstance(o, dict) or o.get('type') not in ALLOWED for o in output):
        raise ToolProtocolError('unexpected response output item type')
    parts = []
    for item in output:
        if item.get('type') != 'message':
            continue
        content = item.get('content', [])
        if not isinstance(content, list):
            raise ToolProtocolError('invalid response message content')
        for part in content:
            if isinstance(part, dict) and part.get('type') == 'refusal':
                raise ToolProtocolError('response contains a refusal')
            if isinstance(part, dict) and part.get('type') == 'output_text' and isinstance(part.get('text'), str):
                parts.append(part['text'])
    return ''.join(parts)


def for_framework(text):
    """What the framework's history records for a reply without a tool call (never an action it would run)."""
    from core.actor import parse_turn
    if not text.strip() or parse_turn(text) is not None:
        return MARKER
    return text


def chat(self, model, system, user, max_tokens=None, temperature=None, reasoning_effort=None,
         history=None, image=None, top_p=None, _durable_user=None, json_object=False, **kwargs):
    """rsi_share_v33.backend.Backend.chat, line for line, except a completed reply that called no tool."""
    self.guard()
    if image or json_object or not isinstance(system, str) or not isinstance(user, str):
        raise cpa.InfrastructureFailure('CPA bridge requires text observations and native function actions')
    public = copy.deepcopy(history or [])
    if any(m.get('role') not in ('user', 'assistant') or not isinstance(m.get('content'), str)
           or m.get('_rsiagent_images') for m in public):
        raise cpa.InfrastructureFailure('Unsupported public framework history')
    role, kind = self.role_kind(model, system)
    wire_system, wire_user = self.wire_text(system, user, kind)
    durable = self.durable_user(user, _durable_user)
    tools = cpa.definitions(kind) if kind else None
    with self._turn(role, system):
        with self.lock:
            state = self._state(role, system, public)
        if state['task'] is None:
            state['task'] = durable
        messages = copy.deepcopy(state['messages'])
        pending = state['call']
        if pending:
            messages.append(dict(type='function_call_output', call_id=pending['id'],
                                 output=pending['ack'] if pending['terminal'] else wire_user))
            if pending['terminal']:
                messages.append(cpa.responses.message('user', wire_user))
        else:
            messages.append(cpa.responses.message('user', wire_user))
        cpa.validate_history(messages, allow_pending=False)
        state['pending'] = True
        self._save(state)
        with self.lock:
            self.chains[state['key']] = copy.deepcopy(state)
        try:
            messages = self._summarize(state, wire_system, messages, tools)
            state.update(messages=messages, call=None)
            self._save(state)
            result = self.client.generate(system=wire_system, items=messages, tools=tools,
                                          cache_key=cpa.session_key(state['key']))
            self._record(result, framework_role=role, native_tool_kind=kind,
                         phase=cpa._scope.get()[0], position=cpa._scope.get()[1],
                         framework_history_sha256=cpa.digest(public), compact_count=state['compact_count'])
            self.last_request_id.set(result.request_id)
            self.last_wire_user.set(wire_user)
            output = [x for x in result.output if cpa.responses.carriable(x)]
            function = None
            if kind and not any(x.get('type') == 'function_call' for x in output):
                text = words(output)
                returned, call = for_framework(text), None
                if STATE['log'] is not None:
                    cpa.event(Path(STATE['log']), 'luna_reply_without_tool_call', request_id=result.request_id,
                              role=role, tool_kind=kind, phase=cpa._scope.get()[0], position=cpa._scope.get()[1],
                              text_chars=len(text), framework_sees='marker' if returned == MARKER else 'text')
            elif kind:
                decoded = cpa.decode(output, kind)
                if (decoded.name == 'program' and kind in ('actor', 'actor_ask')
                        and not decoded.arguments['code'].strip()):
                    cpa.event(self.output/'EVENTS.jsonl', 'known_empty_program_forwarded_to_framework',
                              request_id=result.request_id, role=role, no_execution=True, no_http_replay=True)
                returned, function = decoded.action_json, decoded.name
                call = dict(id=decoded.call_id, terminal=decoded.terminal,
                            ack=cpa.terminal_ack(decoded)['output'] if decoded.terminal else None)
            else:
                if any(x.get('type') == 'function_call' for x in output) or not result.text.strip():
                    raise cpa.InfrastructureFailure('Expected a complete text response')
                returned, call = result.text, None
            cpa.validate_history(messages+output, allow_pending=bool(call))
            state.update(pending=False, messages=messages+output, call=call,
                         history=public+[dict(role='user', content=durable),
                                         dict(role='assistant', content=returned)])
            self._save(state)
            with self.lock:
                self.chains[state['key']] = state
            cpa.event(self.output/'EVENTS.jsonl', 'framework_action', request_id=result.request_id,
                      role=role, tool_kind=kind, function=function)
            return returned
        except BaseException:
            state.update(pending=False, failed=True)
            self._save(state)
            with self.lock:
                self.chains[state['key']] = state
            self.fatal.set()
            raise


def adopt_backend(log):
    """Every CPA backend in this process hands a reply without a tool call to the framework; one log line each."""
    STATE['log'] = log
    cpa.Backend.chat = chat

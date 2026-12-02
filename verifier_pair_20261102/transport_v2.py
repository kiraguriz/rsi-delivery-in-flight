"""Known complete text turns return to the original action-discipline loop.

The frozen v1 failed a complete, accounted end_turn on candidate-15-haiku.
That cell is NOT replayed. This successor retains auto/adaptive/high and all
prompts, tools and budgets. Text is never promoted into a tool, action or verdict.
"""
import copy
import json

from claude_platform_v1.backend import digest
from claude_platform_v1.client import native_tools
from model_providers_v2.native_tools import definitions,decode,terminal_ack
from rsiagent_return_v3.records import claim,event
from rsiagent_return_v3.transport import InfrastructureFailure,_scope
from .transport import HaikuVerifierBackend as Original


class HaikuVerifierBackend(Original):
    def chat(self,model,system,user,max_tokens=None,temperature=None,reasoning_effort=None,
             history=None,image=None,top_p=None,_durable_user=None,json_object=False,**kwargs):
        self.guard()
        if image or json_object or not isinstance(system,str) or not isinstance(user,str):
            raise InfrastructureFailure('Plain framework text and native actions required')
        public=copy.deepcopy(history or [])
        if any(m.get('role') not in ('user','assistant') or not isinstance(m.get('content'),str)
               or m.get('_rsiagent_images') for m in public):
            raise InfrastructureFailure('Unsupported framework history')
        role,kind=self.role_kind(model,system)
        wire_system,wire_user=self.wire_text(system,user,kind)
        durable=self.durable_user(user,_durable_user)
        with self._turn(role,system):
            with self.lock:
                state=self._state(role,system,public)
            messages=copy.deepcopy(state['messages'])
            pending=state['call']
            if pending:
                if pending['terminal']:
                    messages.append(dict(role='user',content=[dict(type='tool_result',
                        tool_use_id=pending['id'],content=pending['ack'])]))
                    messages.append(dict(role='user',content=wire_user))
                else:
                    messages.append(dict(role='user',content=[dict(type='tool_result',
                        tool_use_id=pending['id'],content=wire_user)]))
            else:
                messages.append(dict(role='user',content=wire_user))
            state['pending']=True
            self._save(state)
            with self.lock:
                self.chains[state['key']]=copy.deepcopy(state)
            try:
                result=self.client.generate(system=wire_system,messages=messages,
                    tools=native_tools(definitions(kind)),max_output_tokens=self.output_cap)
                self.last_request_id.set(result.request_id)
                self.last_wire_user.set(wire_user)
                root=self.output/'requests'/result.request_id
                claim(root/'OUTCOME.json',dict(result.receipt,framework_role=role,native_tool_kind=kind,
                    phase=_scope.get()[0],position=_scope.get()[1],
                    framework_history_sha256=digest(public),native_request_sha256=digest([wire_system,messages])))
                if not result.receipt.get('cost'):
                    raise InfrastructureFailure('Known native response without complete accounting; not executed')
                function=None
                if result.message['stop_reason']=='end_turn' and not (
                        result.message.get('stop_details') or {}).get('type')=='refusal':
                    if any(b.get('type')=='tool_use' for b in result.message['content']):
                        raise InfrastructureFailure('Inconsistent end_turn contains tool use')
                    # Unknown top-level key is intentionally NOT a framework
                    # action. Even JSON-looking text cannot become executable.
                    returned=json.dumps({'native_text_without_action':result.text},ensure_ascii=False)
                    call=None
                    claim(root/'PUBLIC_TEXT_TURN.json',dict(text=result.text,
                        accepted_as_action=False,accepted_as_verdict=False,
                        next_step='original framework action-discipline correction',
                        private_reasoning_included=False))
                else:
                    decoded=decode(result.function_output(),kind)
                    returned=decoded.action_json
                    call=dict(id=decoded.call_id,terminal=decoded.terminal,
                              ack=terminal_ack(decoded)['output'] if decoded.terminal else None)
                    function=decoded.name
                state.update(pending=False,messages=messages+[result.assistant_message()],call=call,
                    history=public+[dict(role='user',content=durable),dict(role='assistant',content=returned)])
                self._save(state)
                with self.lock:
                    self.chains[state['key']]=state
                event(self.output/'EVENTS.jsonl','framework_action',request_id=result.request_id,
                      role=role,tool_kind=kind,function=function,text_requires_correction=function is None)
                return returned
            except BaseException:
                state.update(pending=False,failed=True)
                self._save(state)
                with self.lock:
                    self.chains[state['key']]=state
                self.fatal.set()
                raise

"""Framework history owns content; receipts restore full encrypted output items.

Peer notices are not appended to plaintext framework history. Server compaction
may encode information the Actor received; that is an accepted sharing effect.
"""
import copy
import hashlib
import json
import threading
from pathlib import Path
from rsiagent_return_v3.records import save, event
from model_providers_v2.native_tools import validate_history, pair_result, decode, terminal_ack
from model_providers_v2.responses import message as api_message
from .native import observation


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


class Chains:
    def __init__(self, output, item_types=('compaction',)):
        self.output=Path(output);self.item_types=tuple(item_types);self.lock=threading.RLock()

    def prepare(self, *, identity, system, history, user, durable_user, tool_kind=None):
        history=copy.deepcopy(history or [])
        if any(not isinstance(m,dict) or not isinstance(m.get('content'),str)
               or m.get('role') not in ('user','assistant') or len(m)!=2 for m in history):
            raise ValueError('Only plain framework text history is supported')
        first=next((m['content'] for m in history if m['role']=='user'),durable_user)
        first_wire=observation(first,tool_kind)
        key=digest([*identity,system,first]);path=self.output/'chains'/key/'STATE.json'
        with self.lock:
            state=json.loads(path.read_text()) if path.exists() else dict(history=[],turns=[],generation=0)
            expected=state['history']
            if history[:len(expected)]!=expected:
                event(self.output/'CHAIN_EVENTS.jsonl','history_reset',chain=key,reason='framework_prefix_diverged')
                state=dict(history=[],turns=[],generation=state['generation']+1)
            turns=state['turns'];replacements={}
            latest_compaction=None
            previous_usage=None;previous_injected=0
            for turn in turns:
                receipt=self.output/'requests'/turn['request_id']/'CHAIN_OUTPUT.json'
                saved=json.loads(receipt.read_text())
                if digest(saved)!=turn['output_sha256']:raise ValueError('Changed encrypted chain receipt')
                replacements[turn['assistant_index']]=saved['output']+state.get('terminal_acks',{}).get(turn['request_id'],[])
                previous_usage=saved.get('usage');previous_injected=saved.get('injected_estimate',0)
                prefix=saved.get('endpoint_prefix_length',0)
                if saved.get('endpoint_window'):
                    if 'endpoint_prefix_length' not in saved:
                        # Older unfrozen receipts appended the durable user
                        # after the endpoint window, before response outputs.
                        prefix=max((i+1 for i,item in enumerate(saved['output'])
                            if item.get('role')=='user' or item.get('type')=='function_call_output'),default=len(saved['output']))
                    if type(prefix) is not int or not 0<=prefix<=len(saved['output']):
                        raise ValueError('Invalid endpoint prefix length')
                    latest_compaction=(turn['assistant_index'],0,replacements[turn['assistant_index']])
                for index,item in enumerate(saved['output']):
                    # A later server compaction supersedes the endpoint prefix;
                    # the endpoint window itself must otherwise remain intact.
                    if index>=prefix and item.get('type') in self.item_types:
                        latest_compaction=(turn['assistant_index'],index,replacements[turn['assistant_index']])
            items=[];start=0
            if latest_compaction:
                boundary,index,output=latest_compaction
                items=[api_message('user',first_wire)]+copy.deepcopy(output[index:])
                start=boundary+1
            for index,message in enumerate(history):
                if index<start:continue
                if index in replacements:
                    items.extend(copy.deepcopy(replacements[index]))
                else:
                    pending=validate_history(items)
                    if message['role']=='user' and pending:
                        items.append(pair_result(items,pending[0],observation(message['content'],tool_kind)))
                    else:items.append(api_message(message['role'],observation(message['content'],tool_kind) if message['role']=='user' else message['content']))
            # Pair the real current framework observation, retaining its native call
            # outside a safety compact. Older complete call/output pairs stay in
            # the compactable prefix. No simulated execution result is invented.
            pending=validate_history(items)
            current=[dict(type='message',role='user',content=user)]
            compact_tail=[]
            if pending:
                current=[pair_result(items,pending[0],user)]
                # The full final assistant output (including encrypted reasoning)
                # must accompany the pending call after endpoint compaction.
                last_index=max(i for i,item in enumerate(items) if item.get('type')=='function_call')
                if turns:
                    final_saved=json.loads((self.output/'requests'/turns[-1]['request_id']/'CHAIN_OUTPUT.json').read_text())
                    length=len(final_saved['output'])-final_saved.get('endpoint_prefix_length',0)
                    start_tail=max(0,len(items)-length)
                else:start_tail=last_index
                compact_tail=items[start_tail:]
            validate_history(items+current,allow_pending=False)
            # Detect a newly observed compaction relative to the previous request.
            latest=digest(latest_compaction) if latest_compaction else None
            reminder=bool(latest and latest!=state.get('last_compaction'))
            return dict(path=path,key=key,state=state,history=history,input=items,
                identity=list(identity),current_items=current,compact_tail=compact_tail,tool_kind=tool_kind,first_user=first,first_wire_user=first_wire,compaction_reminder=reminder,last_compaction=latest,
                previous_usage=previous_usage,previous_injected=previous_injected,durable_user=durable_user,current_user=user)

    def commit(self, prepared, *, request_id, text, output, usage, injected_estimate=0):
        window=prepared.get('endpoint_window') or []
        saved=dict(output=copy.deepcopy(output),usage=copy.deepcopy(usage),injected_estimate=injected_estimate,
            endpoint_window=bool(window),endpoint_prefix_length=prepared.get('endpoint_prefix_length',len(window)+1 if window else 0))
        root=self.output/'requests'/request_id
        save(root/'CHAIN_OUTPUT.json',saved)
        state=prepared['state'];history=prepared['history']
        state['turns'].append(dict(request_id=request_id,assistant_index=len(history)+1,
            output_sha256=digest(saved)))
        state['history']=history+[dict(role='user',content=prepared['durable_user']),
            dict(role='assistant',content=text or '(empty reply)')]
        state['last_compaction']=prepared['last_compaction']
        state['identity']=prepared.get('identity')
        state['tool_kind']=prepared.get('tool_kind')
        with self.lock:save(prepared['path'],state)

    def finalize_position(self, position):
        """After the real framework returns, close terminal declarations neutrally.

        Output receipts remain immutable. The mutable chain index stores the
        acknowledgement, and reconstruction includes it exactly once. A nonterminal
        program awaiting real execution output is never acknowledged this way.
        """
        with self.lock:
            for path in (self.output/'chains').glob('*/STATE.json'):
                state=json.loads(path.read_text())
                if not state.get('identity') or state['identity'][1]!=position:continue
                if not state.get('tool_kind') or not state.get('turns'):continue
                turn=state['turns'][-1];request_id=turn['request_id']
                if request_id in state.get('terminal_acks',{}):continue
                saved=json.loads((self.output/'requests'/request_id/'CHAIN_OUTPUT.json').read_text())
                if digest(saved)!=turn['output_sha256']:raise ValueError('Changed encrypted chain receipt')
                final=saved['output'][saved.get('endpoint_prefix_length',0):]
                decoded=decode(final,state['tool_kind'])
                if decoded.terminal:
                    state.setdefault('terminal_acks',{})[request_id]=[terminal_ack(decoded)]
                    save(path,state)
                    event(self.output/'CHAIN_EVENTS.jsonl','terminal_ack',chain=path.parent.name,
                        request_id=request_id,call_id=decoded.call_id,task_acceptance_claim=False)

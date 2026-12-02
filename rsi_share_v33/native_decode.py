"""One known empty Actor action uses the unchanged framework dry-turn path."""
import copy
import json
from model_providers_v2.native_tools import decode as strict_decode,Decoded,ToolProtocolError


def decode(output,kind):
    try:return strict_decode(output,kind)
    except ToolProtocolError as exc:
        # Strict decoding has already validated the entire single-call envelope,
        # unique JSON fields, kind, language, status, call ID and refusal policy.
        # Preserve the known bad reply verbatim for parse_turn's normal dry-turn
        # counter/nudge; do not execute, resend or manufacture a successful tool.
        if str(exc)!='empty program is not an action' or kind not in ('actor','actor_ask'):
            raise
        call=next(x for x in output if x.get('type')=='function_call')
        args=json.loads(call['arguments'])
        return Decoded(json.dumps({'program':args},ensure_ascii=False),call['call_id'],
                       'program',copy.deepcopy(args),False,copy.deepcopy(output))

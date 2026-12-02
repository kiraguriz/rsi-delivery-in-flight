"""Offline, transport-independent Responses function dialect for the pinned RSI harness.

The harness chooses a kind explicitly; no role classification or task inspection occurs
here. This module never executes programs, judges a candidate, or decodes reasoning.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import re

KINDS = ('actor', 'actor_ask', 'verifier', 'verifier_items', 'agentic_verifier')


class ToolProtocolError(ValueError):
    """A known response cannot be used as one unambiguous framework action."""


def _object(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties),
            'additionalProperties': False}


def _string(**extra):
    return dict(type='string', **extra)


def _array(items, **extra):
    return dict(type='array', items=items, **extra)


def _kind(kind):
    if kind not in KINDS:
        raise ToolProtocolError('unsupported tool kind')
    return kind


def definitions(kind):
    """Fresh strict schemas. ``actor_ask`` is only for an active user-input channel.

    ``verifier`` is the legacy probes/verdict inspector; ``agentic_verifier`` uses
    Python/Bash and the existing verifier-report program transport. No kind offers
    look: these text-only harness routes do not have a usable visual executor.
    """
    _kind(kind)
    specs = []
    if kind.startswith('actor') or kind == 'agentic_verifier':
        langs = ['python', 'bash']
        if kind == 'agentic_verifier':
            langs.append('verifier-report')
        specs.append(('program', 'Submit one complete program. The environment returns its actual output. '
                      'For verifier-report publish the full report; the existing harness validates its terminal token.',
                      _object({'lang': _string(enum=langs), 'code': _string()})))
    if kind.startswith('actor'):
        specs.append(('done', 'Declare the candidate ready for the existing checks and independent verification. '
                      'This declaration does not itself establish success.',
                      _object({'checks': _array(_object({'desc': _string(), 'probe': _string()}))})))
    if kind == 'actor_ask':
        specs.append(('ask', 'Ask one specific question only for information unavailable from the environment.',
                      _object({'question': _string()})))
    if kind in ('verifier', 'verifier_items'):
        specs.append(('probes', 'Submit read-only shell commands; up to four are executed by the existing inspector.',
                      _object({'probes': _array(_string(), maxItems=4)})))
        verdict = {'verdict': _string(enum=['pass', 'wrong', 'unverified']),
                   'findings': _string(), 'doubts': _string()}
        if kind == 'verifier_items':
            verdict['items'] = _array(_object({'req': _string(),
                'status': _string(enum=['met', 'violated', 'could-not-confirm']), 'evidence': _string()}))
        specs.append(('verdict', 'Submit the independent inspector conclusion. Existing evidence, doubt and '
                      'content guards remain authoritative; do not assert pass without evidence.', _object(verdict)))
    return [{'type': 'function', 'name': name, 'description': desc, 'parameters': schema,
             'strict': True} for name, desc, schema in specs]


def request_options(kind):
    return {'tools': definitions(kind), 'tool_choice': 'required', 'parallel_tool_calls': False}


def _validate(value, schema):
    typ = schema['type']
    if typ == 'object':
        if not isinstance(value, dict) or set(value) != set(schema['properties']):
            raise ToolProtocolError('function argument fields do not match the schema')
        for key, spec in schema['properties'].items():
            _validate(value[key], spec)
    elif typ == 'array':
        if not isinstance(value, list) or len(value) > schema.get('maxItems', len(value)):
            raise ToolProtocolError('function argument array does not match the schema')
        for item in value:
            _validate(item, schema['items'])
    elif typ == 'string':
        if not isinstance(value, str) or ('enum' in schema and value not in schema['enum']):
            raise ToolProtocolError('function argument string does not match the schema')
    else:
        raise ToolProtocolError('unsupported schema type')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ToolProtocolError('duplicate JSON argument key')
        result[key] = value
    return result


@dataclasses.dataclass(frozen=True)
class Decoded:
    action_json: str
    call_id: str
    name: str
    arguments: dict
    terminal: bool
    # Keep opaque/private response material out of accidental repr/error logs.
    output_items: list = dataclasses.field(repr=False)


def decode(output, kind):
    """Translate exactly one real function_call to the framework's original JSON.

    Pass the terminal Response's complete ``output`` list, never text extracted from
    a message or streamed argument fragments. Parse failures are known bad replies,
    not unknown API requests. Error strings intentionally omit model content.
    """
    specs = {spec['name']: spec['parameters'] for spec in definitions(kind)}
    if not isinstance(output, list) or any(not isinstance(item, dict) for item in output):
        raise ToolProtocolError('response output must be an item list')
    if any(item.get('type') not in ('function_call', 'message', 'reasoning', 'compaction') for item in output):
        raise ToolProtocolError('unexpected response output item type')
    calls = [item for item in output if item.get('type') == 'function_call']
    if len(calls) != 1:
        raise ToolProtocolError('expected exactly one native function call')
    if any(item.get('type') == 'message' and not isinstance(item.get('content', []), list) for item in output):
        raise ToolProtocolError('invalid response message content')
    if any(part.get('type') == 'refusal' for item in output if item.get('type') == 'message'
           for part in item.get('content', []) if isinstance(part, dict)):
        raise ToolProtocolError('response contains a refusal')
    call = calls[0]
    name, call_id = call.get('name'), call.get('call_id')
    if not isinstance(name, str) or name not in specs or not isinstance(call_id, str) or not call_id.strip():
        raise ToolProtocolError('unknown function or missing call_id')
    if call.get('status') not in (None, 'completed'):
        raise ToolProtocolError('function call is not completed')
    if not isinstance(call.get('arguments'), str):
        raise ToolProtocolError('function arguments must be a JSON string')
    try:
        args = json.loads(call['arguments'], object_pairs_hook=_unique_object,
                          parse_constant=lambda _: (_ for _ in ()).throw(ToolProtocolError('nonfinite JSON argument')))
    except (ValueError, TypeError, RecursionError) as exc:
        raise ToolProtocolError('invalid JSON function arguments') from exc
    _validate(args, specs[name])
    if name == 'program' and not args['code'].strip():
        raise ToolProtocolError('empty program is not an action')
    if name == 'ask' and not args['question'].strip():
        raise ToolProtocolError('empty question is not an action')
    action = args if name in ('probes', 'verdict') else {name: args}
    terminal = name in ('done', 'verdict') or (name == 'program' and args['lang'] == 'verifier-report')
    return Decoded(json.dumps(action, ensure_ascii=False), call_id, name, copy.deepcopy(args),
                   terminal, copy.deepcopy(output))


def validate_history(items, *, allow_pending=True):
    """Validate visible call/result pairing; return the pending call IDs in order.

    Opaque compaction/reasoning items are never unpacked or rewritten. This checks
    only visible items, and cannot infer calls hidden inside an encrypted window.
    The caller must retain the complete canonical window supplied by Responses.
    """
    pending, seen, answered = [], set(), set()
    for item in items:
        if not isinstance(item, dict):
            raise ToolProtocolError('history item is not an object')
        typ = item.get('type')
        if typ == 'function_call':
            call_id = item.get('call_id')
            if not isinstance(call_id, str) or not call_id.strip() or call_id in seen:
                raise ToolProtocolError('missing or duplicate history call_id')
            if pending:
                raise ToolProtocolError('a prior function call has no result')
            pending.append(call_id)
            seen.add(call_id)
        elif typ == 'function_call_output':
            call_id = item.get('call_id')
            if not isinstance(call_id, str) or call_id in answered or call_id not in pending:
                raise ToolProtocolError('duplicate or orphan function result')
            pending.remove(call_id)
            answered.add(call_id)
    if pending and not allow_pending:
        raise ToolProtocolError('history contains an unclosed function call')
    return tuple(pending)


def pair_result(items, call_id, text):
    """Make one actual observation item; caller appends it to its own history."""
    if not isinstance(text, str):
        raise ToolProtocolError('function observation must be text')
    if validate_history(items) != (call_id,):
        raise ToolProtocolError('result does not match the pending function call')
    return {'type': 'function_call_output', 'call_id': call_id, 'output': text}


def terminal_ack(decoded):
    """Close a terminal declaration without fabricating check/verification success.

    Use only when no actual framework observation follows the declaration. If a
    failed check or report-parser result does follow, pair that real result instead.
    """
    if not isinstance(decoded, Decoded) or not decoded.terminal:
        raise ToolProtocolError('only a terminal declaration can be acknowledged')
    return {'type': 'function_call_output', 'call_id': decoded.call_id,
            'output': 'Declaration received by the harness. This acknowledgment is not a check result, '
                      'candidate acceptance, or verification verdict.'}


def _contract(kind):
    names = ', '.join(spec['name'] for spec in definitions(kind))
    report = (' Publish the complete verifier report through program(lang="verifier-report"); '
              'the required VERDICT/ROUTE/STAGE line is still validated by the existing harness.'
              if kind == 'agentic_verifier' else '')
    if kind in ('verifier', 'verifier_items'):
        report = (' In verdict findings, state met/violated/could-not-confirm per requirement with concrete evidence. '
                  'Doubts contain only unresolved uncertainty about material task requirements and must be empty '
                  'for pass; never omit a material doubt to make pass smoother. Put incidental caveats in findings.')
    return ('NATIVE FUNCTION ACTION CHANNEL: Call exactly one supplied function per turn (' + names + '). '
            'Do not print a JSON action or a simulated tool call in assistant text. Wait for the real '
            'function result before choosing another action. No look/visual tool is available on this '
            'text-only route; inspect with code and leave unsupported visual claims unresolved. '
            'All original evidence, read-only probe, completion and independent-verification rules remain in force.' + report)


def rewrite_prompt(text, kind):
    """Rewrite framework-authored transport instructions only, before concatenation.

    Do not apply to task instructions, programs, observations, memory, model output
    or the opaque canonical Responses window. No prompt-text role inference occurs.
    """
    _kind(kind)
    if not isinstance(text, str):
        raise ToolProtocolError('framework prompt must be text')
    # Full system formats have stable boundaries in the pinned framework. Preserve
    # the epistemic/method/validation prose around them byte for byte.
    text = re.sub(r'REPLY FORMAT —.*?(?=Check rules \(mechanics\):)', _contract(kind) + '\n', text, flags=re.S)
    text = re.sub(r'Each turn reply with ONLY ONE JSON object:.*?(?=The three verdicts)',
                  _contract(kind) + '\n\n', text, flags=re.S)
    text = re.sub(r'Use exactly ONE plain JSON action object per reply\..*?(?=The report must|The private report must)',
                  _contract(kind) + '\nPublish the complete investigation report using program with lang '
                  'verifier-report; Done does not publish a Verifier decision.\n', text, flags=re.S)
    # The actor's method paragraph advertised an unavailable executor outside the
    # reply-format block. Keep its distinction between measured and visual claims.
    text = text.replace('Use `look` for RECOGNITION and for judging RENDERED results — identifying WHAT '
                        'something is, or whether something looks right when displayed.',
                        'This route has no visual tool. Inspect with code; report visual claims that '
                        'cannot be settled from available evidence as unsupported.')
    # Known correction/reminder messages are transport-only. Replacing their tail
    # avoids leaving the old denial of native tools or contradictory JSON samples.
    for marker in ('Your reply contained no valid JSON action.', 'Your reply DESCRIBED work',
                   'Your reply contained MULTIPLE action objects', 'Your reply contained no valid Verifier action.',
                   'Your reply described an investigation step', 'Reply with ONE JSON object:',
                   'Reply with one program, look, or done declaration at a time.',
                   'VERIFIER ROLE ACTION CONTRACT:', 'VERIFIER ROLE ACTION CONTRACT —'):
        pos = text.find(marker)
        if pos >= 0:
            text = text[:pos] + _contract(kind)
            break
    text = re.sub(r'TRANSPORT CLARIFICATION: Native API tool/function calls.*?emit the plain JSON object itself\.',
                  _contract(kind), text, flags=re.S)
    text = re.sub(r'TURN DISCIPLINE: every reply MUST.*?(?=\nMACHINE FACTS:|\Z)',
                  'TURN DISCIPLINE: Call exactly one supplied function in this turn.\n', text, flags=re.S)
    text = text.replace('each submitted program, look, or done-declaration', 'each submitted function action')
    text = re.sub(r"Begin your reply with one line 'PLAN:.*?first program \(reconnaissance\)\.",
                  'Call program for your first reconnaissance action.', text, flags=re.S)
    text = re.sub(r'A\s+normal Look may inspect files you generated in VERIFIER_SCRATCH\.',
                  'Inspect files generated in VERIFIER_SCRATCH with a program.', text)
    text = re.sub(r'Python/Bash(?: Program)?\s+or Look', 'Python/Bash Program', text)
    return text

"""v8: no role is offered a `look` (Claude, 2026-10-29; the opus-rsi3 calibration; user: "修你觉得需要修的部分").

This deployment has no visual endpoint: Codex's TB2 guest answers every look with "No visual endpoint in this
deployment" (rsiagent_return_v3/docker_vm.py), and transport.Backend.chat refuses image input. Yet the framework's
texts offered `look` to every role ("SEE image files with your own eyes", "a {"look": ...}" in every program-output
turn, the Verifier's "You may inspect pixels with"). In opus-rsi3 every one of the 20 exam positions spent one to
three turns on a look that could not work (32 in all), and two flagged replies began with one.

rewrite() takes the offer out of the text the transport sends: the system prompt and every framework user message,
in history too, the same way each time (so the chain and the prompt cache see one text). Each rule matches one of
the framework's own fixed phrases (RSIAgent 4d7ef43 through rsiagent_return_v3: core/actor.py, core/loop.py,
core/verifier.py, core/verifier_runtime.py, explore/charter.py); none can match a program's output except by quoting
those sentences. A look the model still writes is parsed and refused as before. Both arms get the same texts.

Function tools (user, 2026-10-29: "可以", to "把函数工具接进 v8，用 Codex 写好的共用模块"): with native tools the
framework's JSON action contract is replaced by the shared module's (model_providers_v2/native_tools.py, Codex):
tool_system() rewrites the whole system prompt, tool_user() only the framework's own last paragraph of a user message
(the program-output tail, a correction, the Verifier's per-turn contract) or its opening / next-phase paragraph, so a
task, a program's output, a note or a memory file is never rewritten. Both then take the look offer out as above.
"""
import re

from model_providers_v2 import native_tools

NO_VISUAL = 'This deployment has no visual channel and no look action: inspect images and rendered results with programs.'

RULES = (
    # the Actor system prompt (core/actor.py build_system): the look bullet, native or blind, and its usage line
    (re.compile(r'or, to (?:SEE image files with your own eyes|have images READ for you).*?Record decision-relevant '
                r'evidence in program output when it supports a later decision\.\n', re.S), ''),
    (re.compile(r'Use `look` for RECOGNITION and for judging RENDERED results — identifying WHAT\s+something is, or '
                r'whether something looks right when displayed\.'), NO_VISUAL),
    # Actor action lists (NUDGE, STRICT_NUDGE, trace_message, look_message, look_answer_message)
    (re.compile(r' or \{"look": \{"path": "[^"]*", "question": "[^"]*"\}\}'), ''),
    (re.compile(r', (?:a |another )?\{"look": \.\.\.\}, or '), ' or '),
    (re.compile(r'program, look, or done'), 'program or done'),
    (re.compile(r'\(one program, one look, or one done\)'), '(one program or one done)'),
    # a look the model still writes (core/loop.py)
    (re.compile(r'Document files\s+are rendered to an image automatically — check the path names a\s+real, non-empty '
                r'file, then continue\.'), 'There is no visual channel in this deployment: inspect the file with a '
                                           'program.'),
    # the Verifier (core/verifier_runtime.py, core/verifier.py) and the practice charter (explore/charter.py)
    (re.compile(r'You may inspect pixels with:\n(?:- \{"look":[^\n]*\n)+'), ''),
    (re.compile(r' A\s+normal Look may inspect files you generated in VERIFIER_SCRATCH\.'), ''),
    (re.compile(r'Program or Look per turn'), 'Program per turn'),
    (re.compile(r', a Look on an absolute local path or screen:,'), ''),
    (re.compile(r'Program, Look, or final'), 'Program or final'),
    (re.compile(r'Python/Bash\s+or Look, then'), 'Python/Bash, then'),
    (re.compile(r'Programs\s+and file Looks'), 'Programs'),
    (re.compile(r', measurements, and a normal Look\s+on images, rendered documents, or `screen:`\.'),
     ', and measurements.'),
    (re.compile(r', and save generated\s+renders there when you want to inspect them with Look\.'), '.'),
)

# What must not be left in a rewritten framework text (tests): an offer of the look action in any of its forms.
# "Look for ..." (plain English, the memory charter) and "LOOKS"/"looked" are not offers.
OFFER = re.compile(r'\{"look"|`look`|\bLooks?\b(?!\s+for\b)|\blook,|\bone look\b|SEE image files|images READ for you'
                   r'|inspect pixels with:')


def rewrite(text):
    """The framework text without the look offer; anything else is returned unchanged."""
    if not isinstance(text, str) or ('look' not in text and 'Look' not in text):
        return text
    for pattern, replacement in RULES:
        text = pattern.sub(replacement, text)
    return text


def offers_look(text):
    return bool(OFFER.search(text or ''))


# The framework's own action contract inside a user message (core/actor.py trace_message, NUDGE, STRICT_NUDGE,
# ONE_ACTION_NUDGE; core/verifier_runtime.py agentic_verifier_user_message; explore/practice_loop.py and
# explore/phase1_wave.py continuations, which end with PLAIN_JSON_TRANSPORT_NOTE): always its last paragraph,
# sometimes after the budget line. The opening and next-phase paragraphs (opening_message, continuation_message).
TOOL_MARKERS = ('Reply with ONE JSON object:', 'VERIFIER ROLE ACTION CONTRACT', 'Your reply contained',
                'Your reply DESCRIBED', 'Your reply described', 'TRANSPORT CLARIFICATION:')
TOOL_OPENERS = ('\n\nYou are at a fresh shell on the machine', '\n\nContinue with the conversation and machine state')


ACTOR_TAIL = 'Reply with ONE JSON object:'


def _without_actor_tail(head):
    """A Verifier's observation is the program-output message (core/actor.py trace_message) with the Verifier's own
    contract after it: the output's last paragraph, an Actor's JSON contract (after the budget line, if any), is
    dropped there; the Verifier's contract follows."""
    rest, sep, tail = head.rpartition('\n\n')
    pos = tail.find(ACTOR_TAIL)
    if pos < 0 or not sep or (pos and 'action turn(s)' not in tail[:pos]):
        return head
    kept = tail[:pos].rstrip()
    return rest + (sep + kept if kept else '')


def tool_system(text, kind):
    """The system prompt as sent: with native tools of `kind`, the shared module's contract replaces the JSON one;
    kind None: as without tools (rewrite())."""
    if kind is None or not isinstance(text, str):
        return rewrite(text)
    text = rewrite(native_tools.rewrite_prompt(text, kind))
    if kind == 'agentic_verifier':
        from .services import SERVICE_PROMPT
        # Replace the old assertion, rather than append contradictory mechanics.
        text = text.replace('but cannot reach the Actor\'s service or any external endpoint.',
                            'and reaches the retained Actor service only through the fixed probes below.')
        text += '\n' + SERVICE_PROMPT
    return text


def tool_user(text, kind):
    """A framework user message as sent: with native tools, only its contract paragraph is rewritten (anything
    before it, such as a program's output, and anything after an opening paragraph stays byte for byte)."""
    if kind is None or not isinstance(text, str):
        return rewrite(text)
    head, sep, last = text.rpartition('\n\n')
    for marker in TOOL_MARKERS:
        pos = last.find(marker)
        if pos >= 0:
            if marker == 'VERIFIER ROLE ACTION CONTRACT':
                head = _without_actor_tail(head)
            return rewrite(head + sep + last[:pos] + native_tools.rewrite_prompt(last[pos:], kind))
    for marker in TOOL_OPENERS:
        pos = text.rfind(marker)
        if pos >= 0:
            start = pos + 2
            end = text.find('\n\n', start)
            end = len(text) if end < 0 else end
            return rewrite(text[:start] + native_tools.rewrite_prompt(text[start:end], kind) + text[end:])
    return rewrite(text)

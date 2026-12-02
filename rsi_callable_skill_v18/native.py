"""Explicit role selection and framework prompt adaptation; no new executor."""
from model_providers_v2.native_tools import rewrite_prompt

PRIVACY = ('\nHarness-owned Actor-private paths are mechanically hidden from your '
    'Programs and file Looks. Verify authoritative inputs and the candidate '
    'surface; private policy/scratch contents are not correctness evidence.\n')


def kind(backend, model, system):
    if backend.actor_boundary(model, system):
        return 'actor_ask'
    if model == 'provider/verifier':
        from core.verifier_runtime import agentic_verifier_system_for
        for orienting, evolve, unverified in ((o,e,u) for o in (False,True) for e in (False,True) for u in (False,True)):
            base=agentic_verifier_system_for('effect_isolated',orienting=orienting,
                allow_evolve=evolve,allow_unverified=unverified)
            if system in (base,base+PRIVACY):return 'agentic_verifier'
    return None


def system_prompt(system, tool_kind):
    return rewrite_prompt(system,tool_kind) if tool_kind else system


def observation(user, tool_kind):
    """Only the final harness-authored contract paragraph can be rewritten.

    Task text, program output, peer cards and user data remain byte-for-byte.
    The native system contract is authoritative for old embedded JSON examples.
    """
    if not tool_kind:return user
    for marker in ('\n\nYou are at a fresh shell on the machine', '\n\nContinue with the conversation and machine state'):
        pos=user.rfind(marker)
        if pos>=0:return user[:pos]+rewrite_prompt(user[pos:],tool_kind)
    head, sep, tail=user.rpartition('\n\n')
    if tail.startswith(('Reply with ONE JSON object:', 'VERIFIER ROLE ACTION CONTRACT:',
                        'Your reply contained', 'Your reply DESCRIBED', 'Your reply described')):
        return head+sep+rewrite_prompt(tail,tool_kind)
    # A correction consisting entirely of authored transport prose.
    if user.startswith(('Your reply contained', 'Your reply DESCRIBED', 'Your reply described',
                        'Reply with ONE JSON object:', 'VERIFIER ROLE ACTION CONTRACT:')):
        return rewrite_prompt(user,tool_kind)
    return user

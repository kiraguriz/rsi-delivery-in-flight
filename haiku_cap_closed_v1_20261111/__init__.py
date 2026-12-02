"""A Haiku reply that ends at its output cap with every block closed is a cap cut too.

The rule (opus_git_stagger_v1_20261103.verifier_cap, 2026-11-03): a Haiku reply the provider cuts off at the output cap
is a known result that executes nothing and never enters the native history; the identical request is sent again, at
most twice, and when every attempt is cut that one position ends. The rule recognises a cut by its stream: the reply
ended at max_tokens and its last block was left open (the cut fell inside a tool call).

rsi-ladder-low-sched8, 2026-11-11 03:11: Haiku spent its whole output cap (32,000 tokens) thinking. The thinking block
closed, the reply ended at max_tokens with no action, and the stream was complete, so the rule saw no cut. The reply
went on to be decoded as a framework action, that failed, the original's Phase 1 reported an infrastructure failure
150 seconds after it began, and the leg stopped.

adopt(client) puts one class behind the rule's own in this client's class order. A reply that ends at max_tokens and
that the rule has not marked is marked the way the rule's assembler marks an open block (cap_truncated_block), so the
rule itself counts it, sends the request again and ends the position when every attempt is cut. The marker names the
shape, 'closed:<type of the last block>', and is what the rule writes to CAP_TRUNCATIONS.jsonl. Nothing else changes;
the shared files and the rule's file are not edited.
"""
from opus_git_stagger_v1_20261103 import verifier_cap

SHAPE = 'closed:'


def mark(message):
    """Mark a reply that ended at the cap and that the rule has not marked; True when this call marked it."""
    if message.get('stop_reason') != 'max_tokens' or message.get('cap_truncated_block') is not None:
        return False
    blocks = message.get('content') or []
    message['cap_truncated_block'] = SHAPE + str(blocks[-1].get('type') if blocks else None)
    return True


class Closed:
    """What the rule's generate receives from the shared client."""
    cap_closed = True

    def generate(self, **kwargs):
        result = super().generate(**kwargs)
        mark(result.message)
        return result


def adopt(client):
    """Put Closed between the rule's class and the class it calls; a client adopted before is left as it is."""
    base = type(client)
    if getattr(base, 'cap_closed', False):
        return client
    order = base.__mro__
    if verifier_cap.Client not in order:
        raise TypeError('Only a client that already resamples cap cuts is adopted')
    after = order[order.index(verifier_cap.Client) + 1]
    client.__class__ = type('Closed' + base.__name__, (base, Closed, after), {})
    return client

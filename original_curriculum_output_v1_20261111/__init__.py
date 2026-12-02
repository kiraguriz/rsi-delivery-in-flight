"""The original's Curriculum is sent with the output limit the original gives it.

The original's role file for its Curriculum (config/roles/curriculum.yaml) sets max_tokens: 65536. In the ladder runs
every Haiku request of a lane went out with the checker's cap of the earlier rounds, 32,000
(opus_live_round_v1_20261109.protocol.VERIFIER_OUTPUT_CAP), the Curriculum's requests too. The table of changes of
rsi_original_v1_20261109 does not list that difference; it was not intended.

What it did (low-sched, legs 1 to 5, about 240 Curriculum requests): authoring a wave of practice projects is one
long reply, 16,000 to 32,000 output tokens when it came through whole, most of them thinking. Nine replies ended at
the 32,000 cap, each after about 140 seconds. The rule for cap cuts sent the request again; blocks 4 and 8 lost their
original part to such cuts (block 6 lost it to a cut checker, which this does not change).

adopt(client) puts one class in front of this client's: a generation request made inside a Curriculum scope
(phase1-curriculum, phase2-curriculum; rsi_original_v1_20261109.harness) that carries the lane's cap is sent with
ORIGINAL instead. Nothing else changes: the checker's cap is the same in every arm and stays; the rule for cap cuts
stays and now applies at the original's own limit. The shared files are not edited.
"""
from rsiagent_return_v3.transport import _scope

LANE = 32000                                          # what a lane's Haiku requests are sent with
ORIGINAL = 65536                                      # config/roles/curriculum.yaml: max_tokens
SCOPES = ('phase1-curriculum', 'phase2-curriculum')


class Raised:
    curriculum_output = ORIGINAL

    def generate(self, **kwargs):
        if _scope.get()[0] in SCOPES and kwargs.get('max_output_tokens') == LANE:
            kwargs['max_output_tokens'] = ORIGINAL
        return super().generate(**kwargs)


def adopt(client):
    """Put Raised in front of this client's class; a client adopted before is left as it is."""
    base = type(client)
    if not getattr(base, 'curriculum_output', None):
        client.__class__ = type('Raised' + base.__name__, (Raised, base), {})
    return client

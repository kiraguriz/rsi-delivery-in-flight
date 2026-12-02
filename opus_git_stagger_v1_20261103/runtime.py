"""opus-git-live2's four-position runtime; every position's Haiku Verifier replies within 32,000 tokens.

Normal Verifier replies on this line stay below 7,763 output tokens. The lower cap only shortens a
reply that runs away (6 minutes at 128,000 in codex-git-skill2); verifier_cap books such a reply
known and resamples it.
"""
from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime
from . import protocol as p


class Runtime(LiveRuntime):
    def backend(self, position):
        lane = super().backend(position)
        lane.backend.verifier.output_cap = p.VERIFIER_OUTPUT_CAP
        return lane

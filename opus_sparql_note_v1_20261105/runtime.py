"""opus-hard-screen7's runtime, unchanged: opus-git-live2's four-position runtime with every Haiku Verifier capped at 32,000.

The live2 factory carries each position's own task; its Verifier refuses the fixed Git workflow probe for every task
but configure-git-webserver (exit 126), so this task never reaches that probe. verifier_cap books a reply cut off at
the cap known and resamples it (opus-git-stagger1, opus-git-static7, opus-hard-screen7).
"""
from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime
from . import protocol as p


class Runtime(LiveRuntime):
    def backend(self, position):
        lane = super().backend(position)
        lane.backend.verifier.output_cap = p.VERIFIER_OUTPUT_CAP
        return lane

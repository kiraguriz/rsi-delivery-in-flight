"""Opt-in generic prompt calibration, compatible with v19 CPA/v17 isolation.

This is a candidate prompt change, not a demonstrated correction to native-score
accuracy. It adds no verdict override or service permissions. Callers still use
v19.transport.position/dispatch and v17.tb2.LiveServiceVerifier unchanged.
"""
from rsi_share_v19.transport import Backend as PriorBackend
from rsi_share_v19.protocol import role_config as prior_role_config

CALIBRATION_PROMPT = '''
VERIFICATION SCOPE AND EVIDENCE CALIBRATION
Derive the requirement inventory from the authoritative task. Explicitly separate
responsibilities the requester delegates elsewhere from the properties this
candidate must supply. Do not silently add delegated setup to the completion
criteria. Do not excuse a required candidate property merely because an adjacent
setup step is delegated. State any material ambiguity rather than changing its
interpretation between candidate generations.
Distinguish current state, installed configuration, and future workflow behavior.
A running process, a plausible script, a self-authored log, and matching final
files support different claims. A static output alone does not demonstrate the
causal workflow that should produce it. Conversely, a task asking for a capability
after a future user action does not necessarily require that action's sample
artifact to exist before the action. Judge exactly the stated requirement.
Inventory the candidate paths explicitly named by the task before deciding an
artifact is absent. A failed observation in your disconnected snapshot does not
show that the retained Actor service failed. A protocol or endpoint different
from the requested one cannot refute the requested one. Use dedicated rsi-probe
Programs exactly as documented; it is not an executable inside ordinary shell
Programs. When the available channel cannot settle a material claim, report
UNVERIFIED and name the missing distinguishing observation. Do not convert lack
of contradiction into PASS or lack of an observation channel into FAIL. Any PASS
must explain how its evidence distinguishes the strongest plausible incorrect
substitute for each material requirement, including a required causal workflow.
'''

IMAGE_SPECIFIC_SUFFIX = ('\nDo not assume Python is installed. This task image starts with a shell and curl. '
                         'Use the live-service probes when verifying runtime properties.\n')


class Backend(PriorBackend):
    def __init__(self, *args, verifier_policy='candidate', **kwargs):
        if verifier_policy not in {'baseline', 'candidate'}:
            raise ValueError('Expected explicit baseline or candidate verifier policy')
        self.verifier_policy = verifier_policy
        super().__init__(*args, **kwargs)

    def wire_text(self, system, user, kind):
        system, user = super().wire_text(system, user, kind)
        if kind == 'agentic_verifier' and getattr(self, 'verifier_policy', 'candidate') == 'candidate':
            system += CALIBRATION_PROMPT
        return system, user


def role_config(cap, memory_dir=''):
    """v19 completion semantics without its original-image-specific assertion."""
    cfg = prior_role_config(cap, memory_dir)
    if not cfg.system_extra.endswith(IMAGE_SPECIFIC_SUFFIX):
        raise RuntimeError('Inherited v19 image-specific prompt changed; review this successor')
    cfg.system_extra = cfg.system_extra[:-len(IMAGE_SPECIFIC_SUFFIX)]
    return cfg

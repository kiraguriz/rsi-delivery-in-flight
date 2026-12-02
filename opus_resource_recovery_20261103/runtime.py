from opus_git_probe_fix_20261102.runtime import Runtime as ParentRuntime, Factory, VM, Verifier
from .resources import Resources


class Runtime(ParentRuntime):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The parent registers this same owned SQLite run before any lease can
        # exist. Replace only its adapter; keep the one original registration.
        self.resources = Resources(self.root/'resources.sqlite', self.run_id,
            pressure_guard=kwargs.get('pressure_guard'))

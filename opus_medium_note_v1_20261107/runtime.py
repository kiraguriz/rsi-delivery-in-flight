"""Four positions at once in an 8 GiB VM: opus-hard-screen7's runtime with opus-conc-check6's leases (the re-screen's
runtime without its QEMU pieces; neither task here uses QEMU).
"""
import threading
from opus_conc_check6_20261103.runtime import Resources as SixPositions, VERIFIERS
from opus_hard_screen_v7_20261104.runtime import Runtime as ScreenRuntime
from . import protocol as p


class Resources(SixPositions):
    def snapshot(self):
        state = super().snapshot()
        state.update(vm_cpu=p.VM_CPUS, concurrent_positions=p.WORKERS)
        return state


class Runtime(ScreenRuntime):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.resources.__class__ = Resources
        self.verifier = threading.BoundedSemaphore(VERIFIERS)

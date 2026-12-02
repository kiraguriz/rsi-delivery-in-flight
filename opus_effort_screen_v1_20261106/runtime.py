"""Six positions at once in an 8 GiB VM: opus-hard-screen7's runtime with opus-conc-check6's leases, and QEMU containers as in
codex-cross-skill (4 GiB, the small library, no dead apt source). The checker's two terminal probes exist on the QEMU tasks only:
every other task's checker prompt stays as it was.
"""
import threading
from codex_cross_skill_v5_20261105 import qemu
from opus_conc_check6_20261103.runtime import Resources as SixPositions, VERIFIERS
from opus_hard_screen_v7_20261104.runtime import Runtime as ScreenRuntime
from rsi_share_v33 import framework_patch, services
from rsi_share_v33.client import ROUTE
from . import protocol as p


class Resources(SixPositions):
    def snapshot(self):
        state = super().snapshot()
        state.update(vm_cpu=p.VM_CPUS, concurrent_positions=p.WORKERS)
        return state


def install_probes():
    """qemu.install() once, with its extra prompt scoped to the two QEMU tasks instead of every checker."""
    if getattr(framework_patch.tool_system, 'scoped', False):
        return
    base = services.SERVICE_PROMPT
    qemu.install()
    services.SERVICE_PROMPT = base
    current = framework_patch.tool_system

    def tool_system(text, kind):
        out = current(text, kind)
        position = (ROUTE.get() or {}).get('position')
        if kind == 'agentic_verifier' and isinstance(out, str) and p.split(position)[0] in p.QEMU_TASKS:
            out += qemu.PROBE_PROMPT
        return out
    tool_system.scoped = True
    framework_patch.tool_system = tool_system


class Runtime(ScreenRuntime):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.resources.__class__ = Resources
        self.verifier = threading.BoundedSemaphore(VERIFIERS)
        install_probes()

    def factory(self, position, *, task=None, docker=None):
        kwargs = {} if task is None else dict(task=task)
        return super().factory(position, docker=docker or qemu.TaskDocker(self.root/'DOCKER_EVENTS.jsonl'), **kwargs)

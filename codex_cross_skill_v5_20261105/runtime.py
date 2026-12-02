"""opus-git-live2's runtime (positions of any task) for the two QEMU tasks.

Every position's Haiku Verifier is capped at 32,000 tokens (as opus-luna-screen2). Containers of the two task images get
their 4 GiB and the library through qemu.TaskDocker; the Verifier's terminal probes are installed here. The record of the
resource snapshot names this run's real VM and limit; the admission arithmetic of the parent is unchanged (two positions
stay far inside it).
"""
from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime, Resources as LiveResources
from . import protocol as p, qemu


class Resources(LiveResources):
    def snapshot(self):
        state = super().snapshot()
        state.update(vm_memory_gib=p.VM_GIB, container_limit_mb=p.CONTAINER_MEMORY_BYTES//1024**2, concurrent_positions=p.WORKERS)
        return state


class Runtime(LiveRuntime):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.resources.__class__ = Resources
        qemu.install()

    def factory(self, position, *, task=p.TASK, docker=None):
        return super().factory(position, task=task, docker=docker or qemu.TaskDocker(self.root/'DOCKER_EVENTS.jsonl'))

    def backend(self, position):
        lane = super().backend(position)
        lane.backend.verifier.output_cap = p.VERIFIER_OUTPUT_CAP
        return lane

"""The guests of one block, from a container factory.

practice(): a fresh practice container, as the original's vm_factory() expects it: (handle with close(), vm). The
factory removes the target's own inputs and the grader paths from a container of a practice role
(rsi_share_v33.tb2.prepare_practice). target(): a fresh container of the original task, with a frozen memory mounted
read-only when one is given.
"""
from types import SimpleNamespace


class Environment:
    def __init__(self, factory, image):
        self.factory, self.image = factory, image

    def practice(self):
        vm = self.factory.create(self.image, role='practice')
        return SimpleNamespace(close=vm.close), vm

    def target(self, memory=None):
        volume = self.factory.memory_volume(self.image, memory) if memory else None
        return self.factory.create(self.image, role='target', memory_volume=volume)

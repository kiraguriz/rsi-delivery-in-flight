"""Four-position runtime of opus-git-static6, plus one refusal for the source's verifier.

opus-git-live1 stopped because the source's verifier asked for the fixed Git workflow probe,
which exists only for the receiving task: the probe-fix path raised instead of refusing.
Here that request returns a failed command (exit 126); everything else is unchanged.
"""
from opus_git_static_v6_20261103.runtime import Runtime as V6Runtime, Resources
from opus_git_probe_fix_20261102.runtime import Verifier as ProbeVerifier, VM as ProbeVM, Factory as ProbeFactory
from opus_transfer_hybrid_20261102.runtime import Docker
from opus_hybrid_calibration_20261102.runtime import decode_probe
from core.verifier_runtime import _trace
from . import protocol as p

REFUSAL = 'The fixed public Git workflow probe belongs to the receiving task only'


class Verifier(ProbeVerifier):
    def _run_isolated(self, interpreter, extension, code, timeout):
        if interpreter == 'bash' and getattr(self.vm.factory, 'task', p.TASK) != p.TASK:
            try:
                op = decode_probe(code)
            except (ValueError, TypeError):
                op = None
            if op:
                return _trace(REFUSAL, 126)
        return super()._run_isolated(interpreter, extension, code, timeout)


class VM(ProbeVM):
    def make_verifier_executor(self, vm, **kwargs):
        return Verifier(vm, **kwargs)


class Factory(ProbeFactory):
    def create(self, *args, **kwargs):
        vm = super().create(*args, **kwargs)
        vm.__class__ = VM
        return vm


class Runtime(V6Runtime):
    def factory(self, position, *, task=p.TASK, docker=None):
        f = Factory(self.resources, self.run_id, self.root/'positions'/position, guard=self.guard,
                    docker=docker or Docker(self.root/'DOCKER_EVENTS.jsonl'), runtime=self, task=task)
        with self.mutex:
            self.factories.append(f)
        return f

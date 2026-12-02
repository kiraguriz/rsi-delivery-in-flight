"""Scoped future runtime; the completed experiment's classes are untouched."""
from opus_git_static_ready_20261102.runtime import (
    Runtime as ParentRuntime, Factory as ParentFactory, VM as ParentVM, Verifier as ParentVerifier)
from opus_hybrid_calibration_20261102.runtime import decode_probe
from opus_transfer_hybrid_20261102.runtime import Docker
from core.verifier_runtime import _trace
from .probe import execute_probe, TASK


class Verifier(ParentVerifier):
    def _run_isolated(self, interpreter, extension, code, timeout):
        if interpreter == 'bash':
            try:
                op = decode_probe(code)
            except (ValueError, TypeError) as exc:
                return _trace(str(exc), 126)
            if op:
                if op != 'git_workflow':
                    return _trace('Only this task public Git workflow is available', 126)
                return execute_probe(self.vm, op, self)
        return super()._run_isolated(interpreter, extension, code, timeout)


class VM(ParentVM):
    def make_verifier_executor(self, vm, **kwargs):
        return Verifier(vm, **kwargs)


class Factory(ParentFactory):
    def create(self, *args, **kwargs):
        vm = super().create(*args, **kwargs)
        vm.__class__ = VM
        return vm


class Runtime(ParentRuntime):
    def factory(self, position, *, task=TASK, docker=None):
        factory = Factory(self.resources, self.run_id, self.root / 'positions' / position,
            guard=self.guard, docker=docker or Docker(self.root / 'DOCKER_EVENTS.jsonl'),
            runtime=self, task=task)
        with self.mutex:
            self.factories.append(factory)
        return factory

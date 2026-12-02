"""Actual framework/factory entry for the next separately authorized finite run."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import os
import subprocess
import threading
import time

from rsiagent_return_v3.bootstrap import activate
activate()
from rsiagent_return_v3.docker_vm import Factory as BaseFactory, Docker as BaseDocker
from rsiagent_return_v3.records import event
from rsiagent_return_v3.transport import InfrastructureFailure
from rsi_share_v33 import tb2, lanes
from verifier_calibration_20261101.successor import role_config
from .resources import Resources, resource_role, ACTORS
from .transport import HybridBackend, create_clients, HERE
from .environment import ENV


def configure_actor(seconds=900):
    cfg = role_config(seconds)
    cfg.model = 'rsi/target'
    cfg.verifier_model = 'rsi/verifier'
    cfg.agentic_verifier_config = str(HERE / 'verifier.yaml')
    return cfg


class Verifier(tb2.LiveServiceVerifier):
    def _ensure_workspace(self, timeout):
        if not getattr(self, '_permit', False):
            while not self.vm.factory.runtime.verifier.acquire(timeout=.1):
                self.vm.factory.guard()
            self._permit = True
        return super()._ensure_workspace(timeout)

    def close(self):
        try:
            super().close()
        finally:
            if getattr(self, '_permit', False) and self._closed:
                self._permit = False
                self.vm.factory.runtime.verifier.release()


class VM(tb2.PilotVM):
    def make_verifier_executor(self, vm, **kwargs):
        return Verifier(vm, **kwargs)


class Docker(BaseDocker):
    def call(self, *args, data=None, timeout=180, check=True):
        try:
            result = subprocess.run(['/opt/homebrew/bin/docker','--context','colima-tb2',*args],
                input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                env={**os.environ, **ENV})
        except subprocess.TimeoutExpired as exc:
            event(self.journal,'docker_transport_timeout',operation=args[0])
            raise InfrastructureFailure('Docker control timed out; preserve lease') from exc
        if check and result.returncode:
            event(self.journal,'docker_error',operation=args[0],code=result.returncode,
                  stderr=result.stderr.decode(errors='replace'))
            raise InfrastructureFailure('Docker operation failed: '+args[0])
        return result


class Factory(BaseFactory):
    def __init__(self, *args, runtime, **kwargs):
        super().__init__(*args, **kwargs)
        self.runtime = runtime

    def create(self, image, *, role='actor', readonly=False, **kwargs):
        if role == 'verifier' and readonly:
            lease_role = 'verifier'
        elif role in ('actor', 'source', 'target', 'preflight', 'memory-init') and not readonly:
            lease_role = 'actor'
        else:
            raise ValueError('Unsupported resource role/protection combination')
        with resource_role(lease_role):
            vm = super().create(image, role=role, readonly=readonly, **kwargs)
        vm.__class__ = VM
        return vm


class Runtime:
    """Requires an externally owned VM/global locks and a finite authorized run clock.

    No models, VM, old core or automation are started by import/CLI. The resource
    smoke and offline framework integration use this same Factory and backend.
    """
    def __init__(self, root, run_id, *, limits, deadline, pressure_guard=None, clients=None,
                 models_authorized=False, ledger_paths=None, luna_http=None, haiku_opener=None):
        self.root, self.run_id = Path(root), run_id
        self.limits, self.deadline = dict(limits), deadline
        self.stop = threading.Event()
        self.verifier = threading.BoundedSemaphore(1)
        self.factories, self.backends = [], []
        self.mutex = threading.RLock()
        self.pressure_guard = pressure_guard or (lambda: self.resources.pressure_guard())
        if clients is None and not models_authorized:
            raise ValueError('Preparation alone does not authorize a new model run')
        self.resources = Resources(self.root / 'resources.sqlite', run_id, pressure_guard=pressure_guard)
        self.resources.register(run_id, 'opus')
        self.combined = None
        try:
            if clients is None:
                self.luna, self.haiku, self.combined = create_clients(self.root / 'transport', run_id=run_id,
                    limits=limits, deadline=deadline, guard=self.guard, ledger_paths=ledger_paths,
                    luna_http=luna_http, haiku_opener=haiku_opener)
            else:
                self.luna, self.haiku = clients
        except BaseException:
            self.resources.finish(run_id)
            raise

    def guard(self):
        if self.stop.is_set() or time.time() >= self.deadline:
            raise RuntimeError('Original run deadline/stop reached')
        self.pressure_guard()

    def factory(self, position, *, docker=None):
        f = Factory(self.resources, self.run_id, self.root / 'positions' / position,
                    guard=self.guard, docker=docker or Docker(self.root/'DOCKER_EVENTS.jsonl'), runtime=self)
        with self.mutex:
            self.factories.append(f)
        return f

    def backend(self, position):
        if self.luna is None or self.haiku is None:
            raise RuntimeError('Zero-model resource probe has no model clients')
        with self.mutex:
            if position in getattr(self, '_lanes', set()):
                raise ValueError('A position may have only one active backend')
            b = HybridBackend(self.root / 'positions' / position / 'transport', luna=self.luna, haiku=self.haiku,
                run_id=self.run_id, **self.limits, max_seconds=max(.001, self.deadline-time.time()),
                guard=self.guard, lane=position)
            self._lanes = getattr(self, '_lanes', set()) | {position}
            self.backends.append(b)
        lane = lanes.Lane(position, b.chat)
        lane.backend, lane.fatal = b, b.fatal
        return lane

    def map_positions(self, callback, positions):
        # Five candidates leave a real sixth lease available for their checker.
        with ThreadPoolExecutor(max_workers=ACTORS) as pool:
            futures = {pool.submit(callback, row): row for row in positions}
            try:
                return [f.result() for f in as_completed(futures)]
            except BaseException:
                self.stop.set()
                for b in self.backends:
                    b.request_drain()
                raise

    def close(self):
        self.stop.set()
        errors = []
        for b in self.backends:
            try:
                if not b.drain(budget=120):
                    errors.append('Unsettled backend retained')
            except BaseException as exc:
                errors.append(type(exc).__name__)
        for f in self.factories:
            try:
                f.close()
            except BaseException as exc:
                errors.append(type(exc).__name__)
        state = self.resources.snapshot()
        if not state['leases']:
            self.resources.finish(self.run_id)
        if errors:
            raise RuntimeError('Cleanup incomplete: ' + ', '.join(errors))
        return self.resources.snapshot()

"""Request lanes: each arm attempt, each exam and the Curriculum send through a lane of their own.

A lane is a view of the run's transport with its own failure state. One unknown request, broken receipt or
exhausted gateway retry ends that lane only (Codex's Backend would otherwise stop every later arm and the
exams); a failure anywhere in an arm attempt sets the lane's abort switch, so its other branches stop at their
next request instead of running for hours. The route's request lanes (the provider profile's concurrency, 8 for
Luna) stay shared: every lane reserves through the run Backend's one Capacity.

v7: the lanes are views of this version's transport (transport.Backend.view), and ChainEstimator lets the share
layer fit its note allowance to what that transport will actually send.
"""
import contextlib
import contextvars
import threading

from rsiagent_return_v3.transport import InfrastructureFailure, request_scope

_lane = contextvars.ContextVar('rsi_share_v15_lane', default=None)


class Aborted(InfrastructureFailure):
    """Raised in a lane after a failure elsewhere in the same arm attempt; never the root cause."""


class Lane:
    def __init__(self, name, send):
        self.name, self.send, self.abort = name, send, threading.Event()

    def __call__(self, **kwargs):
        if self.abort.is_set():
            raise Aborted(f'{self.name} stopped after a failure in the same arm attempt')
        return self.send(**kwargs)


def transport_lanes(backend):
    """Lane factory over the v7 transport: a Backend view per lane, sharing the client, the conversations and the
    Capacity."""
    def make(name):
        view = backend.view(name)
        lane = Lane(name, view.chat)
        lane.fatal, lane.backend = view.fatal, view
        return lane
    return make


class ChainEstimator:
    """The share layer's estimator (sharing.Injector, notes.Board.choose): the tokenizer as before, but a count of
    [system, *history, user] is the transport's estimate of what it will send in this lane and scope, not of the
    framework's whole text history (which the provider's compaction keeps out of the request). Outside a transport
    lane it is the plain estimate."""

    def __init__(self, base):
        self.base, self.tokenizer = base, base.tokenizer

    def count(self, messages, tools=None):
        backend = getattr(_lane.get(), 'backend', None)
        return backend.estimate_messages(messages) if backend is not None else self.base.count(messages)


def local_lanes(send):
    """Lane factory over a plain callable (the fake-model dry run and the tests)."""
    def make(name):
        lane = Lane(name, send)
        lane.fatal = threading.Event()
        return lane
    return make


class Router:
    """The backend the injector calls: a request goes through the lane of the scope it was made in."""

    def __init__(self):
        self.default = None

    def __call__(self, **kwargs):
        lane = _lane.get() or self.default
        if lane is None:
            raise InfrastructureFailure('A model request outside every lane')
        return lane(**kwargs)


@contextlib.contextmanager
def scope(lane, phase, position, seed):
    token = _lane.set(lane)
    try:
        with request_scope(phase, position, seed):
            yield
    finally:
        _lane.reset(token)


def guarded(vm_factory, lane):
    """An arm attempt's container factory: no new container after the attempt was stopped."""
    def make():
        if lane.abort.is_set():
            raise Aborted(f'{lane.name} stopped after a failure in the same arm attempt')
        return vm_factory()
    return make
